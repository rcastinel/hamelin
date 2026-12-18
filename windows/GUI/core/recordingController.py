"""Démarre / arrête un enregistrement (baseline ou closed-loop) et complète le dossier de session.

Indépendant de la pop-up : si on la ferme pendant l'enregistrement, la fin
(durée atteinte ou arrêt) est quand même notée dans session.json.

En closed-loop, avant de démarrer : les actions des rules sont préparées dans les devices
(paramètres figés pour tout l'enregistrement), et les stimulations sont en pause.
En baseline, si un modèle est chargé, la pose et les instants de chaque image traitée sont
aussi enregistrés (closed_loop.csv), sans aucune stimulation.
"""
from closedloop.rules import actionKey
from config import VIDEO_EXTENSION, VIDEO_FOURCC
from core.session import createSessionFolder, finalizeSession, writeSessionSnapshot


class RecordingController:
    def __init__(self, manager, state, bus):
        self.manager, self.state, self.bus = manager, state, bus
        self.folder = None
        self.lastSummary = None
        self.closedLoopActive = False
        self.poseLogActive = False          # le process closed-loop écrit son journal
        self.testRunning = False            # test de latence de bout en bout en cours
        self.stimsPlaying = False
        bus.subscribe("recording_stopped", self._onStopped)

    @property
    def isRecording(self) -> bool:
        return self.manager.isRecording

    @property
    def locked(self) -> bool:
        """Zones, rules, devices et modèle figés : enregistrement closed-loop ou test de bout en bout."""
        return self.closedLoopActive or self.testRunning

    def start(self, root, name: str, durationS: float | None, closedLoop: bool = False):
        """Crée le dossier de session, y écrit tous les réglages, lance le recorder."""
        if not self.manager.isCameraRunning():
            raise RuntimeError("No camera is running.")
        if self.testRunning:
            raise RuntimeError("An end-to-end latency test is running.")
        if closedLoop:
            self._prepareClosedLoop()
        withModel = closedLoop or (self.manager.isClosedLoopRunning() and bool(self.state.markers))
        folder, start = createSessionFolder(root, name)
        fps = self.state.cameraMeasured.get("measured_fps") or self.state.cameraReadback.get("FPS") or 30.0
        params = {"folder": str(folder), "fps": round(float(fps), 3), "duration_s": durationS,
                  "fourcc": VIDEO_FOURCC, "extension": VIDEO_EXTENSION}
        writeSessionSnapshot(folder, self.state, start, params, closedLoop, withModel)
        self.folder, self.lastSummary = folder, None
        if withModel:
            self.manager.sendToClosedLoop("configure", self.state.decision, self.state.rules,
                                          self.state.areasForClosedLoop())
            self.manager.sendToClosedLoop("start_log", str(folder))
            self.poseLogActive = True
        if closedLoop:
            self.manager.deviceRequest("start_log", str(folder))
            self.closedLoopActive = True
            self._setStims(False)
        self.manager.startRecording(params)
        return folder

    def stop(self) -> None:
        self.manager.stopRecording()

    # --- stimulations ---------------------------------------------------------
    def toggleStims(self) -> bool:
        """Play / pause des stimulations (seulement pendant un enregistrement closed-loop)."""
        if not self.closedLoopActive:
            return False
        self._setStims(not self.stimsPlaying)
        return True

    def _setStims(self, playing: bool):
        self.stimsPlaying = playing
        self.manager.sendToClosedLoop("stims", playing)
        self.bus.publish("stims_changed", playing)

    # --- interne --------------------------------------------------------------
    def _prepareClosedLoop(self):
        if not self.manager.isClosedLoopRunning() or not self.state.markers:
            raise RuntimeError("Load a model first (Select model) and wait until it is ready.")
        items = [(actionKey(rule, i), a["device"], a["action"], a["params"])
                 for rule in self.state.rules if rule["enabled"] for i, a in enumerate(rule["actions"])]
        if not items:
            return
        if not self.manager.areDevicesRunning():
            raise RuntimeError("The rules use devices: connect them first (Select devices).")
        reply = self.manager.deviceRequest("prepare", items)
        if reply[0] != "prepared" or reply[1]:
            details = reply[1] if reply[0] != "prepared" else "\n".join(reply[1])
            raise RuntimeError(f"The devices could not prepare the actions:\n{details}")

    def _onStopped(self, summary: dict) -> None:
        self.lastSummary = summary
        if self.poseLogActive:
            self.manager.sendToClosedLoop("stop_log")
            self.poseLogActive = False
        if self.closedLoopActive:
            self.manager.deviceRequest("stop_all")
            self.manager.deviceRequest("stop_log")
            self.closedLoopActive = False
            self._setStims(False)
        if self.folder is not None:
            finalizeSession(self.folder, self.state, summary)
