"""Passage pixels -> cm dans le plan de l'arène (homographie H).

On clique des points de l'arène dont on connaît la position réelle, directement
sur l'image brute : leurs pixels sont d'abord corrigés de la distorsion (K, D),
puis H relie ces pixels corrigés aux cm.

En temps réel, DLC-Live tourne sur les images brutes et on ne convertit que les
keypoints avec PixelToCm (quelques microsecondes).
"""
import cv2
import numpy as np


def undistortPoints(pixels, calibration: dict) -> np.ndarray:
    p = np.asarray(pixels, np.float64).reshape(-1, 1, 2)
    K, D = np.array(calibration["K"]), np.array(calibration["D"])
    if calibration["fisheye"]:
        p = cv2.fisheye.undistortPoints(p, K, D, P=K)
    else:   # version itérative : précise aussi sur les bords de l'image
        criteria = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 50, 1e-8)
        if hasattr(cv2, "undistortPointsIter"):            # OpenCV 4
            p = cv2.undistortPointsIter(p, K, D, None, K, criteria)
        else:                                             # OpenCV 5
            p = cv2.undistortPoints(p, K, D, R=None, P=K, criteria=criteria)
    return p.reshape(-1, 2)


def distortPoints(undistortedPixels, calibration: dict) -> np.ndarray:
    """Inverse de undistortPoints : pixels corrigés -> pixels de l'image brute."""
    p = np.asarray(undistortedPixels, np.float64).reshape(-1, 2)
    K, D = np.array(calibration["K"]), np.array(calibration["D"])
    normalized = (p - K[:2, 2]) / np.diag(K)[:2]
    if calibration["fisheye"]:
        raw = cv2.fisheye.distortPoints(normalized.reshape(-1, 1, 2), K, D)
    else:
        objectPoints = np.column_stack([normalized, np.ones(len(normalized))])
        raw, _ = cv2.projectPoints(objectPoints, np.zeros(3), np.zeros(3), K, D)
    return raw.reshape(-1, 2)


def computeArenaHomography(rawPixels, worldCm, calibration: dict) -> dict:
    """rawPixels : points cliqués sur l'image brute ; worldCm : leurs coordonnées réelles."""
    rawPixels = np.asarray(rawPixels, np.float32)
    worldCm = np.asarray(worldCm, np.float32)
    if len(worldCm) < 4 or len(rawPixels) != len(worldCm):
        raise ValueError("At least 4 points are needed, with one click per real point.")
    undistorted = undistortPoints(rawPixels, calibration).astype(np.float32)
    H, _ = cv2.findHomography(undistorted, worldCm, 0)
    back = cv2.perspectiveTransform(undistorted.reshape(-1, 1, 2), H).reshape(-1, 2)
    errors = np.linalg.norm(back - worldCm, axis=1)
    return {"H": H.tolist(), "arena_points_px": rawPixels.tolist(), "arena_points_cm": worldCm.tolist(),
            "arena_error_cm": errors.tolist()}


class PixelToCm:
    """conv = PixelToCm(calibrationDict) ; xyCm = conv(pose[:, :2])"""

    def __init__(self, calibration: dict):
        self.calibration = calibration
        self.H = np.array(calibration["H"])

    def __call__(self, xy) -> np.ndarray:
        p = undistortPoints(xy, self.calibration).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(p, self.H).reshape(-1, 2)
