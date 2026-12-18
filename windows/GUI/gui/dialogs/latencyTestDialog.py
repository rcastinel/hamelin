"""Pop-up "Camera latency test" (ouverte depuis Calibration).

Un Arduino avec latency_test.ino (dossier arduino/) allume sa LED 13 sur commande série.
On clique la LED sur l'image, puis Run : ping-pong série, puis N allumages à des instants
aléatoires. Le test tourne dans un process séparé (processes/latencyTestProcess.py),
avec les réglages caméra actuels.
"Save test results" range tout dans un dossier latency_test_<date> (voir processes/latencyTestLog.py).
"""
import multiprocessing as mp
import queue
import tkinter as tk
from tkinter import messagebox

from core.jsonStore import saveJson
from core.session import createDatedFolder
from gui.dialogs.testWidgets import LedPicker, SerialPortRow
from gui.widgets import Popup, SaveTestResults
from processes.latencyTestProcess import ledZone, runLatencyTest


class LatencyTestDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Camera latency test")
        self.process, self.events, self.stopEvent = None, None, None

        tk.Label(self, text="Upload arduino/latency_test/latency_test.ino, point the camera at LED 13.",
                 fg="gray").pack(anchor="w", padx=10, pady=(10, 0))

        self.ports = SerialPortRow(self, onError=lambda text: self.status.configure(text=text, fg="red"))
        self.ports.pack(fill=tk.X, padx=10, pady=6)
        self.led = LedPicker(self, app, "latency")
        self.led.pack(fill=tk.X, padx=10, pady=6)

        countRow = tk.Frame(self)
        countRow.pack(fill=tk.X, padx=10, pady=6)
        self.nPings, self.nTrials = tk.Entry(countRow, width=6), tk.Entry(countRow, width=6)
        self.nPings.insert(0, "50")
        self.nTrials.insert(0, "20")
        tk.Label(countRow, text="Ping-pongs:").pack(side=tk.LEFT)
        self.nPings.pack(side=tk.LEFT, padx=(2, 12))
        tk.Label(countRow, text="LED trials:").pack(side=tk.LEFT)
        self.nTrials.pack(side=tk.LEFT, padx=2)

        self.saveOptions = SaveTestResults(self, app.state, extraOption="Save images")
        self.saveOptions.pack(fill=tk.X, padx=10, pady=6)

        buttons = tk.Frame(self)
        buttons.pack(fill=tk.X, padx=10, pady=6)
        self.runButton = tk.Button(buttons, text="Run", width=10, command=self.run)
        self.runButton.pack(side=tk.LEFT, padx=2)
        self.stopButton = tk.Button(buttons, text="Stop", width=10, command=self.stop, state=tk.DISABLED)
        self.stopButton.pack(side=tk.LEFT, padx=2)
        tk.Button(buttons, text="Close", command=self.close).pack(side=tk.RIGHT)

        self.status = tk.Label(self, text="", anchor="w")
        self.status.pack(fill=tk.X, padx=10)
        self.results = tk.Text(self, height=12, width=66, font=("TkFixedFont", 9))
        self.results.pack(padx=10, pady=(4, 10))
        self.ports.refresh()

    # --- test -------------------------------------------------------------------
    def run(self):
        port = self.ports.port()
        try:
            nPings, nTrials = int(self.nPings.get()), int(self.nTrials.get())
            assert nPings > 0 and nTrials > 0
        except (ValueError, AssertionError):
            messagebox.showerror("Latency test", "Enter positive numbers of ping-pongs and trials.", parent=self)
            return
        if not port or self.led.ledXY is None or self.app.manager.ring is None:
            messagebox.showinfo("Latency test", "Choose a serial port and click the LED first "
                                                "(with the camera running).", parent=self)
            return
        saveFolder = self._createResultsFolder(port, nPings, nTrials)
        self.events, self.stopEvent = mp.Queue(), mp.Event()
        self.process = mp.Process(target=runLatencyTest, name="latency-test",
                                  args=(port, self.app.manager.ring.spec(), self.led.ledXY, nPings, nTrials,
                                        self.events, self.stopEvent, saveFolder, self.saveOptions.extraChecked()))
        self.process.start()
        self.trialLines, self.doneText = [], ""
        self._setText("")
        self.runButton.configure(state=tk.DISABLED)
        self.stopButton.configure(state=tk.NORMAL)
        self.after(100, self._poll)

    def _createResultsFolder(self, port, nPings, nTrials) -> str | None:
        """Dossier du test + réglages au lancement (le process y écrit ensuite les résultats)."""
        root = self.saveOptions.folder()
        if root is None:
            return None
        folder, start = createDatedFolder(root, "latency_test")
        state = self.app.state
        saveJson(folder / "test_settings.json", {
            "date": start.isoformat(), "serial_port": port, "led_xy_px": self.led.ledXY,
            "led_zone_px": dict(zip(("x0", "y0", "x1", "y1"), ledZone(self.led.ledXY))),   # bornes incluses
            "n_pings": nPings, "n_trials": nTrials, "save_images": self.saveOptions.extraChecked(),
            "camera_measured_at_start": state.cameraMeasured})
        saveJson(folder / "camera_settings.json", state.cameraSettingsDict())
        return str(folder)

    def stop(self):
        if self.stopEvent is not None:
            self.stopEvent.set()

    def _poll(self):
        if not self.winfo_exists():
            return
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self.status.configure(text=payload, fg="black")
            elif kind == "trial":
                value = payload["latency_ms"]
                self.trialLines.append(f"trial {payload['index']:3d}: "
                                       + ("not detected" if value is None else f"{value:7.1f} ms"))
                self._setText("\n".join(self.trialLines[-12:]))
            elif kind == "done":
                self._showResults(payload)
            elif kind == "error":
                self.status.configure(text=payload, fg="red")
            elif kind == "saved":
                self.status.configure(text=self.doneText + "  Results saved.", fg="dark green")
                self.results.insert(tk.END, f"\n\nSaved in {payload}")
        if self.process.is_alive():
            self.after(100, self._poll)
        else:
            self.runButton.configure(state=tk.NORMAL)
            self.stopButton.configure(state=tk.DISABLED)

    def _showResults(self, r):
        self.doneText = f"Done: {r['n_detected']} detected, {r['n_missed']} missed out of {r['n_trials']} trials."
        self.status.configure(text=self.doneText, fg="dark green")

        def line(name, stats):
            if stats is None:
                return f"{name:<24}: -"
            return (f"{name:<24}: median {stats['median']:6.1f}  mean {stats['mean']:6.1f}  "
                    f"min {stats['min']:6.1f}  max {stats['max']:6.1f}  (N={stats['n']})")

        measured = self.app.state.cameraMeasured
        fps = measured.get("measured_fps")
        self._setText("\n".join([
            "All values in ms.",
            line("Serial ping-pong (RTT)", r["ping_rtt_ms"]),
            line("Send -> frame", r["send_to_frame_ms"]),
            line("LED -> frame (- RTT/2)", r["led_to_frame_ms"]),
            "",
            f"Camera during the test: {measured.get('measured_width')}x{measured.get('measured_height')}, "
            + (f"{fps:.1f} fps (1 frame = {1000 / fps:.1f} ms)" if fps else "fps unknown"),
        ]))

    def _setText(self, text):
        self.results.delete("1.0", tk.END)
        self.results.insert("1.0", text)

    def close(self):
        self.stop()
        self.led.release()
        if self.process is not None:
            self.process.join(timeout=3)
            if self.process.is_alive():
                self.process.terminate()
        super().close()
