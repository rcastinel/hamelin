"""Process caméra : attente de l'image -> instant de l'image -> ring buffer partagé.

C'est le seul process qui touche la caméra. Les autres lui envoient des
commandes (réglages) et lisent les images dans le ring buffer.

Commandes reçues (tuples) :
    ("read_properties",)
    ("set_property", name, value)
    ("set_format", width, height, fps, fourcc)
    ("driver_dialog",)
Événements envoyés (kind, payload) :
    "camera_opened", "camera_error", "ring", "camera_properties", "camera_stats"
"""
import queue
import time
from collections import deque

import numpy as np

from config import STATS_PERIOD_S
from ipc.sharedRing import FrameRing
from processes.priority import setPriority

MAX_FAILED_READS = 50


def runAcquisition(cameraFactory, commands, events, stop, nSlots, frameEvent):
    setPriority("acquisition")
    camera = cameraFactory()
    try:
        camera.open()
    except Exception as error:
        events.put(("camera_error", str(error)))
        return
    events.put(("camera_opened", camera.describe()))
    sendProperties(camera, events)

    ring, fid, failedReads = None, 0, 0
    stats = FrameStats()
    try:
        while not stop.is_set():
            handleCommands(camera, commands, events)

            requestNs = time.perf_counter_ns()          # début de l'attente de l'image
            result = camera.getFrame()
            if result is None:
                failedReads += 1
                if failedReads > MAX_FAILED_READS:
                    events.put(("camera_error", "The camera stopped sending images."))
                    break
                time.sleep(0.01)
                continue
            failedReads = 0
            timestampNs, frame = result

            # Nouveau ring si la taille réelle de l'image change (réglage de résolution)
            if ring is None or frame.shape != ring.shape:
                if ring is not None:
                    ring.close(unlink=True)
                ring = FrameRing.create(frame.shape, nSlots)
                events.put(("ring", ring.spec()))

            ring.write(frame, fid, timestampNs, requestNs)
            frameEvent.set()                     # réveille le process closed-loop
            fid += 1
            stats.add(timestampNs, frame)
            if stats.isDue():
                events.put(("camera_stats", stats.summary(fid)))
    finally:
        camera.close()
        if ring is not None:
            ring.close(unlink=True)


def handleCommands(camera, commands, events):
    while True:
        try:
            command = commands.get_nowait()
        except queue.Empty:
            return
        name, args = command[0], command[1:]
        try:
            if name == "set_property":
                camera.setProperty(*args)
            elif name == "set_format":
                camera.setFormat(*args)
            elif name == "driver_dialog":
                if not camera.showDriverDialog():
                    events.put(("camera_message", "No driver settings panel for this camera."))
            sendProperties(camera, events)
        except Exception as error:
            events.put(("camera_message", f"{name} failed: {error}"))


def sendProperties(camera, events):
    """Relit (.get()) tous les réglages et les envoie à l'interface."""
    values = {name: camera.getProperty(name) for name in camera.listProperties()}
    for name in ("FRAME_WIDTH", "FRAME_HEIGHT", "FPS", "FOURCC"):
        values[name] = camera.getProperty(name)
    events.put(("camera_properties", values))


class FrameStats:
    """Mesures faites sur les vraies images : fps, taille, niveau moyen."""

    WINDOW_NS = 1_000_000_000          # fps mesuré sur la dernière seconde

    def __init__(self):
        self.timestamps = deque()
        self.lastFrame = None
        self.lastReport = time.perf_counter()

    def add(self, timestampNs, frame):
        self.timestamps.append(timestampNs)
        while timestampNs - self.timestamps[0] > self.WINDOW_NS:
            self.timestamps.popleft()
        self.lastFrame = frame

    def isDue(self) -> bool:
        return time.perf_counter() - self.lastReport >= STATS_PERIOD_S

    def summary(self, frameCount) -> dict:
        self.lastReport = time.perf_counter()
        fps = None
        if len(self.timestamps) >= 2:
            spanS = (self.timestamps[-1] - self.timestamps[0]) / 1e9
            fps = (len(self.timestamps) - 1) / spanS if spanS > 0 else None
        height, width = self.lastFrame.shape[:2]
        return {
            "measured_fps": fps,
            "measured_width": width,
            "measured_height": height,
            "mean_level": float(np.mean(self.lastFrame[::8, ::8])),   # 0-255, pour vérifier expo/gain
            "frames_acquired": frameCount,
        }
