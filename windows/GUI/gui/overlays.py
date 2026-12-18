"""Overlays dessinés sur l'image affichée (jamais sur l'image enregistrée).

Chaque overlay est une "couche" : une fonction layer(img, scale, frame) qui dessine
sur l'image réduite `img`. `scale` convertit les pixels de l'image brute `frame`
en pixels affichés. Les pop-ups ajoutent / retirent leurs couches.

Quand une couche est "exclusive" (tracé d'une zone, clic de points), seules elle,
les zones et le label "Live" sont dessinés.
"""
import cv2
import numpy as np

GREEN, RED = (0, 200, 0), (0, 0, 230)


class OverlayRenderer:
    KEPT_DURING_EXCLUSIVE = ("areas",)   # couches toujours dessinées, même pendant un tracé

    def __init__(self):
        self.layers = {}                 # nom -> fonction(img, scale, frame)
        self.exclusiveLayer = None

    def addLayer(self, name: str, layer) -> None:
        self.layers[name] = layer

    def removeLayer(self, name: str) -> None:
        self.layers.pop(name, None)

    def draw(self, img, scale, frame, isLive: bool, isRecording: bool) -> None:
        if self.exclusiveLayer is not None:
            for name in self.KEPT_DURING_EXCLUSIVE:
                if name in self.layers:
                    self.layers[name](img, scale, frame)
            self.exclusiveLayer(img, scale, frame)
        else:
            for layer in list(self.layers.values()):
                layer(img, scale, frame)
            if isRecording:
                drawLabel(img, "Recording", RED, line=1)
        if isLive:
            drawLabel(img, "Live", GREEN, line=0)


# --- fonctions de dessin ---------------------------------------------------------

def hexToBgr(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    return b, g, r


def drawLabel(img, text: str, color, line: int) -> None:
    """Petit label sur fond plein en haut à gauche ; line=0 première ligne, 1 en dessous..."""
    font, size, thickness = cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2
    (w, h), _ = cv2.getTextSize(text, font, size, thickness)
    x, y = 8, 8 + line * (h + 16)
    cv2.rectangle(img, (x, y), (x + w + 12, y + h + 10), color, -1)
    cv2.putText(img, text, (x + 6, y + h + 4), font, size, (255, 255, 255), thickness, cv2.LINE_AA)


def drawHistogram(img, frame) -> None:
    """Histogramme des niveaux (0-255) en bas à droite, une courbe par canal."""
    boxW, boxH, margin = 256, 120, 8
    h, w = img.shape[:2]
    x0, y0 = w - boxW - margin, h - boxH - margin
    if x0 < 0 or y0 < 0:
        return
    roi = img[y0:y0 + boxH, x0:x0 + boxW]
    roi[:] = (roi * 0.35).astype(np.uint8)                 # fond assombri
    channels = [(0, (255, 80, 80)), (1, (80, 255, 80)), (2, (80, 80, 255))]
    if frame.ndim == 2 or np.array_equal(frame[::16, ::16, 0], frame[::16, ::16, 2]):
        channels = [(None, (230, 230, 230))]                # image en niveaux de gris (IR)
    small = frame[::4, ::4]                                 # sous-échantillonnage : rapide
    for channel, color in channels:
        data = small if channel is None or small.ndim == 2 else small[:, :, channel]
        hist = cv2.calcHist([np.ascontiguousarray(data)], [0], None, [256], [0, 256]).ravel()
        hist = hist / (hist.max() or 1) * (boxH - 4)
        points = np.column_stack([np.arange(256), boxH - 2 - hist]).astype(np.int32)
        cv2.polylines(roi, [points], False, color, 1, cv2.LINE_AA)


def drawPolygon(img, points, color, scale: float, closed=True, name: str | None = None) -> None:
    if not points:
        return
    pts = (np.asarray(points, np.float32) * scale).astype(np.int32)
    if closed and len(pts) >= 3:
        fill = img.copy()
        cv2.fillPoly(fill, [pts], color)
        cv2.addWeighted(fill, 0.25, img, 0.75, 0, dst=img)
    cv2.polylines(img, [pts], closed, color, 2, cv2.LINE_AA)
    for p in pts:
        cv2.circle(img, tuple(int(v) for v in p), 3, color, -1)
    if name:
        cv2.putText(img, name, tuple(int(v) for v in pts[0] + (5, -6)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, color, 1, cv2.LINE_AA)


def drawNumberedPoints(img, points, color, scale: float) -> None:
    for k, (x, y) in enumerate(points):
        center = (int(x * scale), int(y * scale))
        cv2.circle(img, center, 5, color, -1)
        cv2.putText(img, str(k + 1), (center[0] + 7, center[1] - 7), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, color, 2, cv2.LINE_AA)
