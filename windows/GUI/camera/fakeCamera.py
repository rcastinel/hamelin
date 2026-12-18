"""Caméra simulée, pour tester l'interface sans matériel (python main.py --fake).

Elle imite les comportements utiles à vérifier : l'exposition change la luminosité
ET limite le fps (comme sur l'ELP), le gain ajoute du bruit, la taille est réglable.
"""
import time

import cv2
import numpy as np

from camera.cameraProtocol import FrameAndTimestamp


class FakeCamera:
    def __init__(self, failOpen: bool = False):
        self.failOpen = failOpen
        self.props = {"AUTO_EXPOSURE": 0.75, "EXPOSURE": -6.0, "GAIN": 0.0, "BRIGHTNESS": 0.0}
        self.width, self.height, self.fps, self.fourcc = 1280, 720, 30.0, "MJPG"
        self.frameCount = 0
        self.nextTime = 0.0

    def open(self) -> None:
        if self.failOpen:
            raise OSError("Fake camera configured to fail.")
        self.nextTime = time.perf_counter()

    def getFrame(self) -> FrameAndTimestamp | None:
        # fps réel = min(fps demandé, 1 / durée d'exposition)
        exposureS = 2.0 ** self.props["EXPOSURE"]
        period = max(1.0 / self.fps, exposureS)
        self.nextTime += period
        delay = self.nextTime - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        else:
            self.nextTime = time.perf_counter()
        self.frameCount += 1
        frame = self._render()
        return time.perf_counter_ns(), frame          # instant où l'image est disponible

    def _render(self) -> np.ndarray:
        w, h, n = self.width, self.height, self.frameCount
        level = 60 * 2.0 ** (self.props["EXPOSURE"] + 6) * (1 + self.props["GAIN"] / 50)
        level += self.props["BRIGHTNESS"]
        img = np.full((h, w, 3), np.clip(level, 0, 255), np.uint8)
        cx = int(w / 2 + 0.35 * w * np.cos(n / 40))
        cy = int(h / 2 + 0.30 * h * np.sin(n / 55))
        cv2.ellipse(img, (cx, cy), (w // 18, h // 28), n % 360, 0, 360, (220, 220, 220), -1)
        cv2.putText(img, f"FAKE {w}x{h} #{n}", (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
        if self.props["GAIN"] > 0:
            noise = np.random.randint(0, int(self.props["GAIN"]) + 1, (h, w, 1), np.uint8)
            img = cv2.add(img, np.repeat(noise, 3, axis=2))
        return img

    def listProperties(self) -> list[str]:
        return list(self.props) + ["CONTRAST"]           # CONTRAST : "non supporté"

    def getProperty(self, name: str) -> float | str | None:
        if name == "FOURCC":
            return self.fourcc
        if name == "FRAME_WIDTH":
            return float(self.width)
        if name == "FRAME_HEIGHT":
            return float(self.height)
        if name == "FPS":
            return self.fps
        return self.props.get(name)

    def setProperty(self, name: str, value: float) -> None:
        if name in self.props:
            self.props[name] = float(value)

    def setFormat(self, width: int, height: int, fps: float, fourcc: str) -> None:
        self.width, self.height, self.fps, self.fourcc = int(width), int(height), float(fps), fourcc

    def showDriverDialog(self) -> bool:
        return False

    def describe(self) -> dict:
        return {"type": "fake", "index": "fake", "backend": "synthetic"}

    def close(self) -> None:
        pass
