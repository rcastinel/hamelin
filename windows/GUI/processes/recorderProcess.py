"""Process d'enregistrement : vidéo brute (sans overlay, sans pause) + timestamps.

Il tourne en permanence et attend des commandes :
    ("ring", spec)      nouveau ring buffer à lire (envoyé à chaque changement de taille)
    ("start", params)   params = {folder, fps, duration_s, fourcc, extension}
    ("stop",)
Événements envoyés : "recording_started", "recording_stats", "recording_stopped", "recording_error"
"""
import queue
import time

from config import STATS_PERIOD_S
from ipc.sharedRing import FrameRing
from processes.priority import setPriority
from processes.videoRecording import VideoRecording


def runRecorder(commands, events, stop):
    setPriority("recorder")
    ring, buffer, recording = None, None, None
    lastStats = time.perf_counter()
    while not stop.is_set():
        # --- commandes -----------------------------------------------------
        for command in drain(commands):
            name = command[0]
            if name == "ring":
                if recording is not None:
                    recording = stopRecording(recording, events, "image size changed")
                ring, buffer = attachRing(ring, command[1])
            elif name == "start" and recording is None:
                recording = startRecording(ring, command[1], events)
            elif name == "stop" and recording is not None:
                recording = stopRecording(recording, events, "stopped by user")

        if recording is None:
            time.sleep(0.01)
            continue

        # --- écriture ------------------------------------------------------
        try:
            progressed = recording.writeAvailableFrames(ring, buffer)
        except Exception as error:
            events.put(("recording_error", str(error)))
            recording = stopRecording(recording, events, f"error: {error}")
            continue
        if recording.finished:                      # durée atteinte
            events.put(("recording_stopped", recording.summary()))
            recording = None
            continue
        if time.perf_counter() - lastStats >= STATS_PERIOD_S:
            lastStats = time.perf_counter()
            events.put(("recording_stats", {"frames_written": recording.framesWritten,
                                            "frames_dropped": len(recording.droppedIds),
                                            "elapsed_s": recording.elapsedS()}))
        if not progressed:
            time.sleep(0.002)

    if recording is not None:
        stopRecording(recording, events, "application closed")
    if ring is not None:
        ring.close()


def startRecording(ring, params, events):
    if ring is None:
        events.put(("recording_error", "No camera stream to record."))
        return None
    try:
        recording = VideoRecording(params["folder"], params["fps"], params["duration_s"],
                                   params["fourcc"], params["extension"])
    except Exception as error:
        events.put(("recording_error", str(error)))
        return None
    recording.startAt(ring.latestFid() + 1)
    events.put(("recording_started", {"folder": str(params["folder"]),
                                      "clock_reference": recording.clockRef}))
    return recording


def stopRecording(recording, events, reason):
    recording.finish(reason)
    events.put(("recording_stopped", recording.summary()))
    return None


def attachRing(oldRing, spec):
    if oldRing is not None:
        oldRing.close()
    try:
        ring = FrameRing.attach(spec)
    except FileNotFoundError:          # ring déjà remplacé par un plus récent
        return None, None
    return ring, ring.newFrameBuffer()


def drain(commands):
    while True:
        try:
            yield commands.get_nowait()
        except queue.Empty:
            return
