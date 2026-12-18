"""Panneau central : affiche une image et convertit les clics en pixels de l'image brute."""
import tkinter as tk

import cv2
from PIL import Image, ImageTk


class VideoView:
    def __init__(self, panel: tk.Frame, size: tuple[int, int]):
        self.width, self.height = size
        panel.grid_propagate(False)          # garde la taille 800x800 du panneau
        panel.pack_propagate(False)
        self.label = tk.Label(panel, bd=0, background=panel["background"])
        self.label.place(relx=0.5, rely=0.5, anchor="center")
        self.scale = 1.0
        self._photo = None                   # garder une référence, sinon Tk efface l'image

    def fitScale(self, frameShape) -> float:
        """Facteur d'échelle pour faire tenir l'image brute dans le panneau."""
        h, w = frameShape[:2]
        return min(self.width / w, self.height / h)

    def show(self, displayBgr, scale: float) -> None:
        self.scale = scale
        rgb = cv2.cvtColor(displayBgr, cv2.COLOR_BGR2RGB)
        self._photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.label.configure(image=self._photo)

    def toImageCoords(self, event) -> tuple[float, float]:
        return event.x / self.scale, event.y / self.scale

    # --- souris (utilisé par PointPicker) --------------------------------------
    def setMouseHandlers(self, left=None, right=None, double=None) -> None:
        self.clearMouseHandlers()
        for sequence, handler in (("<Button-1>", left), ("<Button-3>", right),
                                  ("<Button-2>", right), ("<Double-Button-1>", double)):
            if handler is not None:
                self.label.bind(sequence, lambda e, h=handler: h(*self.toImageCoords(e)))
        self.label.configure(cursor="crosshair")

    def clearMouseHandlers(self) -> None:
        for sequence in ("<Button-1>", "<Button-3>", "<Button-2>", "<Double-Button-1>"):
            self.label.unbind(sequence)
        self.label.configure(cursor="")
