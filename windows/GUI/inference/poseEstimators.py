"""Estimateurs de pose : DLC-Live (modèle PyTorch exporté) ou modèle simulé (tests).

Interface commune :
    estimator = makeEstimator(spec)       # spec : dict sauvegardé en JSON (voir ModelDialog)
    markers = estimator.init(frame)       # charge / chauffe le modèle, renvoie les noms des marqueurs
    pose = estimator.getPose(frame)       # tableau (n_marqueurs, 3) : x, y, confiance (pixels bruts)
"""
import time

import cv2
import numpy as np


def makeEstimator(spec: dict):
    if spec["kind"] == "fake":
        return FakeEstimator()
    return DlcLiveEstimator(spec)


class DlcLiveEstimator:
    def __init__(self, spec: dict):
        from dlclive import DLCLive                        # seulement dans l'env DLC-Live
        self.dlc = DLCLive(spec["path"], model_type="pytorch", precision=spec.get("precision", "FP32"),
                           device=spec.get("device") or None, resize=spec.get("resize") or None)

    def init(self, frame) -> list[str]:
        pose = self.dlc.init_inference(frame)
        config = self.dlc.runner.cfg or self.dlc.runner.read_config()
        names = config.get("metadata", {}).get("bodyparts")
        return list(names) if names else [f"marker{i}" for i in range(len(pose))]

    def getPose(self, frame) -> np.ndarray:
        return np.asarray(self.dlc.get_pose(frame), np.float64)


class FakeEstimator:
    """Repère la tache claire de la caméra simulée et invente 4 marqueurs autour (~10 ms par image)."""
    MARKERS = ["snout", "left_ear", "right_ear", "implant"]
    OFFSETS = np.array([[0, -25], [-18, 0], [18, 0], [0, 10]], float)

    def init(self, frame) -> list[str]:
        return list(self.MARKERS)

    def getPose(self, frame) -> np.ndarray:
        time.sleep(0.01)                                   # temps d'inférence simulé
        gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _, mask = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return np.column_stack([np.zeros((4, 2)), np.full(4, 0.05)])
        blob = max(contours, key=cv2.contourArea)
        m = cv2.moments(blob)
        if m["m00"] == 0:
            return np.column_stack([np.zeros((4, 2)), np.full(4, 0.05)])
        center = np.array([m["m10"] / m["m00"], m["m01"] / m["m00"]])
        return np.column_stack([center + self.OFFSETS, np.full(4, 0.95)])
