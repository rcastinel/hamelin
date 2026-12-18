"""Process du test de latence de bout en bout (Arduino + LED + chaîne closed-loop complète).

Chaque essai est piloté par l'Arduino (latency_test.ino, commandes 'E' / 'S') : le PC envoie une
seule commande, l'Arduino attend un délai aléatoire, allume la LED, prévient le PC ("!"), mesure
A0 pendant toute la durée d'allumage puis renvoie ses instants (et le signal en mode 'S').
Pendant ce temps, la chaîne habituelle tourne : le process closed-loop voit la LED (au-dessus du
seuil envoyé par ce process), ce qui remplace sa décision et déclenche les actions testées.

Ce process :
  1. ping-pong série (le demi aller-retour sert à dater l'allumage dans l'horloge du PC)
  2. pour chaque essai : pause LED éteinte (sortie de zone, mesure du fond de la zone LED)
     -> rules réarmées et seuil envoyé au process closed-loop -> commande à l'Arduino -> "!"
     -> résultats
  3. lit TOUTES les images, pour dater la première image disponible qui montre la LED

Tous les délais d'attente sont bornés (voir *_TIMEOUT_S et _trialTimeouts).
Événements : ("status", texte) ("e2e_pings", stats) ("e2e_trial", dict) ("error", texte)
             ("e2e_finished", résumé)
"""
import csv
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np

from ipc.sharedRing import FrameRing
from processes.latencyTestProcess import (ARDUINO_RESET_S, BAUD, MIN_STEP, NO_FRAME_TIMEOUT_S, NOISE_FACTOR,
                                          LedSignal, _halfRtt, _stats, pingPong)
from processes.priority import setPriority

N_PINGS = 30
BASELINE_SKIP_S = 0.3           # au début de la pause : la caméra montre encore la LED d'avant
ACK_TIMEOUT_S = 1.0             # réponse "A" de l'Arduino
MARGIN_S = 1.0                  # marge ajoutée à chaque attente
SERIAL_CHARS_PER_S = BAUD / 10


def runEndToEndTest(port, ringSpec, ledXY, settings, clCommands, events, stop, saveFolder=None):
    """settings : n_trials, record (bool), min_delay_ms, max_delay_ms, led_ms, threshold_mv, pause_s."""
    setPriority("latency_test")
    sys.setswitchinterval(0.0002)       # le thread série reprend la main vite : "!" daté au plus juste
    try:
        import serial
        link = serial.Serial(port, BAUD, timeout=0.05)
    except Exception as error:
        events.put(("error", f"Cannot open {port}: {error}"))
        events.put(("e2e_finished", {"completed": False}))
        return
    ring = FrameRing.attach(ringSpec)
    log = _Log(saveFolder, settings["record"]) if saveFolder else None
    reader = None
    summary = {"completed": False}
    try:
        events.put(("status", "Waiting for the Arduino to restart…"))
        time.sleep(ARDUINO_RESET_S)
        link.reset_input_buffer()
        pings = pingPong(link, N_PINGS, events, stop, None)
        if log is not None:
            log.pings(pings)
        halfRttMs = _halfRtt(pings)
        events.put(("e2e_pings", {"rtt_ms": _stats(pings), "half_rtt_ms": halfRttMs}))

        reader = _LineReader(link)
        signal = LedSignal(ring, ledXY)
        done = 0
        for trial in range(1, settings["n_trials"] + 1):
            if stop.is_set():
                break
            events.put(("status", f"Trial {trial}/{settings['n_trials']}"))
            result = _runTrial(trial, settings, link, reader, signal, clCommands, halfRttMs, log, stop)
            events.put(("e2e_trial", result))
            done += 1
            if result.get("fatal"):
                raise RuntimeError(result["reason"])
        summary = {"completed": not stop.is_set(), "trials_run": done, "half_rtt_ms": halfRttMs,
                   "ping_rtt_ms": _stats(pings)}
    except Exception as error:
        summary["error"] = str(error)
        events.put(("error", str(error)))
    finally:
        try:
            link.write(b"X")                     # abandon d'un essai éventuel : LED éteinte
            time.sleep(0.05)
        except Exception:
            pass
        if reader is not None:
            reader.stop()
        link.close()
        if log is not None:
            log.close()
        ring.close()
        events.put(("e2e_finished", summary))


def _runTrial(trial, settings, link, reader, signal, clCommands, halfRttMs, log, stop) -> dict:
    result = {"trial": trial, "ok": False, "reason": ""}
    samples = []

    def readFrames(phase):
        for s in signal.newSamples():
            samples.append((phase, s))
            if log is not None:
                log.sample(trial, phase, s)

    # 1. Pause LED éteinte : sortie de zone, cooldowns, et mesure du fond de la zone LED
    tPause = time.perf_counter_ns()
    while _elapsedS(tPause) < settings["pause_s"]:
        readFrames("pause")
        if _elapsedS(tPause) > NO_FRAME_TIMEOUT_S:
            break
        time.sleep(0.001)
    baseline = [s.value for phase, s in samples if (s.ts - tPause) / 1e9 > BASELINE_SKIP_S]
    if len(baseline) < 3:
        return {**result, "reason": "not enough images during the pause (is the camera running?)", "fatal": True}
    threshold = float(np.mean(baseline) + max(NOISE_FACTOR * np.std(baseline), MIN_STEP))
    clCommands.put(("e2e_rearm",))                       # chaque essai = une première entrée
    clCommands.put(("e2e_threshold", threshold))
    result.update(threshold=threshold, baseline_mean=float(np.mean(baseline)),
                  baseline_std=float(np.std(baseline)), baseline_n=len(baseline))

    # 2. Un essai entier, piloté par l'Arduino
    command = f"{'S' if settings['record'] else 'E'}{settings['min_delay_ms']} {settings['max_delay_ms']} " \
              f"{settings['led_ms']} {settings['threshold_mv']}\n"
    reader.clear()
    tCommand = time.perf_counter_ns()
    link.write(command.encode())
    result["t_command_ns"] = tCommand
    ackT, ack = _waitLine(reader, ("A", "ERR"), ACK_TIMEOUT_S, lambda: readFrames("trial"), stop)
    if ack is None or ack.startswith("ERR"):
        _abort(link, reader)
        reason = ack or "no answer from the Arduino (is the new latency_test.ino uploaded?)"
        return {**result, "reason": reason, "fatal": True}
    ledTimeout = settings["max_delay_ms"] / 1000 + MARGIN_S
    tArrival, bang = _waitLine(reader, ("!", "X"), ledTimeout, lambda: readFrames("trial"), stop)
    if bang != "!":
        _abort(link, reader)
        return {**result, "reason": "stopped" if stop.is_set() else "the LED was not switched on in time"}
    tLed = tArrival - int(halfRttMs * 1e6)               # allumage, dans l'horloge du PC
    result.update(t_led_arrival_ns=tArrival, t_led_ns=tLed)
    resultTimeout = settings["led_ms"] / 1000 + MARGIN_S
    _, line = _waitLine(reader, ("R", "X"), resultTimeout, lambda: readFrames("trial"), stop)
    if line is None or not line.startswith("R"):
        _abort(link, reader)
        return {**result, "reason": "stopped" if stop.is_set() else "no result from the Arduino in time"}
    hardware = _parseResult(line)
    result["hardware"] = hardware
    if settings["record"]:
        dataTimeout = 2 * hardware["n"] / SERIAL_CHARS_PER_S + MARGIN_S
        _, data = _waitLine(reader, ("D",), dataTimeout, lambda: readFrames("trial"), stop)
        if data is None:
            return {**result, "reason": "the recorded signal did not arrive in time"}
        raw = list(bytes.fromhex(data[2:].strip()))
        result["signal"] = {"t_ms": [i * hardware["period_us"] / 1000 for i in range(len(raw))],
                            "volts": [round(v * 4 * 5.0 / 1023, 4) for v in raw]}
    readFrames("trial")

    # 3. Première image disponible qui montre la LED
    first = next((s for phase, s in samples if phase == "trial" and s.ts > tLed and s.value > threshold), None)
    if first is not None:
        result["first_frame"] = {"fid": first.fid, "frame_ns": first.ts, "level": first.value}
    if log is not None:
        log.trial(result, line, data if settings["record"] else None)
    return {**result, "ok": True}


def _parseResult(line: str) -> dict:
    """"R <E|S> <t_led_us> <t_front_us|-1> <t_fin_us> <n> <période_us>"."""
    _, mode, tLed, tEdge, tEnd, n, period = line.split()
    tLed, tEdge, tEnd = int(tLed), int(tEdge), int(tEnd)
    wrap = 2 ** 32                                        # micros() repasse à 0 toutes les 71 min
    return {"mode": mode, "t_led_us": tLed, "t_edge_us": tEdge, "t_end_us": tEnd, "n": int(n),
            "period_us": int(period), "led_ms": ((tEnd - tLed) % wrap) / 1000,
            "edge_ms": ((tEdge - tLed) % wrap) / 1000 if tEdge >= 0 else None}


def _waitLine(reader, prefixes, timeoutS, whileWaiting, stop):
    """Attend une ligne commençant par l'un des préfixes ; (instant d'arrivée, ligne) ou (None, None)."""
    deadline = time.perf_counter() + timeoutS
    while time.perf_counter() < deadline and not stop.is_set():
        line = reader.get(0.002)
        if line is not None and line[1].startswith(prefixes):
            return line
        whileWaiting()
    return None, None


def _abort(link, reader):
    try:
        link.write(b"X")
    except Exception:
        return
    deadline = time.perf_counter() + 0.5
    while time.perf_counter() < deadline:
        line = reader.get(0.01)
        if line is not None and line[1] == "X":
            return


class _LineReader:
    """Lit le port série dans un thread : chaque ligne est datée dès qu'elle est complète."""

    def __init__(self, link):
        self.link, self.lines, self.running = link, queue.Queue(), True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        pending = b""
        while self.running:
            try:
                data = self.link.read(max(1, self.link.in_waiting))
            except Exception:
                return
            if not data:
                continue
            t = time.perf_counter_ns()
            pending += data
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                self.lines.put((t, line.decode(errors="replace").strip()))

    def get(self, timeoutS):
        try:
            return self.lines.get(timeout=timeoutS)
        except queue.Empty:
            return None

    def clear(self):
        while self.get(0) is not None:
            pass

    def stop(self):
        self.running = False
        self.thread.join(timeout=1)


class _Log:
    """Résultats bruts côté Arduino et caméra (le reste est écrit par la pop-up)."""

    def __init__(self, folder, record):
        self.folder = Path(folder)
        self.files = []
        self.samples = self._csv("led_samples.csv", ["trial", "phase", "frame_id", "frame_ns", "led_level"])
        self.arduino = self._csv("arduino_trials.csv", ["trial", "t_command_ns", "t_led_arrival_ns", "t_led_ns",
                                                        "threshold", "baseline_mean", "baseline_std", "result_line"])
        self.signals = self.folder / "signals" if record else None
        if self.signals is not None:
            self.signals.mkdir(exist_ok=True)

    def _csv(self, name, header):
        f = open(self.folder / name, "w", newline="")
        self.files.append(f)
        writer = csv.writer(f)
        writer.writerow(header)
        return writer

    def pings(self, rtts):
        with open(self.folder / "pings.csv", "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["index", "rtt_ms"])
            writer.writerows([i + 1, f"{v:.4f}"] for i, v in enumerate(rtts))

    def sample(self, trial, phase, s):
        self.samples.writerow([trial, phase, s.fid, s.ts, f"{s.value:.3f}"])

    def trial(self, result, line, data):
        self.arduino.writerow([result["trial"], result.get("t_command_ns"), result.get("t_led_arrival_ns"),
                               result.get("t_led_ns"), f"{result['threshold']:.3f}",
                               f"{result['baseline_mean']:.3f}", f"{result['baseline_std']:.3f}", line])
        if data is not None and "signal" in result:
            with open(self.signals / f"trial_{result['trial']:03d}.csv", "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["t_from_led_ms", "volts"])
                writer.writerows(zip(result["signal"]["t_ms"], result["signal"]["volts"]))

    def close(self):
        for f in self.files:
            f.close()


def _elapsedS(sinceNs) -> float:
    return (time.perf_counter_ns() - sinceNs) / 1e9
