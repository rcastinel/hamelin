"""Pop-up "Camera settings".

Pour chaque réglage : la valeur demandée, la valeur relue par la caméra (.get()),
et en haut des mesures faites sur les vraies images (fps, taille, niveau moyen)
pour vérifier que le réglage a vraiment un effet.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from camera.cameraProperties import ALWAYS_SHOWN, HINTS
from config import COMMON_RESOLUTIONS
from gui.widgets import Popup, saveLoadButtons

FORMAT_KEYS = ("FRAME_WIDTH", "FRAME_HEIGHT", "FPS", "FOURCC")


class CameraSettingsDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Camera settings")
        self.propertyRows = {}        # nom -> (Entry, Label de relecture)

        # --- mesures --------------------------------------------------------
        measured = tk.LabelFrame(self, text="Measured on the images")
        measured.pack(fill=tk.X, padx=10, pady=6)
        self.measuredLabel = tk.Label(measured, text="waiting…", justify=tk.LEFT, font=("TkFixedFont", 10))
        self.measuredLabel.pack(anchor="w", padx=6, pady=4)

        # --- format ---------------------------------------------------------
        fmt = tk.LabelFrame(self, text="Size, FPS and stream format")
        fmt.pack(fill=tk.X, padx=10, pady=6)
        requested = app.state.cameraRequested
        self.resolution = ttk.Combobox(fmt, values=COMMON_RESOLUTIONS, width=12)
        self.resolution.set(requested.get("resolution", ""))
        self.fps = tk.Entry(fmt, width=8)
        self.fps.insert(0, str(requested.get("FPS", "")))
        self.fourcc = ttk.Combobox(fmt, values=["MJPG", "YUY2"], width=6)
        self.fourcc.set(requested.get("FOURCC", "MJPG"))
        for col, (label, widget) in enumerate((("Size (WxH)", self.resolution), ("FPS", self.fps),
                                               ("Format", self.fourcc))):
            tk.Label(fmt, text=label).grid(row=0, column=col, padx=4)
            widget.grid(row=1, column=col, padx=4)
        self.applyFormatButton = tk.Button(fmt, text="Apply", command=self.applyFormat)
        self.applyFormatButton.grid(row=1, column=3, padx=6)
        self.formatReadback = tk.Label(fmt, text="", fg="blue")
        self.formatReadback.grid(row=2, column=0, columnspan=4, sticky="w", padx=4, pady=4)

        # --- réglages image (construits quand la caméra a répondu) ---------------
        self.imageFrame = tk.LabelFrame(self, text="Image settings  (value to set | camera readback .get())")
        self.imageFrame.pack(fill=tk.X, padx=10, pady=6)
        self.unsupportedLabel = tk.Label(self, text="", fg="gray", wraplength=520, justify=tk.LEFT)
        self.unsupportedLabel.pack(anchor="w", padx=10)
        self.showUnreadable = tk.BooleanVar(value=False)
        tk.Checkbutton(self, text="Also show settings the camera cannot read back "
                                  "(risky: some froze the ELP stream)", variable=self.showUnreadable,
                       command=lambda: self._buildPropertyRows(self.app.state.cameraReadback)
                       ).pack(anchor="w", padx=10)

        # --- boutons --------------------------------------------------------
        bottom = tk.Frame(self)
        bottom.pack(fill=tk.X, padx=10, pady=8)
        tk.Button(bottom, text="Re-read", command=lambda: app.manager.sendToCamera("read_properties")
                  ).pack(side=tk.LEFT, padx=2)
        tk.Button(bottom, text="Windows driver panel…", command=lambda: app.manager.sendToCamera("driver_dialog")
                  ).pack(side=tk.LEFT, padx=2)
        saveLoadButtons(bottom, app.state.cameraSettingsDict, self.loadSettings,
                        "camera_settings.json").pack(side=tk.LEFT, padx=10)
        tk.Button(bottom, text="Close", command=self.close).pack(side=tk.RIGHT)

        self.listen("camera_properties", self._onProperties)
        self.listen("camera_stats", self._onStats)
        if app.state.cameraReadback:
            self._onProperties(app.state.cameraReadback)
        if app.state.cameraMeasured:
            self._onStats(app.state.cameraMeasured)
        app.manager.sendToCamera("read_properties")

    # --- format -------------------------------------------------------------
    def applyFormat(self):
        if self.app.recording.isRecording:
            messagebox.showwarning("Recording", "Stop the recording before changing size or FPS.", parent=self)
            return
        try:
            width, height = (int(v) for v in self.resolution.get().lower().split("x"))
            fps = float(self.fps.get())
        except ValueError:
            messagebox.showerror("Invalid value", "Size must be like 1920x1080 and FPS a number.", parent=self)
            return
        fourcc = self.fourcc.get().strip() or "MJPG"
        self.app.state.cameraRequested.update(resolution=f"{width}x{height}", FPS=fps, FOURCC=fourcc)
        self.app.manager.sendToCamera("set_format", width, height, fps, fourcc)

    # --- réglages image -----------------------------------------------------
    def setProperty(self, name):
        entry, _ = self.propertyRows[name]
        try:
            value = float(entry.get())
        except ValueError:
            messagebox.showerror("Invalid value", f"{name}: enter a number.", parent=self)
            return
        self.app.state.cameraRequested[name] = value
        self.app.manager.sendToCamera("set_property", name, value)

    def _buildPropertyRows(self, values: dict):
        for widget in self.imageFrame.winfo_children():
            widget.destroy()
        self.propertyRows.clear()
        names = [n for n in values if n not in FORMAT_KEYS]
        supported = self._visibleNames(values)
        for row, name in enumerate(supported):
            tk.Label(self.imageFrame, text=name, width=15, anchor="w").grid(row=row, column=0, padx=4)
            entry = tk.Entry(self.imageFrame, width=10)
            entry.grid(row=row, column=1)
            entry.bind("<Return>", lambda e, n=name: self.setProperty(n))
            tk.Button(self.imageFrame, text="Apply", command=lambda n=name: self.setProperty(n)
                      ).grid(row=row, column=2, padx=4)
            readback = tk.Label(self.imageFrame, text="", width=12, anchor="w", fg="blue")
            readback.grid(row=row, column=3)
            tk.Label(self.imageFrame, text=HINTS.get(name, ""), fg="gray").grid(row=row, column=4, sticky="w")
            self.propertyRows[name] = (entry, readback)
            requested = self.app.state.cameraRequested.get(name, values[name])
            entry.insert(0, "" if requested is None else f"{requested:g}")
        unsupported = sorted(set(names) - set(supported))
        self.unsupportedLabel.configure(
            text=("Not readable on this camera (hidden): " + ", ".join(unsupported)) if unsupported else "")
        self._onProperties(values)

    def _visibleNames(self, values: dict) -> list[str]:
        """Réglages affichés : ceux que la caméra relit, plus l'exposition, plus tout si la case est cochée."""
        return [n for n in values if n not in FORMAT_KEYS
                and (values[n] is not None or n in ALWAYS_SHOWN or self.showUnreadable.get())]

    def _onProperties(self, values: dict):
        if list(self.propertyRows) != self._visibleNames(values):
            self._buildPropertyRows(values)
            return
        for name, (_, readback) in self.propertyRows.items():
            value = values.get(name)
            readback.configure(text="(not readable)" if value is None else f"{value:g}")
        w, h, fps = values.get("FRAME_WIDTH"), values.get("FRAME_HEIGHT"), values.get("FPS")
        self.formatReadback.configure(
            text=f"Camera readback: {_fmt(w)}x{_fmt(h)}  {_fmt(fps)} fps  {values.get('FOURCC') or '?'}")
        if not self.resolution.get() and w and h:
            self.resolution.set(f"{w:g}x{h:g}")
        if not self.fps.get() and fps:
            self.fps.insert(0, f"{fps:g}")

    def _onStats(self, stats: dict):
        fps = stats.get("measured_fps")
        self.measuredLabel.configure(text=(
            f"FPS (from timestamps) : {fps:.2f}\n" if fps else "FPS (from timestamps) : ?\n") + (
            f"Image size            : {stats['measured_width']}x{stats['measured_height']}\n"
            f"Mean level (0-255)    : {stats['mean_level']:.1f}   <- changes with exposure / gain"))

    # --- chargement d'un JSON -------------------------------------------------
    def loadSettings(self, data: dict):
        """Réapplique les valeurs *demandées* d'un fichier camera_settings.json."""
        requested = data.get("requested", {})
        if "resolution" in requested:
            self.resolution.set(requested["resolution"])
            self.fps.delete(0, tk.END)
            self.fps.insert(0, str(requested.get("FPS", "")))
            self.fourcc.set(requested.get("FOURCC", "MJPG"))
            self.applyFormat()
        for name, (entry, _) in self.propertyRows.items():   # ordre caméra : AUTO_EXPOSURE avant EXPOSURE
            if name in requested:
                entry.delete(0, tk.END)
                entry.insert(0, f"{requested[name]:g}")
                self.setProperty(name)


def _fmt(value):
    return "?" if value is None else f"{value:g}"
