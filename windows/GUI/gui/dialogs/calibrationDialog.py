"""Pop-up "Calibration" (mire ChArUco ou damier), en deux étapes :

1. Distorsion de l'objectif (K, D) : on capture 20-40 images de la mire en la
   promenant dans tout le champ (bords et coins surtout), puis "Compute".
2. Arène (optionnel) : on clique sur l'image des points dont on connaît la
   position réelle en cm -> homographie H (pixels -> cm).

Pendant que la pop-up est ouverte, les coins détectés sur le live sont affichés.
Une image test, prise avant le calcul, est montrée avant / après correction.
Le test de latence de la caméra s'ouvre aussi d'ici.
"""
import glob
import os
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cv2
import numpy as np

from PIL import Image, ImageTk

from calibration.arena import computeArenaHomography
from calibration.intrinsics import calibrateIntrinsics, undistortImage
from calibration.targets import Charuco, Chessboard
from core.jsonStore import loadJson, saveJson
from gui.dialogs.endToEndTestDialog import EndToEndTestDialog
from gui.dialogs.latencyTestDialog import LatencyTestDialog
from gui.pointPicker import PointPicker
from gui.widgets import Popup

LIVE_DETECTION_PERIOD_S = 0.3
AUTO_CAPTURE_DELAY_S = 1.5
AUTO_CAPTURE_MIN_MOVE = 0.05        # déplacement minimal de la mire (fraction de la largeur)
TEST_IMAGE_WIDTH = 480              # largeur de l'affichage avant | après


class CalibrationDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Calibration")
        self.frames = []                  # images de la mire capturées (niveaux de gris)
        self.target = None
        self.lock = threading.Lock()      # la mire est utilisée par plusieurs threads
        self.liveCorners = None           # coins détectés sur l'image affichée
        self.computeResult = None
        self.lastAutoCapture, self.lastAutoCenter = 0.0, None
        self.picker = None
        self.running = True
        self.testImage = None             # image prise pour vérifier la correction

        self._buildBoardSection()
        self._buildCaptureSection()
        self._buildComputeSection()
        self._buildCheckSection()
        self._buildArenaSection()
        bottom = tk.Frame(self)
        bottom.pack(fill=tk.X, padx=10, pady=8)
        tk.Button(bottom, text="Save JSON…", command=self.save).pack(side=tk.LEFT, padx=2)
        tk.Button(bottom, text="Load JSON…", command=self.load).pack(side=tk.LEFT, padx=2)
        tk.Button(bottom, text="Camera latency test…",
                  command=lambda: app.openPopup(LatencyTestDialog, needsCamera=True)).pack(side=tk.LEFT, padx=(10, 2))
        tk.Button(bottom, text="Run end-to-end latency test…",
                  command=lambda: app.openPopup(EndToEndTestDialog, needsCamera=True)).pack(side=tk.LEFT, padx=2)
        tk.Button(bottom, text="Close", command=self.close).pack(side=tk.RIGHT)

        if app.state.calibration:
            self._setBoardFields(app.state.calibration.get("board", {}))
            self._showResult()
        self.applyBoard()
        app.overlays.addLayer("calibration", self._drawLiveCorners)
        threading.Thread(target=self._liveDetectionLoop, daemon=True).start()
        self.after(300, self._poll)

    # ------------------------------------------------------------------ interface
    def _buildBoardSection(self):
        box = tk.LabelFrame(self, text="Board (cols/rows: ChArUco = squares, chessboard = inner corners)")
        box.pack(fill=tk.X, padx=10, pady=6)
        self.kind = ttk.Combobox(box, values=["ChArUco", "Chessboard"], width=11, state="readonly")
        self.kind.set("ChArUco")
        self.fields = {}
        tk.Label(box, text="Type").grid(row=0, column=0)
        self.kind.grid(row=1, column=0, padx=4)
        for col, (key, label, default) in enumerate((("cols", "Cols", 5), ("rows", "Rows", 7),
                                                     ("square", "Square (mm)", 30), ("marker", "Marker (mm)", 22)),
                                                    start=1):
            tk.Label(box, text=label).grid(row=0, column=col)
            entry = tk.Entry(box, width=8)
            entry.insert(0, str(default))
            entry.grid(row=1, column=col, padx=4, pady=(0, 4))
            self.fields[key] = entry
        tk.Button(box, text="Apply", command=self.applyBoard).grid(row=1, column=5, padx=6)

    def _buildCaptureSection(self):
        box = tk.LabelFrame(self, text="1. Capture board images (move it over the whole field)")
        box.pack(fill=tk.X, padx=10, pady=6)
        row = tk.Frame(box)
        row.pack(fill=tk.X, padx=4, pady=4)
        self.captureButton = tk.Button(row, text="Capture frame", command=self.captureCurrentFrame)
        self.captureButton.pack(side=tk.LEFT, padx=2)
        self.autoCapture = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text="Auto capture", variable=self.autoCapture).pack(side=tk.LEFT, padx=6)
        tk.Button(row, text="Load folder…", command=self.loadFolder).pack(side=tk.LEFT, padx=2)
        tk.Button(row, text="Clear", command=self.clearFrames).pack(side=tk.LEFT, padx=2)
        self.captureStatus = tk.Label(box, text="", anchor="w")
        self.captureStatus.pack(fill=tk.X, padx=6, pady=(0, 4))

    def _buildComputeSection(self):
        box = tk.LabelFrame(self, text="2. Lens distortion")
        box.pack(fill=tk.X, padx=10, pady=6)
        row = tk.Frame(box)
        row.pack(fill=tk.X, padx=4, pady=4)
        self.fisheye = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text="Fisheye model (if edges stay badly corrected)", variable=self.fisheye
                       ).pack(side=tk.LEFT)
        self.computeButton = tk.Button(row, text="Compute", command=self.compute)
        self.computeButton.pack(side=tk.RIGHT)
        self.resultText = tk.Text(box, height=9, width=70, font=("TkFixedFont", 9))
        self.resultText.pack(padx=4, pady=4)

    def _buildCheckSection(self):
        box = tk.LabelFrame(self, text="Check: test image before | after correction")
        box.pack(fill=tk.X, padx=10, pady=6)
        tk.Button(box, text="Take test image", command=self.takeTestImage).pack(anchor="w", padx=4, pady=4)
        self.testImageLabel = tk.Label(box, text="Take a test image (e.g. before computing) to compare.",
                                       fg="gray")
        self.testImageLabel.pack(padx=4, pady=(0, 4))

    def _buildArenaSection(self):
        box = tk.LabelFrame(self, text="3. Arena: real positions of points to click, in cm (x,y;x,y;…)")
        box.pack(fill=tk.X, padx=10, pady=6)
        self.arenaPoints = tk.Entry(box, width=50)
        self.arenaPoints.insert(0, "0,0;60,0;60,60;0,60")
        self.arenaPoints.pack(side=tk.LEFT, padx=4, pady=4)
        tk.Button(box, text="Click points on image", command=self.pickArenaPoints).pack(side=tk.LEFT, padx=4)
        self.arenaStatus = tk.Label(self, text="", fg="gray", wraplength=520, justify=tk.LEFT)
        self.arenaStatus.pack(anchor="w", padx=10)

    # ------------------------------------------------------------------ mire
    def _boardParams(self) -> dict:
        params = {"kind": self.kind.get()}
        for key, entry in self.fields.items():
            params[key] = float(entry.get()) if key in ("square", "marker") else int(entry.get())
        return params

    def applyBoard(self):
        """Crée la mire à partir des champs (seulement quand on clique sur Apply)."""
        try:
            params = self._boardParams()
            if params["kind"] == "ChArUco":
                target = Charuco(params["cols"], params["rows"], params["square"], params["marker"])
            else:
                target = Chessboard(params["cols"], params["rows"], params["square"])
        except (ValueError, RuntimeError) as error:
            messagebox.showerror("Calibration", f"Board settings: {error}", parent=self)
            return
        with self.lock:
            self.target = target

    def _setBoardFields(self, board: dict):
        if not board:
            return
        self.kind.set("ChArUco" if board.get("kind") == "charuco" else "Chessboard")
        for key, entry in self.fields.items():
            if board.get(key) is not None:
                entry.delete(0, tk.END)
                entry.insert(0, f"{board[key]:g}")

    # ------------------------------------------------------------------ détection en continu
    def _liveDetectionLoop(self):
        while self.running:
            frame, target = self.app.currentFrame, self.target
            if frame is not None and target is not None:
                with self.lock:
                    _, corners = target.detect(_toGray(frame), fast=True)
                self.liveCorners = corners
            time.sleep(LIVE_DETECTION_PERIOD_S)

    def _drawLiveCorners(self, img, scale, frame):
        if self.liveCorners is None:
            return
        for x, y in self.liveCorners.reshape(-1, 2):
            cv2.circle(img, (int(x * scale), int(y * scale)), 4, (0, 255, 0), 2)

    def _poll(self):
        """Boucle de la pop-up : statut, capture auto, résultat du calcul."""
        if not self.winfo_exists():
            return
        corners = self.liveCorners
        live = f"board detected ({len(corners)} corners)" if corners is not None else "board not detected"
        self.captureStatus.configure(text=f"{len(self.frames)} images captured  |  live: {live}",
                                     fg="dark green" if corners is not None else "black")
        if self.autoCapture.get() and corners is not None:
            self._autoCapture(corners)
        if self.computeResult is not None:
            self._onComputeDone(*self.computeResult)
            self.computeResult = None
        self.app.requestRedraw()
        self.after(300, self._poll)

    # ------------------------------------------------------------------ capture
    def captureCurrentFrame(self):
        frame = self.app.currentFrame
        if frame is None:
            return
        gray = _toGray(frame)
        if self.target is None:
            return
        with self.lock:
            objectPoints, _ = self.target.detect(gray, fast=True)
        if objectPoints is None:
            messagebox.showinfo("Calibration", "Board not found in the current image.", parent=self)
            return
        self.frames.append(gray)

    def _autoCapture(self, corners):
        center = corners.reshape(-1, 2).mean(axis=0)
        width = self.app.currentFrame.shape[1]
        moved = self.lastAutoCenter is None or np.linalg.norm(center - self.lastAutoCenter) > AUTO_CAPTURE_MIN_MOVE * width
        if moved and time.time() - self.lastAutoCapture > AUTO_CAPTURE_DELAY_S:
            self.frames.append(_toGray(self.app.currentFrame))
            self.lastAutoCapture, self.lastAutoCenter = time.time(), center

    def loadFolder(self):
        """Ajoute des images déjà enregistrées (ex. calib_imgs/ de calib_camera.py)."""
        folder = filedialog.askdirectory(parent=self)
        if not folder:
            return
        files = sorted(glob.glob(os.path.join(folder, "*.png")) + glob.glob(os.path.join(folder, "*.jpg")))
        for path in files:
            image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
            if image is not None:
                self.frames.append(image)
        boardFile = os.path.join(folder, "board.json")
        if os.path.exists(boardFile):
            self._setBoardFields(loadJson(boardFile))
            self.applyBoard()

    def clearFrames(self):
        self.frames.clear()

    # ------------------------------------------------------------------ calcul de K, D
    def compute(self):
        if len({f.shape for f in self.frames}) > 1:
            messagebox.showerror("Calibration", "Captured images have different sizes.", parent=self)
            return
        target = self.target
        if target is None:
            messagebox.showerror("Calibration", "Apply valid board settings first.", parent=self)
            return
        self.computeButton.configure(state=tk.DISABLED)
        self.captureButton.configure(state=tk.DISABLED)
        self._setResultText(f"Detecting the board in {len(self.frames)} images and computing…")
        frames, fisheye = list(self.frames), self.fisheye.get()

        def work():
            try:
                with self.lock:
                    detections = [target.detect(g) for g in frames]
                    board = target.toDict()
                usable = [d for d in detections if d[0] is not None]
                size = (frames[0].shape[1], frames[0].shape[0]) if frames else (0, 0)
                result = calibrateIntrinsics(usable, size, fisheye)
                result["board"] = board
                result["n_images_captured"] = len(frames)
                self.computeResult = ("ok", result)
            except Exception as error:
                self.computeResult = ("error", str(error))

        threading.Thread(target=work, daemon=True).start()

    def _onComputeDone(self, status, result):
        self.computeButton.configure(state=tk.NORMAL)
        self.captureButton.configure(state=tk.NORMAL)
        if status == "error":
            self._setResultText(f"Failed: {result}")
            return
        self.app.state.calibration = result          # une nouvelle distorsion invalide l'ancienne arène
        self._showResult()
        self._showTestImage()

    def _showResult(self):
        c = self.app.state.calibration
        if not c or "K" not in c:
            return
        worst = sorted(enumerate(c["per_image_error_px"]), key=lambda t: -t[1])[:3]
        quality = "good" if c["rms_px"] < 0.5 else "OK" if c["rms_px"] < 1 else "poor: remove blurry images"
        cameraSize = self.app.state.frameSize()
        warning = ""
        if cameraSize and list(cameraSize) != list(c["image_size"]):
            warning = (f"\nWARNING: calibrated at {c['image_size'][0]}x{c['image_size'][1]} but the camera is now "
                       f"{cameraSize[0]}x{cameraSize[1]}: recalibrate at the recording resolution.")
        self._setResultText(
            f"Images used: {c['n_images']} / {c.get('n_images_captured', '?')}   size {c['image_size']}\n"
            f"Reprojection error RMS: {c['rms_px']:.3f} px  ({quality})\n"
            f"Worst images: " + ", ".join(f"#{i} {e:.2f}px" for i, e in worst) + "\n"
            f"K = {np.round(np.array(c['K']), 1).tolist()}\n"
            f"D = {np.round(c['D'], 4).tolist()}\n"
            f"Board: {c['board']}" + warning)
        if "H" in c:
            note = "  (always 0 with exactly 4 points: add a 5th point to measure accuracy)" \
                if len(c["arena_error_cm"]) == 4 else ""
            self.arenaStatus.configure(text="Arena error per point (cm): "
                                            + ", ".join(f"{e:.2f}" for e in c["arena_error_cm"]) + note)
        else:
            self.arenaStatus.configure(text="No arena homography yet.")

    def _setResultText(self, text):
        self.resultText.configure(state=tk.NORMAL)
        self.resultText.delete("1.0", tk.END)
        self.resultText.insert("1.0", text)
        self.resultText.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------ image test
    def takeTestImage(self):
        if self.app.currentFrame is not None:
            self.testImage = self.app.currentFrame.copy()
            self._showTestImage()

    def _showTestImage(self):
        """Image test brute à gauche, corrigée par la calibration à droite."""
        if self.testImage is None:
            return
        image = self.testImage if self.testImage.ndim == 3 else cv2.cvtColor(self.testImage, cv2.COLOR_GRAY2BGR)
        calibration = self.app.state.calibration
        h, w = image.shape[:2]
        text = "before | after"
        if not calibration or "K" not in calibration:
            corrected, text = np.zeros_like(image), "before | (compute or load a calibration)"
        elif list(calibration["image_size"]) != [w, h]:
            corrected, text = np.zeros_like(image), "before | (calibration made at another resolution)"
        else:
            corrected = undistortImage(image, calibration)
        both = np.hstack([image, corrected])
        scale = TEST_IMAGE_WIDTH / both.shape[1]
        both = cv2.resize(both, (TEST_IMAGE_WIDTH, int(both.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        self._testPhoto = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(both, cv2.COLOR_BGR2RGB)))
        self.testImageLabel.configure(image=self._testPhoto, text=text, compound=tk.TOP, fg="black")

    # ------------------------------------------------------------------ arène
    def pickArenaPoints(self):
        calibration = self.app.state.calibration
        if not calibration or "K" not in calibration:
            messagebox.showinfo("Arena", "Compute (or load) the lens distortion first.", parent=self)
            return
        try:
            world = [[float(v) for v in p.split(",")] for p in self.arenaPoints.get().split(";") if p.strip()]
            assert len(world) >= 4 and all(len(p) == 2 for p in world)
        except (ValueError, AssertionError):
            messagebox.showerror("Arena", "Enter at least 4 points like 0,0;60,0;60,60;0,60", parent=self)
            return

        def done(pixels):
            self.picker = None
            calibration.update(computeArenaHomography(pixels, world, calibration))
            self._showResult()

        def cancelled():
            self.picker = None
            self.arenaStatus.configure(text="Arena: cancelled.")

        self.arenaStatus.configure(text=f"Click the {len(world)} points IN ORDER: "
                                        + "  ".join(f"{k + 1}=({x:g},{y:g})" for k, (x, y) in enumerate(world))
                                        + "   (right click: undo, Esc: cancel)")
        self.picker = PointPicker(self.app, (0, 255, 255), onDone=done, onCancel=cancelled,
                                  style="points", minPoints=len(world), maxPoints=len(world))
        self.picker.start()

    # ------------------------------------------------------------------ fichiers
    def save(self):
        if not self.app.state.calibration:
            messagebox.showinfo("Calibration", "Nothing to save yet: compute first.", parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", initialfile="calibration.json",
                                            filetypes=[("JSON", "*.json")])
        if not path:
            return
        saveJson(path, self.app.state.calibration)
        if self.frames:                                  # images à côté, pour pouvoir recalculer
            folder = os.path.splitext(path)[0] + "_images"
            os.makedirs(folder, exist_ok=True)
            for k, gray in enumerate(self.frames):
                cv2.imencode(".png", gray)[1].tofile(os.path.join(folder, f"calib_{k:03d}.png"))
            saveJson(os.path.join(folder, "board.json"), self.app.state.calibration.get("board", {}))

    def load(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("JSON", "*.json")])
        if path:
            self.app.state.calibration = loadJson(path)
            self._setBoardFields(self.app.state.calibration.get("board", {}))
            self.applyBoard()
            self._showResult()
            self._showTestImage()

    def close(self):
        self.running = False
        if self.picker is not None:
            self.picker.cancel()
        self.app.overlays.removeLayer("calibration")
        super().close()


def _toGray(frame):
    return frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
