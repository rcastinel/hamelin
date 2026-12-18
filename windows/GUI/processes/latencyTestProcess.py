"""Process du test de latence caméra (Arduino + LED), avec les réglages caméra actuels.

1. Ping-pong série : N allers-retours 'P' -> 'P'. Donne la latence de la liaison série.
2. N essais : à un instant aléatoire, on envoie 'L' ; l'Arduino allume aussitôt sa LED.
   On cherche la première image arrivée après l'envoi et où la zone de la LED dépasse
   le bruit. Latence = t_image - t_envoi, où t_image est l'instant où l'image devient
   disponible dans le process caméra (après retrieve, voir usbCameraInterface.py).

Les deux instants viennent de time.perf_counter_ns(), horloge commune à tous les
process. Le test tourne dans son propre
process : l'interface ne peut pas retarder l'envoi ni la prise du temps.
Les images sont lues TOUTES, dans l'ordre, dans le ring buffer (comme le recorder).

Événements envoyés : ("status", texte), ("trial", dict), ("done", résultats), ("error", texte),
                     ("saved", dossier) si les résultats sont enregistrés (voir latencyTestLog.py)
"""
import random
import time
from typing import NamedTuple

import numpy as np

from ipc.sharedRing import FrameRing
from processes.latencyTestLog import LatencyTestLog
from processes.priority import setPriority

BAUD = 115200
ARDUINO_RESET_S = 2.0        # l'Arduino redémarre à l'ouverture du port série
LED_HALF_SIZE = 3            # zone mesurée : carré de 7x7 px autour du clic
NOISE_FACTOR = 5             # seuil = niveau moyen LED éteinte + 5 écarts-types du bruit...
MIN_STEP = 8                 # ... et au moins 8 niveaux de gris au-dessus
OFF_WAIT_S = (0.8, 2.0)      # durée aléatoire LED éteinte avant chaque essai
BASELINE_SKIP_S = 0.4        # images ignorées juste après l'extinction (la caméra a du retard)
MIN_BASELINE_FRAMES = 5
TRIAL_TIMEOUT_S = 2.0
AFTER_DETECTION_TIMEOUT_S = 0.5
NO_FRAME_TIMEOUT_S = 10.0
PARAMETERS = {"baud": BAUD, "led_half_size_px": LED_HALF_SIZE, "noise_factor": NOISE_FACTOR, "min_step": MIN_STEP,
              "off_wait_s": OFF_WAIT_S, "baseline_skip_s": BASELINE_SKIP_S, "trial_timeout_s": TRIAL_TIMEOUT_S}


def runLatencyTest(port, ringSpec, ledXY, nPings, nTrials, events, stop, saveFolder=None, saveImages=False):
    setPriority("latency_test")
    try:
        import serial
        link = serial.Serial(port, BAUD, timeout=1)
    except Exception as error:
        events.put(("error", f"Cannot open {port}: {error}"))
        return
    ring = FrameRing.attach(ringSpec)
    log = LatencyTestLog(saveFolder, saveImages) if saveFolder else None
    summary = {"completed": False}
    try:
        events.put(("status", "Waiting for the Arduino to restart…"))
        time.sleep(ARDUINO_RESET_S)
        link.reset_input_buffer()

        pings = pingPong(link, nPings, events, stop, log)
        signal = LedSignal(ring, ledXY, keepFrames=log is not None and saveImages)
        latencies, missed = ledTrials(link, signal, nTrials, _halfRtt(pings), events, stop, log)
        summary = {**summarize(pings, latencies, missed, nTrials), "completed": not stop.is_set()}
        events.put(("done", summary))
    except Exception as error:
        summary["error"] = str(error)
        events.put(("error", str(error)))
    finally:
        try:
            link.write(b"O")                      # LED éteinte quoi qu'il arrive
        except Exception:
            pass
        link.close()
        if log is not None:
            events.put(("status", "Saving the results…"))
            log.close({**summary, "parameters": PARAMETERS})
            events.put(("saved", str(saveFolder)))
        ring.close()


def pingPong(link, nPings, events, stop, log) -> list[float]:
    """Allers-retours série, en ms."""
    rtts = []
    for k in range(nPings):
        if stop.is_set():
            break
        t0 = time.perf_counter_ns()
        link.write(b"P")
        answer = link.read(1)
        t1 = time.perf_counter_ns()
        if answer != b"P":
            raise RuntimeError("No answer from the Arduino: is latency_test.ino uploaded, and is it the right port?")
        rtts.append((t1 - t0) / 1e6)
        if log is not None:
            log.ping(k + 1, t0, t1)
        if k % 10 == 0:
            events.put(("status", f"Ping-pong {k + 1}/{nPings}"))
        time.sleep(0.005)
    return rtts


def ledTrials(link, signal, nTrials, halfRtt, events, stop, log):
    latencies, missed = [], 0
    for k in range(nTrials):
        if stop.is_set():
            break
        trial = k + 1
        events.put(("status", f"LED trial {trial}/{nTrials}"))
        previous = [None]            # dernière image lue, pour garder celle juste avant la détection

        def record(phase, s):
            if log is not None:
                log.sample(trial, phase, s)

        # 1. LED éteinte pendant une durée aléatoire : on mesure le bruit de la zone
        tOff = time.perf_counter_ns()
        wait = random.uniform(*OFF_WAIT_S)
        baseline = []
        while _elapsedS(tOff) < wait or len(baseline) < MIN_BASELINE_FRAMES:
            for s in signal.newSamples():
                used = (s.ts - tOff) / 1e9 > BASELINE_SKIP_S
                if used:
                    baseline.append(s.value)
                record("baseline" if used else "baseline_skipped", s)
                previous[0] = s
            if _elapsedS(tOff) > NO_FRAME_TIMEOUT_S:
                raise RuntimeError("Not enough images from the camera (is the stream running?).")
            time.sleep(0.001)
        threshold = float(np.mean(baseline) + max(NOISE_FACTOR * np.std(baseline), MIN_STEP))
        for s in signal.newSamples():               # images d'avant l'envoi : pas utilisées
            record("before_send", s)
            previous[0] = s

        # 2. Allumage : t_send pris juste avant l'écriture sur le port
        tSend = time.perf_counter_ns()
        link.write(b"L")
        link.read(1)                              # accusé de réception de l'Arduino
        tAck = time.perf_counter_ns()

        # 3. Première image (par son instant d'arrivée) où la LED dépasse le seuil,
        #    puis on attend encore FRAMES_AFTER_DETECTION image(s) avant d'éteindre
        detected, tDetected, images = None, None, []    # images : juste avant, détection, juste après
        while (detected is None and _elapsedS(tSend) < TRIAL_TIMEOUT_S) or \
                (detected is not None and len(images) < 3 and _elapsedS(tDetected) < AFTER_DETECTION_TIMEOUT_S):
            for s in signal.newSamples():
                record("before_send" if s.ts <= tSend else "after_send", s)
                if detected is None:
                    if s.ts > tSend and s.value > threshold:
                        detected, tDetected = s, time.perf_counter_ns()
                        images = [x for x in (previous[0], s) if x is not None]
                    previous[0] = s
                elif len(images) < 3:
                    images.append(s)
            time.sleep(0.001)
        link.write(b"O")
        link.read(1)

        row = {"trial": trial, "t_off_ns": tOff, "t_send_ns": tSend, "t_ack_ns": tAck,
               "ack_rtt_ms": f"{(tAck - tSend) / 1e6:.4f}", "baseline_n": len(baseline),
               "baseline_mean": f"{np.mean(baseline):.3f}", "baseline_std": f"{np.std(baseline):.3f}",
               "threshold": f"{threshold:.3f}", "detected": int(detected is not None)}
        if detected is None:
            missed += 1
            events.put(("trial", {"index": trial, "latency_ms": None}))
        else:
            latencies.append((detected.ts - tSend) / 1e6)
            row.update(frame_id=detected.fid, frame_ns=detected.ts, send_to_frame_ms=f"{latencies[-1]:.4f}",
                       led_to_frame_ms=f"{latencies[-1] - halfRtt:.4f}")
            events.put(("trial", {"index": trial, "latency_ms": latencies[-1],
                                  "baseline": float(np.mean(baseline)), "threshold": threshold}))
        if log is not None:
            log.trial(row)
            log.trialImages(trial, images, tSend, detected.fid if detected else None)
    return latencies, missed


class Sample(NamedTuple):
    fid: int
    ts: int                 # instant de l'image (perf_counter_ns, process caméra)
    value: float            # niveau moyen de la zone LED
    frame: object           # copie de l'image si on enregistre les images, sinon None


class LedSignal:
    """Lit toutes les nouvelles images du ring, dans l'ordre."""

    def __init__(self, ring, ledXY, keepFrames=False):
        self.ring, self.buffer, self.keepFrames = ring, ring.newFrameBuffer(), keepFrames
        self.nextFid = ring.latestFid() + 1
        x0, y0, x1, y1 = ledZone(ledXY)
        self.zone = (slice(y0, y1 + 1), slice(x0, x1 + 1))

    def newSamples(self) -> list[Sample]:
        samples = []
        latest = self.ring.latestFid()
        self.nextFid = max(self.nextFid, latest - self.ring.nSlots + 2)   # images écrasées : sautées
        while self.nextFid <= latest:
            result = self.ring.read(self.buffer, self.nextFid)
            self.nextFid += 1
            if result is not None:
                samples.append(Sample(result[0], result[1], float(self.buffer[self.zone].mean()),
                                      self.buffer.copy() if self.keepFrames else None))
        return samples


def ledZone(ledXY) -> tuple[int, int, int, int]:
    """Zone mesurée autour du clic : (x0, y0, x1, y1) en pixels de l'image, bornes incluses."""
    x, y, h = int(round(ledXY[0])), int(round(ledXY[1])), LED_HALF_SIZE
    return max(0, x - h), max(0, y - h), x + h, y + h


def summarize(pings, latencies, missed, nTrials) -> dict:
    halfRtt = _halfRtt(pings)
    return {
        "n_trials": nTrials, "n_detected": len(latencies), "n_missed": missed,
        "ping_rtt_ms": _stats(pings),
        "send_to_frame_ms": _stats(latencies),
        "led_to_frame_ms": _stats([v - halfRtt for v in latencies]),   # moins le trajet série aller
        "latencies_ms": latencies,
    }


def _halfRtt(pings) -> float:
    return float(np.median(pings)) / 2 if pings else 0.0


def _stats(values) -> dict | None:
    if not values:
        return None
    v = np.asarray(values)
    return {"n": len(v), "median": float(np.median(v)), "mean": float(v.mean()),
            "min": float(v.min()), "max": float(v.max())}


def _elapsedS(sinceNs) -> float:
    return (time.perf_counter_ns() - sinceNs) / 1e9
