"""Caméra USB (UVC) via OpenCV. DirectShow sous Windows (plus stable que MSMF)."""
import platform
import time

import cv2

from camera.cameraProperties import IMAGE_PROPERTIES, fourccToString
from camera.cameraProtocol import FrameAndTimestamp
from config import DEFAULT_FOURCC

IS_WINDOWS = platform.system() == "Windows"


class UsbCamera:
    def __init__(self, index: int):
        self.index = int(index)
        self.backend = cv2.CAP_DSHOW if IS_WINDOWS else cv2.CAP_ANY
        self.cap = None

    def open(self) -> None:
        self.cap = cv2.VideoCapture(self.index, self.backend)
        if not self.cap.isOpened():
            raise OSError(f"Camera failed to initialize at index {self.index}.")
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*DEFAULT_FOURCC))
        if not self.cap.grab():
            self.close()
            raise OSError(f"Camera {self.index} opened but sends no image.")

    def getFrame(self) -> FrameAndTimestamp | None:
        # Avec DirectShow, grab() ne fait que vérifier que la caméra est connectée : c'est
        # retrieve() qui attend la nouvelle image (déjà décodée par DirectShow) puis la copie.
        # L'instant de l'image est donc pris APRÈS retrieve() : arrivée + copie (~0.2 ms).
        if not self.cap.grab():
            return None
        ok, frame = self.cap.retrieve()
        timestamp = time.perf_counter_ns()
        return (timestamp, frame) if ok else None

    # --- réglages --------------------------------------------------------------
    def listProperties(self) -> list[str]:
        return list(IMAGE_PROPERTIES)

    def getProperty(self, name: str) -> float | str | None:
        if name == "FOURCC":
            return fourccToString(self.cap.get(cv2.CAP_PROP_FOURCC))
        prop = IMAGE_PROPERTIES.get(name) or getattr(cv2, f"CAP_PROP_{name}")
        value = self.cap.get(prop)
        return None if value == -1 else float(value)

    def setProperty(self, name: str, value: float) -> None:
        self.cap.set(IMAGE_PROPERTIES[name], float(value))

    def setFormat(self, width: int, height: int, fps: float, fourcc: str) -> None:
        # Sous DirectShow, l'ordre compte : taille d'abord, puis le format.
        # Si le format n'est pas pris, on le redemande puis on remet la taille.
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
        if self.getProperty("FOURCC") != fourcc:
            self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_FPS, fps)

    def showDriverDialog(self) -> bool:
        # Panneau de propriétés du driver Windows (tous les réglages du fabricant)
        return bool(self.cap.set(cv2.CAP_PROP_SETTINGS, 1))

    def describe(self) -> dict:
        return {"type": "usb", "index": self.index, "backend": self.cap.getBackendName()}

    def close(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None
