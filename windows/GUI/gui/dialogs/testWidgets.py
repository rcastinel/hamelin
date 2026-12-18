"""Widgets communs aux tests de latence : choix du port série et position de la LED sur l'image."""
import tkinter as tk
from tkinter import ttk

import cv2

from gui.pointPicker import PointPicker
from processes.latencyTestProcess import LED_HALF_SIZE


class SerialPortRow(tk.Frame):
    def __init__(self, parent, onError=None):
        super().__init__(parent)
        self.onError = onError
        tk.Label(self, text="Serial port:").pack(side=tk.LEFT)
        self.combo = ttk.Combobox(self, width=30)
        self.combo.pack(side=tk.LEFT, padx=4)
        tk.Button(self, text="Refresh", command=self.refresh).pack(side=tk.LEFT)
        # refresh() est appelé par la pop-up une fois sa ligne d'état construite

    def refresh(self):
        try:
            from serial.tools import list_ports
        except ImportError:
            if self.onError:
                self.onError("pyserial is missing: pip install pyserial")
            return
        ports = [f"{p.device} - {p.description}" for p in list_ports.comports()]
        self.combo.configure(values=ports)
        if ports and not self.combo.get():
            self.combo.current(0)

    def port(self) -> str:
        return self.combo.get().split(" - ")[0].strip()


class LedPicker(tk.Frame):
    """Bouton "Click the LED on the image" ; la zone mesurée est dessinée sur la vidéo."""

    def __init__(self, parent, app, layerName):
        super().__init__(parent)
        self.app, self.layerName = app, layerName
        self.ledXY, self.picker = None, None
        tk.Button(self, text="Click the LED on the image", command=self.pick).pack(side=tk.LEFT)
        self.label = tk.Label(self, text="LED: not set")
        self.label.pack(side=tk.LEFT, padx=8)
        app.overlays.addLayer(layerName, self._draw)

    def pick(self):
        def done(points):
            self.picker = None
            self.ledXY = points[0]
            self.label.configure(text=f"LED at ({self.ledXY[0]:.0f}, {self.ledXY[1]:.0f}) px")

        def cancelled():
            self.picker = None

        self.picker = PointPicker(self.app, (0, 255, 255), onDone=done, onCancel=cancelled,
                                  style="points", minPoints=1, maxPoints=1)
        self.picker.start()

    def _draw(self, img, scale, frame):
        if self.ledXY is None:
            return
        x, y, h = self.ledXY[0] * scale, self.ledXY[1] * scale, max(LED_HALF_SIZE * scale, 4)
        cv2.rectangle(img, (int(x - h), int(y - h)), (int(x + h), int(y + h)), (0, 255, 255), 1)

    def release(self):
        """À appeler à la fermeture de la pop-up."""
        if self.picker is not None:
            self.picker.cancel()
        self.app.overlays.removeLayer(self.layerName)
