"""Pop-up "End-to-end latency test" (ouverte depuis Calibration).

Mesure le délai réel entre un événement (la LED 13 d'un Arduino s'allume) et l'action d'une
rule, en passant par tout le chemin habituel : caméra, modèle, filtre, décision, zones, rules
(hystérésis, délai d'entrée), process devices, driver. Seule la valeur de la décision est
remplacée par la LED (voir processes/closedLoopProcess.py).

L'Arduino (latency_test.ino) pilote chaque essai : délai aléatoire, LED allumée pendant une durée
donnée, mesure de A0 (le signal de sortie du device, ex. la sortie sync de la STG5) :
  - front montant seulement : instant du front, mesuré par l'Arduino ;
  - signal : en plus, le signal A0 enregistré pendant l'allumage (tracé ici, enregistré en CSV).
Prérequis : caméra, modèle chargé, devices connectés, au moins une action cochée.
L'analyse de chaque essai est dans core/endToEndAnalysis.py.
"""
import csv
import multiprocessing as mp
import queue
import tkinter as tk
from tkinter import messagebox

from closedloop.decision import DEFAULT_DECISION
from closedloop.rules import actionKey
from core.endToEndAnalysis import COLUMNS, STAGES, analyzeTrial, summarize
from core.jsonStore import saveJson
from core.session import createDatedFolder
from gui.dialogs.testWidgets import LedPicker, SerialPortRow
from gui.widgets import Popup, SaveTestResults
from processes.endToEndTestProcess import runEndToEndTest
from processes.latencyTestProcess import ledZone

ANALYSIS_DELAY_MS = 300          # laisse arriver les derniers événements des process avant d'analyser
PLOT_W, PLOT_H, PLOT_PAD = 600, 140, 30
MAX_VOLTS = 5.0


class EndToEndTestDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "End-to-end latency test")
        self.process = self.events = self.stopEvent = None
        self.running = False
        self.keys, self.frames, self.fires, self.trials, self.rows = [], [], [], [], []
        self.pings, self.folder, self.settings, self.finishSummary = None, None, None, None

        tk.Label(self, fg="gray", justify="left", wraplength=600,
                 text="Upload arduino/latency_test/latency_test.ino. LED 13 in view of the camera; the output to "
                      "measure (e.g. the STG5 sync output) on A0, its ground on the Arduino GND.").pack(
            anchor="w", padx=10, pady=(10, 0))
        self.ports = SerialPortRow(self, onError=lambda text: self._status(text, "red"))
        self.ports.pack(fill=tk.X, padx=10, pady=4)
        self.led = LedPicker(self, app, "e2e")
        self.led.pack(fill=tk.X, padx=10, pady=4)
        self._buildActions()
        self._buildParameters()
        self.saveOptions = SaveTestResults(self, app.state)
        self.saveOptions.pack(fill=tk.X, padx=10, pady=4)

        buttons = tk.Frame(self)
        buttons.pack(fill=tk.X, padx=10, pady=4)
        self.runButton = tk.Button(buttons, text="Run", width=10, command=self.run)
        self.runButton.pack(side=tk.LEFT, padx=2)
        self.stopButton = tk.Button(buttons, text="Stop", width=10, command=self.stop, state=tk.DISABLED)
        self.stopButton.pack(side=tk.LEFT, padx=2)
        tk.Button(buttons, text="Close", command=self.close).pack(side=tk.RIGHT)

        self.statusLabel = tk.Label(self, text="", anchor="w", justify="left", wraplength=600)
        self.statusLabel.pack(fill=tk.X, padx=10)
        self.results = tk.Text(self, height=16, width=92, font=("TkFixedFont", 9))
        self.results.pack(padx=10, pady=4)
        self.plot = tk.Canvas(self, width=PLOT_W, height=PLOT_H, bg="white", highlightthickness=1)
        self.plot.pack(padx=10, pady=(0, 10))

        self.listen("e2e_frame", lambda f: self.running and self.frames.append(f))
        self.listen("device_fired", lambda f: self.running and self.fires.append(f))
        self.ports.refresh()

    # --- construction -------------------------------------------------------------
    def _buildActions(self):
        box = tk.LabelFrame(self, text="Actions to test (enabled rules)")
        box.pack(fill=tk.X, padx=10, pady=4)
        self.actions = {}                                     # clé -> (BooleanVar, rule, action)
        for rule in self.app.state.rules:
            if not rule["enabled"]:
                continue
            for i, action in enumerate(rule["actions"]):
                var = tk.BooleanVar(value=False)
                params = ", ".join(f"{k}={v}" for k, v in action["params"].items())
                tk.Checkbutton(box, variable=var, anchor="w", justify="left", wraplength=580,
                               text=f"{rule['name']} [zone {rule['zone']}] -> {action['device']}: "
                                    f"{action['action']} ({params})").pack(fill=tk.X)
                self.actions[actionKey(rule, i)] = (var, rule, action)
        if not self.actions:
            tk.Label(box, text="No enabled rule with actions (Setup rules).", fg="gray").pack(anchor="w")

    def _buildParameters(self):
        decision = {**DEFAULT_DECISION, **self.app.state.decision}
        entryDelays = [r["entry_delay_ms"] for _, r, _ in self.actions.values()] or [0]
        ledDefault = max(500, decision["hysteresis_in_ms"] + max(entryDelays) + 500)
        pauseDefault = max(1.0, decision["hysteresis_out_ms"] / 1000 + 0.6)
        box = tk.LabelFrame(self, text="Trials")
        box.pack(fill=tk.X, padx=10, pady=4)
        self.entries = {}

        def entry(row, column, label, value, width=7):
            tk.Label(box, text=label).grid(row=row, column=column, sticky="e", padx=(6, 2), pady=2)
            e = tk.Entry(box, width=width)
            e.insert(0, str(value))
            e.grid(row=row, column=column + 1, sticky="w")
            self.entries[label] = e

        entry(0, 0, "Trials", 20)
        entry(0, 2, "Random delay min (ms)", 1000)
        entry(0, 4, "max (ms)", 3000)
        entry(1, 0, "LED on (ms)", ledDefault)
        entry(1, 2, "Pause between trials (s)", pauseDefault)
        entry(1, 4, "A0 threshold (V)", 2.5)
        self.record = tk.BooleanVar(value=False)
        tk.Checkbutton(box, text="Record the A0 signal (otherwise: rising edge only)",
                       variable=self.record).grid(row=2, column=0, columnspan=6, sticky="w", padx=4)
        tk.Label(box, fg="gray", justify="left", wraplength=580,
                 text="The LED must stay on longer than the entry hysteresis + entry delay + the processing. "
                      "Rules are re-armed before each trial: each trial is a first entry in the zone.").grid(
            row=3, column=0, columnspan=6, sticky="w", padx=4)

    # --- lancement ----------------------------------------------------------------
    def _readSettings(self) -> dict:
        get = lambda label: self.entries[label].get()
        settings = {"n_trials": int(get("Trials")), "min_delay_ms": int(get("Random delay min (ms)")),
                    "max_delay_ms": int(get("max (ms)")), "led_ms": int(get("LED on (ms)")),
                    "pause_s": float(get("Pause between trials (s)")),
                    "threshold_mv": int(round(float(get("A0 threshold (V)")) * 1000)), "record": self.record.get()}
        assert settings["n_trials"] > 0 and 0 <= settings["min_delay_ms"] <= settings["max_delay_ms"]
        assert 0 < settings["led_ms"] <= 60000 and settings["pause_s"] >= 0.5
        assert 0 < settings["threshold_mv"] <= 5000
        return settings

    def _checkReady(self, selected) -> str | None:
        """Message d'erreur, ou None si tout est prêt."""
        app = self.app
        if app.manager.ring is None:
            return "The camera is not running."
        if not self.ports.port() or self.led.ledXY is None:
            return "Choose the serial port and click the LED on the image."
        if not (app.manager.isClosedLoopRunning() and app.state.markers):
            return "Load a model first (Select model) and wait until it is ready."
        if not app.manager.areDevicesRunning():
            return "Connect the devices first (Select devices)."
        if app.recording.isRecording or app.recording.locked:
            return "Stop the recording first."
        if not selected:
            return "Tick at least one action."
        areas = {a["name"] for a in app.state.areasForClosedLoop()}
        missing = sorted({rule["zone"] for _, rule, _ in selected.values()} - areas)
        if missing:
            return f"These zones do not exist: {', '.join(missing)}."
        return None

    def run(self):
        selected = {k: v for k, v in self.actions.items() if v[0].get()}
        try:
            settings = self._readSettings()
        except (ValueError, AssertionError):
            messagebox.showerror("End-to-end test", "Check the numbers (positive, min delay <= max delay, "
                                                    "pause >= 0.5 s, threshold between 0 and 5 V).", parent=self)
            return
        problem = self._checkReady(selected)
        if problem:
            messagebox.showinfo("End-to-end test", problem, parent=self)
            return
        decision = {**DEFAULT_DECISION, **self.app.state.decision}
        needed = decision["hysteresis_in_ms"] + max(r["entry_delay_ms"] for _, r, _ in selected.values()) + 150
        if settings["led_ms"] < needed and not messagebox.askokcancel(
                "End-to-end test", f"The LED stays on {settings['led_ms']} ms, but the entry hysteresis and delay "
                                   f"need about {needed} ms: actions may not fire. Continue?", parent=self):
            return
        if not messagebox.askokcancel(
                "End-to-end test", "This test REALLY triggers the ticked actions, once per trial.\n"
                                   "Nothing should be connected to an animal. Continue?", icon="warning", parent=self):
            return
        try:
            self._prepareChain(selected)
        except Exception as error:
            self._releaseChain()
            messagebox.showerror("End-to-end test", str(error), parent=self)
            return
        self.keys, self.settings = list(selected), settings
        self.frames, self.fires, self.trials, self.rows, self.pings = [], [], [], [], None
        self.finishSummary = None
        self.folder = self._createResultsFolder(selected, settings)
        self.events, self.stopEvent = mp.Queue(), mp.Event()
        self.process = mp.Process(target=runEndToEndTest, name="end-to-end-test",
                                  args=(self.ports.port(), self.app.manager.ring.spec(), self.led.ledXY, settings,
                                        self.app.manager.closedLoopCommands, self.events, self.stopEvent,
                                        str(self.folder) if self.folder else None))
        self.process.start()
        self.running = True
        self.runButton.configure(state=tk.DISABLED)
        self.stopButton.configure(state=tk.NORMAL)
        self._setText("")
        self.plot.delete("all")
        self.after(100, self._poll)

    def _prepareChain(self, selected):
        """Devices prêts (actions cochées seulement), closed-loop en mode test, enregistrements bloqués."""
        manager, state = self.app.manager, self.app.state
        items = [(key, action["device"], action["action"], action["params"])
                 for key, (_, _, action) in selected.items()]
        reply = manager.deviceRequest("prepare", items)
        if reply is None or reply[0] != "prepared" or reply[1]:
            details = reply[1] if reply and reply[0] != "prepared" else "\n".join(reply[1] if reply else [])
            raise RuntimeError(f"The devices could not prepare the actions:\n{details}")
        manager.deviceRequest("report_fires", True)
        manager.sendToClosedLoop("configure", state.decision, state.rules, state.areasForClosedLoop())
        manager.sendToClosedLoop("e2e_start", {"keys": list(selected), "led_zone": ledZone(self.led.ledXY),
                                               "zones": sorted({r["zone"] for _, r, _ in selected.values()})})
        self.app.recording.testRunning = True

    def _releaseChain(self):
        manager = self.app.manager
        manager.sendToClosedLoop("e2e_stop")
        for request in (("stop_all",), ("report_fires", False)):
            try:
                manager.deviceRequest(*request)
            except Exception:
                pass
        self.app.recording.testRunning = False

    def stop(self):
        if self.stopEvent is not None:
            self.stopEvent.set()

    # --- suivi ----------------------------------------------------------------------
    def _poll(self):
        if not self.winfo_exists():
            return
        finished = False
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self._status(payload)
            elif kind == "e2e_pings":
                self.pings = payload
            elif kind == "e2e_trial":
                self.trials.append(payload)
                self.after(ANALYSIS_DELAY_MS, lambda trial=payload: self._analyze(trial))
            elif kind == "error":
                self._status(payload, "red")
            elif kind == "e2e_finished":
                self.finishSummary = payload
                finished = True
        if finished or not self.process.is_alive():
            self.after(ANALYSIS_DELAY_MS + 100, self._finish)
        else:
            self.after(50, self._poll)

    def _analyze(self, trial):
        if not self.winfo_exists():
            return
        self.rows += analyzeTrial(trial, self.frames, self.fires, self.keys, self.settings["led_ms"])
        self._showResults()
        if "signal" in trial:
            self._plotSignal(trial)

    def _finish(self):
        if not self.running:
            return
        self.running = False
        self._releaseChain()
        self.runButton.configure(state=tk.NORMAL)
        self.stopButton.configure(state=tk.DISABLED)
        self._showResults()
        text = f"Finished: {len(self.trials)} trial(s)."
        if self.folder is not None:
            self._saveResults()
            text += f"  Saved in {self.folder}"
        self._status(text, "dark green")

    # --- affichage ---------------------------------------------------------------------
    def _actionName(self, key):
        _, rule, action = self.actions[key]
        return f"{rule['name']} -> {action['device']}: {action['action']}"

    def _showResults(self):
        lines = []
        if self.pings:
            lines.append(f"Serial ping-pong: median {self.pings['rtt_ms']['median']:.2f} ms "
                         f"(LED time on the PC = arrival of '!' - {self.pings['half_rtt_ms']:.2f} ms)")
        failed = [t for t in self.trials if not t.get("ok")]
        if failed:
            lines.append(f"Failed trials: {len(failed)} (last: {failed[-1].get('reason')})")
        for key, entry in summarize(self.rows, self.keys).items():
            lines += ["", f"{self._actionName(key)}  ({entry['n_ok']}/{entry['n_trials']} trials ok)",
                      f"  {'all in ms from the LED switching on':<38}{'median':>8}{'min':>8}{'max':>8}{'N':>5}"]
            for column, label in STAGES:
                s = entry[column]
                lines.append(f"  {label:<38}" + ("       -" if s is None else
                             f"{s['median']:8.1f}{s['min']:8.1f}{s['max']:8.1f}{s['n']:5d}"))
        self._setText("\n".join(lines))

    def _plotSignal(self, trial):
        """Signal A0 du dernier essai : seuil (gris), front (rouge), ordres exécutés (bleu)."""
        c, signal = self.plot, trial["signal"]
        c.delete("all")
        spanMs = max(self.settings["led_ms"], 1)
        x = lambda ms: PLOT_PAD + (PLOT_W - 2 * PLOT_PAD) * ms / spanMs
        y = lambda v: PLOT_H - PLOT_PAD + (2 * PLOT_PAD - PLOT_H) * v / MAX_VOLTS
        c.create_line(x(0), y(0), x(spanMs), y(0), fill="black")
        c.create_text(x(0), y(MAX_VOLTS), text=f"{MAX_VOLTS:.0f} V", anchor="e")
        c.create_text(x(spanMs), PLOT_H - 10, text=f"{spanMs} ms from the LED", anchor="e")
        threshold = self.settings["threshold_mv"] / 1000
        c.create_line(x(0), y(threshold), x(spanMs), y(threshold), fill="gray", dash=(3, 3))
        points = [coord for t, v in zip(signal["t_ms"], signal["volts"]) for coord in (x(t), y(v))]
        if len(points) >= 4:
            c.create_line(*points, fill="black")
        for row in self.rows:
            if row["trial"] == trial["trial"] and row.get("done_ms") is not None:
                c.create_line(x(row["done_ms"]), y(0), x(row["done_ms"]), y(MAX_VOLTS), fill="blue")
        edge = (trial.get("hardware") or {}).get("edge_ms")
        if edge is not None:
            c.create_line(x(edge), y(0), x(edge), y(MAX_VOLTS), fill="red")
        c.create_text(PLOT_W - PLOT_PAD, 12, anchor="e", text=f"trial {trial['trial']}: A0 edge "
                      + (f"{edge:.2f} ms" if edge is not None else "not found") + " (red), driver call done (blue)")

    def _status(self, text, color="black"):
        self.statusLabel.configure(text=text, fg=color)

    def _setText(self, text):
        self.results.delete("1.0", tk.END)
        self.results.insert("1.0", text)

    # --- enregistrement --------------------------------------------------------------
    def _createResultsFolder(self, selected, settings):
        root = self.saveOptions.folder()
        if root is None:
            return None
        folder, start = createDatedFolder(root, "end_to_end_test")
        state = self.app.state
        saveJson(folder / "test_settings.json", {
            "date": start.isoformat(), "serial_port": self.ports.port(), "led_xy_px": self.led.ledXY,
            "led_zone_px": dict(zip(("x0", "y0", "x1", "y1"), ledZone(self.led.ledXY))), **settings,
            "actions": {key: {"name": self._actionName(key), "rule": rule["id"], "zone": rule["zone"], **action}
                        for key, (_, rule, action) in selected.items()}})
        saveJson(folder / "rules.json", state.rulesDict())
        saveJson(folder / "areas.json", state.areasDict())
        saveJson(folder / "model.json", state.modelDict())
        saveJson(folder / "devices.json", state.devicesDict())
        saveJson(folder / "camera_settings.json", state.cameraSettingsDict())
        return folder

    def _saveResults(self):
        with open(self.folder / "results.csv", "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.rows)
        with open(self.folder / "cl_frames.csv", "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["frame_id", "frame_ns", "wake_ns", "inference_start_ns", "pose_ns", "decision_ns",
                             "led_level", "led_on", "sent"])
            for fr in self.frames:
                writer.writerow([fr["fid"], fr["frame_ns"], fr["wake_ns"], fr["inference_start_ns"], fr["pose_ns"],
                                 fr["decision_ns"], f"{fr['level']:.3f}", int(bool(fr["led_on"])),
                                 " ".join(f"{k}:{key}:{t}" for k, key, t in fr["sent"])])
        with open(self.folder / "device_fired.csv", "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["kind", "key", "device", "sent_ns", "received_ns", "done_ns", "error"])
            writer.writerows([x["kind"], x["key"], x["device"], x["sent_ns"], x["received_ns"], x["done_ns"],
                              x["error"] or ""] for x in self.fires)
        saveJson(self.folder / "summary.json", {
            "finished": self.finishSummary, "pings": self.pings,
            "actions": {key: {"name": self._actionName(key), **entry}
                        for key, entry in summarize(self.rows, self.keys).items()},
            "failed_trials": [{"trial": t["trial"], "reason": t.get("reason")} for t in self.trials if not t.get("ok")],
            "hardware": [{"trial": t["trial"], **(t.get("hardware") or {})} for t in self.trials]})

    def close(self):
        self.stop()
        self.led.release()
        if self.process is not None:
            self.process.join(timeout=3)
            if self.process.is_alive():
                self.process.terminate()
        if self.running:
            self.running = False
            self._releaseChain()
        super().close()
