"""Pop-up "Select model (inference)" : choisir le modèle DLC-Live exporté (.pt) et le charger.

Le modèle tourne dans son propre process (processes/closedLoopProcess.py), sur la dernière
image disponible. Une fois chargé, il tourne en continu (aperçu) : les marqueurs s'affichent
sur la vidéo et la rule de décision s'évalue en direct. Les stimulations restent en pause
tant qu'un enregistrement closed-loop n'est pas lancé et que play n'est pas pressé.
"""
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from gui.widgets import Popup


class ModelDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Select model (inference)")
        model = app.state.model or {}
        self.kind = tk.StringVar(value=model.get("kind", "dlclive"))
        kindRow = tk.Frame(self)
        kindRow.pack(fill=tk.X, padx=10, pady=(10, 4))
        tk.Radiobutton(kindRow, text="DLC-Live (PyTorch, exported .pt)", variable=self.kind, value="dlclive"
                       ).pack(side=tk.LEFT)
        if app.allowFakeCamera:
            tk.Radiobutton(kindRow, text="Fake model (test)", variable=self.kind, value="fake").pack(side=tk.LEFT)

        pathRow = tk.Frame(self)
        pathRow.pack(fill=tk.X, padx=10, pady=4)
        self.path = tk.StringVar(value=model.get("path", ""))
        tk.Entry(pathRow, textvariable=self.path, width=55).pack(side=tk.LEFT)
        tk.Button(pathRow, text="Browse…", command=self.browse).pack(side=tk.LEFT, padx=4)

        options = tk.Frame(self)
        options.pack(fill=tk.X, padx=10, pady=4)
        tk.Label(options, text="Precision").grid(row=0, column=0)
        self.precision = ttk.Combobox(options, values=["FP32", "FP16"], width=6, state="readonly")
        self.precision.set(model.get("precision", "FP32"))
        self.precision.grid(row=1, column=0, padx=4)
        tk.Label(options, text="Device").grid(row=0, column=1)
        self.device = ttk.Combobox(options, values=["auto", "cuda", "cpu"], width=6, state="readonly")
        self.device.set(model.get("device") or "auto")
        self.device.grid(row=1, column=1, padx=4)
        tk.Label(options, text="Resize").grid(row=0, column=2)
        self.resize = tk.Entry(options, width=6)
        self.resize.insert(0, str(model.get("resize") or 1.0))
        self.resize.grid(row=1, column=2, padx=4)
        tk.Label(options, text="(0.5 = image halved before inference: faster)", fg="gray").grid(row=1, column=3)

        buttons = tk.Frame(self)
        buttons.pack(fill=tk.X, padx=10, pady=6)
        tk.Button(buttons, text="Load", width=10, command=self.load).pack(side=tk.LEFT, padx=2)
        tk.Button(buttons, text="Unload", width=10, command=self.unload).pack(side=tk.LEFT, padx=2)
        tk.Button(buttons, text="Close", command=self.close).pack(side=tk.RIGHT)

        self.status = tk.Label(self, text="", anchor="w", justify=tk.LEFT, wraplength=520)
        self.status.pack(fill=tk.X, padx=10)
        self.live = tk.Label(self, text="", anchor="w", justify=tk.LEFT, font=("TkFixedFont", 9))
        self.live.pack(fill=tk.X, padx=10, pady=(4, 10))
        self.lastLiveUpdate = 0.0

        self.listen("model_status", lambda text: self._setStatus(text, "black"))
        self.listen("model_error", lambda text: self._setStatus(f"Error: {text}", "red"))
        self.listen("model_ready", self._onReady)
        self.listen("cl_frame", self._onFrame)
        if app.state.markers and app.manager.isClosedLoopRunning():
            self._onReady({"markers": app.state.markers, "init_s": 0})

    def browse(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Exported DLC model", "*.pt"), ("All", "*.*")])
        if path:
            self.path.set(path)

    def load(self):
        if self.app.recording.poseLogActive or self.app.recording.testRunning:
            messagebox.showinfo("Model", "Stop the recording or the end-to-end test first.", parent=self)
            return
        try:
            resize = float(self.resize.get())
            assert 0 < resize <= 1
        except (ValueError, AssertionError):
            messagebox.showerror("Model", "Resize must be a number between 0 and 1.", parent=self)
            return
        if self.kind.get() == "dlclive" and not self.path.get():
            messagebox.showinfo("Model", "Choose the exported model file (.pt).", parent=self)
            return
        spec = {"kind": self.kind.get(), "path": self.path.get(), "precision": self.precision.get(),
                "device": None if self.device.get() == "auto" else self.device.get(),
                "resize": None if resize == 1 else resize}
        self.app.state.model, self.app.state.markers = spec, []
        self.app.manager.startClosedLoop(spec)
        self._setStatus("Starting…", "black")

    def unload(self):
        if self.app.recording.poseLogActive or self.app.recording.testRunning:
            messagebox.showinfo("Model", "Stop the recording or the end-to-end test first.", parent=self)
            return
        self.app.manager.stopClosedLoop()
        self.app.state.markers = []
        self._setStatus("Model unloaded.", "black")
        self.live.configure(text="")

    def _onReady(self, info):
        self._setStatus(f"Ready ({len(info['markers'])} markers: {', '.join(info['markers'])}).", "dark green")

    def _onFrame(self, frame):
        if time.perf_counter() - self.lastLiveUpdate < 0.5:
            return
        self.lastLiveUpdate = time.perf_counter()
        latency = (frame["done_ns"] - frame["frame_ns"]) / 1e6
        self.live.configure(text=f"Inference: {frame['inference_ms']:.1f} ms   frame -> pose: {latency:.1f} ms")

    def _setStatus(self, text, color):
        self.status.configure(text=text, fg=color)
