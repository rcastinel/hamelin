"""Côté interface : démarre / arrête les process et relaie leurs événements.

    GUI ──commandes──> acquisition ──images──> ring buffer partagé ─┬─> recorder (toutes)
                                    └─ frameEvent ─┐                ├─> GUI (dernière)
                                                   ▼                └─> closed-loop (dernière)
    GUI ──commandes──> closed-loop ──ordres "fire" (Pipe rapide)──> devices
    GUI <──requêtes / réponses (Pipe)──> devices
    tous les process ──événements──> une seule Queue ──> poll() ──> EventBus
"""
import multiprocessing as mp
import queue

from config import RING_SLOTS
from ipc.sharedRing import FrameRing
from processes.acquisitionProcess import runAcquisition
from processes.closedLoopProcess import runClosedLoop
from processes.deviceProcess import runDevices
from processes.recorderProcess import runRecorder

DEVICE_START_TIMEOUT_S = 60      # chargement de la DLL .NET + connexion USB
DEVICE_REQUEST_TIMEOUT_S = 30


class ProcessManager:
    def __init__(self, bus):
        self.bus = bus
        self.events = mp.Queue()
        self.ring = None
        self.isRecording = False
        self.frameEvent = mp.Event()                      # levé par le process caméra à chaque image
        self.fireReceiver, self.fireSender = mp.Pipe(duplex=False)   # closed-loop -> devices

        self.recorderCommands, self.recorderStop = mp.Queue(), mp.Event()
        self.recorder = mp.Process(target=runRecorder, name="recorder",
                                   args=(self.recorderCommands, self.events, self.recorderStop))
        self.recorder.start()
        self.acquisition = self.closedLoop = self.devices = None

    # --- caméra -----------------------------------------------------------
    def openCamera(self, cameraFactory) -> None:
        """Lance le process caméra. Le résultat arrive par "camera_opened" ou "camera_error"."""
        self.closeCamera()
        self.cameraCommands, self.cameraStop = mp.Queue(), mp.Event()
        self.acquisition = mp.Process(target=runAcquisition, name="acquisition",
                                      args=(cameraFactory, self.cameraCommands, self.events,
                                            self.cameraStop, RING_SLOTS, self.frameEvent))
        self.acquisition.start()

    def closeCamera(self) -> None:
        if self.acquisition is None:
            return
        self.cameraStop.set()
        _join(self.acquisition, 5)
        self.acquisition = None
        self._setRing(None)

    def isCameraRunning(self) -> bool:
        return self.acquisition is not None and self.acquisition.is_alive()

    def sendToCamera(self, *command) -> None:
        if self.isCameraRunning():
            self.cameraCommands.put(command)

    # --- enregistrement ---------------------------------------------------
    def startRecording(self, params: dict) -> None:
        self.recorderCommands.put(("start", params))

    def stopRecording(self) -> None:
        self.recorderCommands.put(("stop",))

    # --- closed-loop (modèle) ---------------------------------------------
    def startClosedLoop(self, modelSpec: dict) -> None:
        """Charge le modèle dans son process. Réponse : "model_ready" ou "model_error"."""
        self.stopClosedLoop()
        self.closedLoopCommands, self.closedLoopStop = mp.Queue(), mp.Event()
        self.closedLoop = mp.Process(target=runClosedLoop, name="closed-loop",
                                     args=(modelSpec, self.ring.spec() if self.ring else None, self.frameEvent,
                                           self.closedLoopCommands, self.events, self.fireSender,
                                           self.closedLoopStop))
        self.closedLoop.start()

    def stopClosedLoop(self) -> None:
        if self.closedLoop is None:
            return
        self.closedLoopStop.set()
        _join(self.closedLoop, 10)
        self.closedLoop = None
        self.deviceRequest("stop_all")

    def isClosedLoopRunning(self) -> bool:
        return self.closedLoop is not None and self.closedLoop.is_alive()

    def sendToClosedLoop(self, *command) -> None:
        if self.isClosedLoopRunning():
            self.closedLoopCommands.put(command)

    # --- devices -----------------------------------------------------------
    def startDevices(self, specs: list[dict]) -> dict:
        """Charge et connecte les drivers ; renvoie leur description (ou l'erreur de chacun)."""
        self.stopDevices()
        self.deviceConn, childConn = mp.Pipe()
        self.devicesStop = mp.Event()
        self.devices = mp.Process(target=runDevices, name="devices",
                                  args=(specs, self.fireReceiver, childConn, self.events, self.devicesStop))
        self.devices.start()
        if not self.deviceConn.poll(DEVICE_START_TIMEOUT_S):
            self.stopDevices()
            raise TimeoutError("The devices did not answer.")
        return self.deviceConn.recv()[1]

    def stopDevices(self) -> None:
        if self.devices is None:
            return
        self.devicesStop.set()
        _join(self.devices, 10)
        self.devices = None

    def areDevicesRunning(self) -> bool:
        return self.devices is not None and self.devices.is_alive()

    def deviceRequest(self, *request, timeout=DEVICE_REQUEST_TIMEOUT_S):
        """Requête au process devices, en attendant sa réponse. None si pas de devices."""
        if not self.areDevicesRunning():
            return None
        self.deviceConn.send(request)
        if not self.deviceConn.poll(timeout):
            raise TimeoutError(f"No answer from the devices to '{request[0]}'.")
        return self.deviceConn.recv()

    # --- images -----------------------------------------------------------
    def latestFrame(self, newerThan: int = -1):
        """(fid, timestampNs, image) de la dernière image si son numéro est > newerThan, sinon None.
        L'image renvoyée est une copie : on peut la garder (pause, sauvegarde...)."""
        if self.ring is None or self.ring.latestFid() <= newerThan:
            return None
        image = self.ring.newFrameBuffer()
        result = self.ring.read(image)
        return None if result is None else (result.fid, result.frame_ns, image)

    # --- boucle d'événements (appelée régulièrement par la GUI) --------------
    def poll(self) -> None:
        if self.closedLoop is not None and not self.closedLoop.is_alive():
            self.closedLoop = None                       # mort inattendue : sécurité
            self.deviceRequest("stop_all")
            self.bus.publish("closed_loop_died", "The closed-loop process stopped. Stimulations were stopped.")
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                return
            if kind == "ring":
                self._setRing(payload)
                self.recorderCommands.put(("ring", payload))
                self.sendToClosedLoop("ring", payload)
            elif kind == "recording_started":
                self.isRecording = True
            elif kind == "recording_stopped":
                self.isRecording = False
            elif kind == "camera_error":
                self.closeCamera()
            self.bus.publish(kind, payload)

    def _setRing(self, spec) -> None:
        if self.ring is not None:
            self.ring.close()
        self.ring = None
        if spec is not None:
            try:
                self.ring = FrameRing.attach(spec)
            except FileNotFoundError:      # déjà remplacé par un plus récent
                pass

    def shutdown(self) -> None:
        self.stopClosedLoop()
        self.stopDevices()
        self.closeCamera()
        self.recorderStop.set()
        _join(self.recorder, 10)


def _join(process, timeout):
    process.join(timeout=timeout)
    if process.is_alive():
        process.terminate()
