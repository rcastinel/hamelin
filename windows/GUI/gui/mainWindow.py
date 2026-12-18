"""Fenêtre principale : le layout de frontend2.py, avec chaque bouton branché.

Ce process ne fait que l'interface. La caméra, l'enregistrement, l'inférence et les
devices tournent dans leurs propres process (voir processes/processManager.py).
Sous les trois panneaux, un bandeau affiche en temps réel la décision, la sortie des
rules et l'état des devices.
"""
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox

import cv2

from config import BAND_HEIGHT, BAND_REDRAW_MS, DISPLAY_PERIOD_MS, VIDEO_VIEW_SIZE, WINDOW_MARGIN
from core.appState import AppState
from core.eventBus import EventBus
from core.recordingController import RecordingController
from gui.dialogs.animalDialog import AnimalDialog
from gui.dialogs.areasDialog import AreasDialog
from gui.dialogs.calibrationDialog import CalibrationDialog
from gui.dialogs.cameraSelectDialog import CameraSelectDialog
from gui.dialogs.cameraSettingsDialog import CameraSettingsDialog
from gui.dialogs.devicesDialog import DevicesDialog
from gui.dialogs.metadataDialog import MetadataDialog
from gui.dialogs.modelDialog import ModelDialog
from gui.dialogs.recordingDialog import ClosedLoopRecordingDialog, RecordingDialog
from gui.dialogs.rulesDialog import RulesDialog
from gui.overlays import drawHistogram, drawPolygon, hexToBgr, OverlayRenderer
from gui.signalBand import SignalBand
from gui.videoView import VideoView
from processes.processManager import ProcessManager


class MainWindow:
    def __init__(self, allowFakeCamera: bool = False):
        self.allowFakeCamera = allowFakeCamera
        self.state = AppState()
        self.bus = EventBus()
        self.manager = ProcessManager(self.bus)
        self.recording = RecordingController(self.manager, self.state, self.bus)
        self.overlays = OverlayRenderer()
        self.overlays.addLayer("areas", self._drawAreas)
        self.overlays.addLayer("pose", self._drawPose)
        self.latestPose = None          # dernier résultat du process closed-loop

        self.playing = False
        self.currentFrame = None        # dernière image brute affichée (pleine résolution)
        self.currentFid = -1
        self.needsRedraw = False
        self.areaBeingDrawn = None      # zone en cours de tracé : son ancien contour est masqué
        self.popups = {}

        self.root = tk.Tk()
        self.root.title("Closed-loop experiment")
        self._buildLayout()
        self._listenToEvents()
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    # ------------------------------------------------------------------ layout
    def _buildLayout(self):
        root = self.root
        videoSize = self._videoSize()
        left_panel = tk.Frame(root, width=200, height=200)
        left_panel.grid(row=0, column=0)
        center_panel = tk.Frame(root, width=videoSize[0], height=videoSize[1], background="red")
        center_panel.grid(row=0, column=1)
        right_panel = tk.Frame(root, width=200, height=200)
        right_panel.grid(row=0, column=2)
        self.videoView = VideoView(center_panel, videoSize)
        self.band = SignalBand(root, BAND_HEIGHT)
        self.band.grid(row=1, column=0, columnspan=3, sticky="ew")

        def button(parent, text, command=None, enabled=True):
            b = tk.Button(parent, text=text, command=command, state=tk.NORMAL if enabled else tk.DISABLED)
            b.pack()
            return b

        tk.Label(left_panel, text="Camera, devices and DL settings").pack()
        button(left_panel, "Select camera source", lambda: self.openPopup(CameraSelectDialog))
        button(left_panel, "Camera settings", lambda: self.openPopup(CameraSettingsDialog, needsCamera=True))
        button(left_panel, "Calibration", lambda: self.openPopup(CalibrationDialog, needsCamera=True))
        button(left_panel, "Select devices", lambda: self.openPopup(DevicesDialog))
        button(left_panel, "Metadata", lambda: self.openPopup(MetadataDialog))
        button(left_panel, "Select model (inference)", lambda: self.openPopup(ModelDialog, needsCamera=True))

        tk.Label(left_panel, text="Streaming controls").pack()
        self.playButton = button(left_panel, "Play/pause live stream", self.togglePlay)
        self.histogramButton = button(left_panel, "Show histogram", self.toggleHistogram)
        button(left_panel, "Save frame", self.saveFrame)

        tk.Label(right_panel, text="Experience settings").pack()
        button(right_panel, "Select areas", lambda: self.openPopup(AreasDialog, needsCamera=True))
        button(right_panel, "Select animal", lambda: self.openPopup(AnimalDialog))
        button(right_panel, "Setup rules", lambda: self.openPopup(RulesDialog))

        tk.Label(right_panel, text="Experience controls").pack()
        button(right_panel, "Run baseline recording", lambda: self.openPopup(RecordingDialog, needsCamera=True))
        button(right_panel, "Run closed-loop recording",
               lambda: self.openPopup(ClosedLoopRecordingDialog, needsCamera=True))
        self.stimsButton = button(right_panel, "Play/pause stimulations", self.toggleStims)

    def _videoSize(self) -> tuple[int, int]:
        """Panneau vidéo en 4:3, réduit si l'écran n'a pas la place pour la vidéo + le bandeau."""
        height = min(VIDEO_VIEW_SIZE[1], self.root.winfo_screenheight() - BAND_HEIGHT - WINDOW_MARGIN)
        height = max(height, 300)
        return int(height * 4 / 3), height

    def openPopup(self, popupClass, needsCamera=False):
        """Une seule pop-up de chaque type : si elle est déjà ouverte, on la ramène devant."""
        popup = self.popups.get(popupClass)
        if popup is not None and popup.winfo_exists():
            popup.lift()
            return popup
        if needsCamera and not self.manager.isCameraRunning():
            messagebox.showinfo("No camera", "Select a camera source first.", parent=self.root)
            return None
        if popupClass in (AreasDialog, RulesDialog) and self.recording.locked:
            messagebox.showinfo("Locked", "Areas and rules are locked during a closed-loop recording or an end-to-end test.",
                                parent=self.root)
            return None
        popup = popupClass(self)
        self.popups[popupClass] = popup
        return popup

    # ------------------------------------------------------------------ événements des process
    def _listenToEvents(self):
        self.bus.subscribe("camera_opened", self._onCameraOpened)
        self.bus.subscribe("camera_properties", lambda values: self.state.cameraReadback.update(values))
        self.bus.subscribe("camera_stats", lambda stats: self.state.cameraMeasured.update(stats))
        self.bus.subscribe("camera_error", self._onCameraError)
        self.bus.subscribe("camera_message", lambda text: messagebox.showinfo("Camera", text, parent=self.root))
        self.bus.subscribe("recording_error", lambda text: messagebox.showerror("Recording", text, parent=self.root))
        self.bus.subscribe("model_ready", self._onModelReady)
        self.bus.subscribe("cl_frame", self._onClosedLoopFrame)
        self.bus.subscribe("device_state", self._onDeviceState)
        self.bus.subscribe("stims_changed", lambda playing: self.stimsButton.configure(
            relief=tk.SUNKEN if playing else tk.RAISED))
        self.bus.subscribe("cl_error", lambda text: messagebox.showerror("Rules", text, parent=self.root))
        self.bus.subscribe("closed_loop_died", self._onClosedLoopDied)

    def _onCameraOpened(self, info):
        self.currentFid = -1                      # les numéros d'image repartent de 0
        self.state.cameraInfo = info
        self.state.cameraReadback.clear()
        self.state.cameraMeasured.clear()
        self._setPlaying(True)

    def _onCameraError(self, text):
        self._setPlaying(False)
        if self.recording.isRecording:
            self.recording.stop()
        if not self._isOpen(CameraSelectDialog):      # sinon la pop-up affiche déjà l'erreur
            messagebox.showerror("Camera", text, parent=self.root)

    def _isOpen(self, popupClass) -> bool:
        popup = self.popups.get(popupClass)
        return popup is not None and popup.winfo_exists()

    def closedLoopEditorsOpen(self) -> bool:
        return self._isOpen(AreasDialog) or self._isOpen(RulesDialog)

    # ------------------------------------------------------------------ closed-loop
    def pushClosedLoopConfig(self) -> None:
        """Envoie décision, rules et zones au process closed-loop (aperçu en direct)."""
        if not self.recording.locked:
            self.manager.sendToClosedLoop("configure", self.state.decision, self.state.rules,
                                          self.state.areasForClosedLoop())

    def toggleStims(self):
        if not self.recording.toggleStims():
            messagebox.showinfo("Stimulations", "Stimulations can only be played during a closed-loop recording.",
                                parent=self.root)

    def _onModelReady(self, info):
        self.state.markers = info["markers"]
        self.pushClosedLoopConfig()

    def _onClosedLoopFrame(self, frame):
        self.latestPose = frame
        t = frame["done_ns"]
        self.band.push("Decision", t, int(frame["sure"]))
        for rule in self.state.rules:
            if rule["id"] in frame["outputs"]:
                self.band.push(f"Rule '{rule['name']}': action", t, frame["outputs"][rule["id"]])
        if not self.playing:
            self.needsRedraw = True

    def _onDeviceState(self, state):
        ruleId, index = state["key"].rsplit("#", 1)
        rule = next((r for r in self.state.rules if r["id"] == ruleId), None)
        name = f"{state['device']}: {rule['name'] if rule else ruleId} #{int(index) + 1}"
        description = self.state.deviceDescriptions.get(state["device"], {})
        action = rule["actions"][int(index)]["action"] if rule and int(index) < len(rule["actions"]) else None
        valueRange = description.get("actions", {}).get(action, {}).get("state_range", (0, 1))
        self.band.push(name, state["t_ns"], state["value"], tuple(valueRange))

    def _onClosedLoopDied(self, text):
        self.latestPose = None
        if self.recording.stimsPlaying:                # le bouton repasse en pause
            self.recording.toggleStims()
        messagebox.showerror("Closed loop", text, parent=self.root)

    # ------------------------------------------------------------------ boutons de streaming
    def togglePlay(self):
        if self.manager.isCameraRunning():
            self._setPlaying(not self.playing)

    def _setPlaying(self, playing: bool):
        self.playing = playing
        self.playButton.configure(relief=tk.SUNKEN if playing else tk.RAISED)
        self.needsRedraw = True

    def toggleHistogram(self):
        if "histogram" in self.overlays.layers:
            self.overlays.removeLayer("histogram")
            self.histogramButton.configure(relief=tk.RAISED)
        else:
            self.overlays.addLayer("histogram", lambda img, scale, frame: drawHistogram(img, frame))
            self.histogramButton.configure(relief=tk.SUNKEN)
        self.needsRedraw = True

    def saveFrame(self):
        if self.currentFrame is None:
            messagebox.showinfo("Save frame", "No frame to save yet.", parent=self.root)
            return
        frame = self.currentFrame.copy()          # image brute, sans overlay
        name = f"frame_{datetime.now().strftime('%d-%m-%Y_%H-%M-%S')}.png"
        path = filedialog.asksaveasfilename(parent=self.root, initialfile=name, defaultextension=".png",
                                            filetypes=[("PNG", "*.png"), ("TIFF", "*.tif"), ("JPEG", "*.jpg")])
        if path:
            ok, data = cv2.imencode("." + path.rsplit(".", 1)[-1], frame)
            if ok:
                data.tofile(path)                # tofile : marche aussi avec des accents dans le chemin

    # ------------------------------------------------------------------ boucle d'affichage
    def refresh(self):
        self.manager.poll()
        if self.playing:
            latest = self.manager.latestFrame(newerThan=self.currentFid)
            if latest is not None:
                self.currentFid, _, self.currentFrame = latest
                self.needsRedraw = True
        if self.needsRedraw and self.currentFrame is not None:
            self._render()
        self.root.after(DISPLAY_PERIOD_MS, self.refresh)

    def _redrawBand(self):
        self.band.redraw()
        self.root.after(BAND_REDRAW_MS, self._redrawBand)

    def _render(self):
        self.needsRedraw = False
        frame = self.currentFrame
        scale = self.videoView.fitScale(frame.shape)
        size = (max(1, int(frame.shape[1] * scale)), max(1, int(frame.shape[0] * scale)))
        display = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
        if display.ndim == 2:
            display = cv2.cvtColor(display, cv2.COLOR_GRAY2BGR)
        self.overlays.draw(display, scale, frame, isLive=self.playing, isRecording=self.recording.isRecording)
        self.videoView.show(display, scale)

    def requestRedraw(self):
        """À appeler quand un overlay change alors que l'image est en pause."""
        self.needsRedraw = True

    def _drawPose(self, img, scale, frame):
        """Marqueurs du modèle : pleins s'ils sont présents, creux sinon ; croix = point de référence."""
        pose = self.latestPose
        if pose is None or not self.manager.isClosedLoopRunning():
            return
        minConfidence = self.state.decision.get("min_confidence", 0.5)
        for x, y, p in pose["pose"]:
            center = (int(x * scale), int(y * scale))
            cv2.circle(img, center, 4, (0, 165, 255), -1 if p >= minConfidence else 1, cv2.LINE_AA)
        if pose["point"]:
            x, y = pose["point"]
            cv2.drawMarker(img, (int(x * scale), int(y * scale)), (255, 255, 0), cv2.MARKER_CROSS, 14, 2)

    def _drawAreas(self, img, scale, frame):
        for area in self.state.areas:
            if area.visible and area.points and area is not self.areaBeingDrawn:
                drawPolygon(img, area.points, hexToBgr(area.color), scale, name=area.name)

    # ------------------------------------------------------------------ démarrage / arrêt
    def run(self):
        self.root.after(DISPLAY_PERIOD_MS, self.refresh)
        self.root.after(BAND_REDRAW_MS, self._redrawBand)
        self.root.mainloop()

    def quit(self):
        if self.recording.isRecording:
            if not messagebox.askyesno("Quit", "A recording is running. Stop it and quit?", parent=self.root):
                return
            self.recording.stop()
        self.manager.shutdown()      # le recorder finit d'écrire avant de s'arrêter
        self.manager.poll()          # dernier "recording_stopped" -> session.json complété
        self.root.destroy()
