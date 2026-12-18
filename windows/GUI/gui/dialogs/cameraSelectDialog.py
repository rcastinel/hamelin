"""Pop-up "Select camera source" : choisir un index, vérifier que la caméra s'ouvre."""
import functools
import threading
import tkinter as tk
from tkinter import ttk

import cv2
from PIL import Image, ImageTk

from camera.cameraDiscovery import listCameras
from camera.fakeCamera import FakeCamera
from camera.usbCameraInterface import UsbCamera
from gui.widgets import Popup

FAKE = "fake"


class CameraSelectDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Select camera")
        self.scanResult = None
        self.waitingForFrame = False

        tk.Label(self, text="Choose a camera index (or type one):").pack(padx=10, pady=(10, 2), anchor="w")
        row = tk.Frame(self)
        row.pack(padx=10, fill=tk.X)
        self.choice = ttk.Combobox(row, width=40)
        self.choice.pack(side=tk.LEFT)
        self.scanButton = tk.Button(row, text="Rescan", command=self.scan)
        self.scanButton.pack(side=tk.LEFT, padx=4)

        self.status = tk.Label(self, text="", justify=tk.LEFT, wraplength=380)
        self.status.pack(padx=10, pady=6, anchor="w")
        self.thumbnail = tk.Label(self)
        self.thumbnail.pack(padx=10)

        buttons = tk.Frame(self)
        buttons.pack(pady=10)
        self.openButton = tk.Button(buttons, text="Open", width=10, command=self.openSelected)
        self.openButton.pack(side=tk.LEFT, padx=4)
        tk.Button(buttons, text="Close", width=10, command=self.close).pack(side=tk.LEFT, padx=4)

        self.listen("camera_opened", self._onOpened)
        self.listen("camera_error", self._onError)
        self.scan()

    # --- liste des caméras (dans un thread : peut prendre quelques secondes) ----
    def scan(self):
        # Pendant la recherche, on n'ouvre pas de caméra (deux accès simultanés au driver)
        self.scanButton.configure(state=tk.DISABLED)
        self.openButton.configure(state=tk.DISABLED)
        self._setStatus("Looking for cameras…", "black")
        inUse = self.app.state.cameraInfo.get("index") if self.app.manager.isCameraRunning() else None
        threading.Thread(target=lambda: setattr(self, "scanResult", listCameras(skipIndices={inUse})),
                         daemon=True).start()
        self.after(200, self._waitForScan)

    def _waitForScan(self):
        if not self.winfo_exists():
            return
        if self.scanResult is None:
            self.after(200, self._waitForScan)
            return
        values = [f"{index} - {name}" for index, name in self.scanResult]
        if self.app.allowFakeCamera:
            values.append(f"{FAKE} - simulated camera")
        self.choice.configure(values=values)
        if values and not self.choice.get():
            self.choice.current(0)
        self.scanButton.configure(state=tk.NORMAL)
        self.openButton.configure(state=tk.NORMAL)
        self._setStatus(f"{len(self.scanResult)} camera(s) found." if values
                        else "No camera found automatically: type an index.", "black")
        self.scanResult = None

    # --- ouverture ------------------------------------------------------------
    def openSelected(self):
        text = self.choice.get().strip().split(" ")[0] if self.choice.get().strip() else ""
        if text == FAKE and self.app.allowFakeCamera:
            factory = FakeCamera
        elif text.isdigit():
            factory = functools.partial(UsbCamera, int(text))
        else:
            self._setStatus(f"Invalid index: '{text}'. Enter a number (0, 1, 2…).", "red")
            return
        self.thumbnail.configure(image="")
        self._setStatus(f"Opening camera {text}…", "black")
        self.app.manager.openCamera(factory)

    def _onOpened(self, info):
        self._setStatus(f"Camera {info['index']} opened ({info['backend']}). Waiting for an image…", "dark green")
        self.waitingForFrame = True
        self.after(200, self._showThumbnail)

    def _onError(self, text):
        self.waitingForFrame = False
        self._setStatus(f"Failed: {text}\nChoose another index and press Open, or Close.", "red")

    def _showThumbnail(self):
        if not self.winfo_exists() or not self.waitingForFrame:
            return
        latest = self.app.manager.latestFrame()
        if latest is None:
            self.after(200, self._showThumbnail)
            return
        self.waitingForFrame = False
        frame = latest[2]
        h, w = frame.shape[:2]
        scale = 360 / max(w, h)
        small = cv2.resize(frame, (int(w * scale), int(h * scale)))
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB if small.ndim == 3 else cv2.COLOR_GRAY2RGB)
        self._photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.thumbnail.configure(image=self._photo)
        self._setStatus(f"Camera {self.app.state.cameraInfo.get('index')} OK: {w}x{h}. "
                        "Is it the right one? If not, choose another index.", "dark green")

    def _setStatus(self, text, color):
        self.status.configure(text=text, fg=color)
