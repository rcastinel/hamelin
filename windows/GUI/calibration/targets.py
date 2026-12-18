"""Mires de calibration : ChArUco (recommandée) ou damier classique.

Repris de calib_camera.py. Pour la ChArUco, le dictionnaire de marqueurs et
l'orientation (cols x rows ou l'inverse) sont trouvés automatiquement sur la
première image où la mire est visible (ta mire : DICT_6X6_50, 5x7 cases).

  ChArUco : cols/rows = nombre de CASES ; square/marker = côtés en mm
  Damier  : cols/rows = nombre de coins INTÉRIEURS (10x7 cases -> 9x6)
"""
import cv2
import numpy as np

SUBPIX_CRITERIA = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)
MIN_POINTS = 8      # nb minimal de coins pour garder une image ChArUco

CHARUCO_DICTS = ["DICT_4X4_50", "DICT_5X5_50", "DICT_6X6_50", "DICT_7X7_50",
                 "DICT_ARUCO_ORIGINAL", "DICT_APRILTAG_36h11",
                 "DICT_4X4_1000", "DICT_5X5_1000", "DICT_6X6_1000", "DICT_7X7_1000"]


class Chessboard:
    kind = "chessboard"

    def __init__(self, cols=9, rows=6, square=25.0, **_):
        self.cols, self.rows, self.square = cols, rows, square
        self.objectPoints = np.zeros((cols * rows, 3), np.float32)
        self.objectPoints[:, :2] = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2) * square

    def detect(self, gray, fast=False):
        """Renvoie (points 3D de la mire, points 2D dans l'image) ou (None, None)."""
        flags = cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE
        if fast:
            flags |= cv2.CALIB_CB_FAST_CHECK
        ok, corners = cv2.findChessboardCorners(gray, (self.cols, self.rows), flags)
        if not ok:
            return None, None
        if not fast:
            corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), SUBPIX_CRITERIA)
        return self.objectPoints.copy(), corners.astype(np.float32)

    def toDict(self) -> dict:
        return {"kind": self.kind, "cols": self.cols, "rows": self.rows, "square": self.square}


class Charuco:
    kind = "charuco"

    def __init__(self, cols=5, rows=7, square=30.0, marker=None, dict_name=None, legacy=False, **_):
        if not hasattr(cv2, "aruco") or not hasattr(cv2.aruco, "CharucoDetector"):
            raise RuntimeError("OpenCV too old for ChArUco: pip install -U opencv-contrib-python (>= 4.7)")
        self.cols, self.rows, self.square = cols, rows, square
        self.marker = marker if marker else 0.75 * square
        self.dict_name, self.legacy = dict_name, legacy
        self.board = self.detector = None
        if dict_name:
            self._build()

    def _build(self):
        dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, self.dict_name))
        self.board = cv2.aruco.CharucoBoard((self.cols, self.rows), self.square, self.marker, dictionary)
        self.board.setLegacyPattern(self.legacy)
        self.detector = cv2.aruco.CharucoDetector(self.board)

    def autodetect(self, gray) -> bool:
        """Trouve le dictionnaire puis l'orientation qui donnent le plus de coins."""
        nMarkers = (self.cols * self.rows) // 2 + 1
        bestDict, bestCount = None, 0
        for name in CHARUCO_DICTS:
            if not hasattr(cv2.aruco, name):
                continue
            dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, name))
            _, ids, _ = cv2.aruco.ArucoDetector(dictionary).detectMarkers(gray)
            count = 0 if ids is None else int(np.sum(ids.ravel() < nMarkers))
            if count > bestCount:
                bestDict, bestCount = name, count
        if bestCount < 4:
            return False

        best = None
        for cols, rows in {(self.cols, self.rows), (self.rows, self.cols)}:
            for legacy in (False, True):
                candidate = Charuco(cols, rows, self.square, self.marker, bestDict, legacy)
                objectPoints, _ = candidate.detect(gray)
                count = 0 if objectPoints is None else len(objectPoints)
                if best is None or count > best[0]:
                    best = (count, candidate)
        if best[0] < MIN_POINTS:
            return False
        found = best[1]
        self.cols, self.rows, self.dict_name, self.legacy = found.cols, found.rows, found.dict_name, found.legacy
        self._build()
        return True

    def detect(self, gray, fast=False):
        if self.detector is None and not self.autodetect(gray):
            return None, None
        corners, ids, _, _ = self.detector.detectBoard(gray)
        if ids is None or len(ids) < MIN_POINTS:
            return None, None
        objectPoints = self.board.getChessboardCorners()[ids.ravel()].astype(np.float32)
        return objectPoints, corners.astype(np.float32)

    def toDict(self) -> dict:
        return {"kind": self.kind, "cols": self.cols, "rows": self.rows, "square": self.square,
                "marker": self.marker, "dict_name": self.dict_name, "legacy": self.legacy}


def targetFromDict(d: dict):
    d = dict(d)
    return Charuco(**d) if d.pop("kind") == "charuco" else Chessboard(**d)
