"""Driver MCS STG5 (Multi Channel Systems) via McsUsbNet.dll et pythonnet.

Installation : pip install pythonnet ; récupérer McsUsbNet.dll (dossier McsUsbNet/x64 du dépôt
github.com/multichannelsystems/McsUsbNet_Examples). Fermer MC_Stimulus III avant de connecter.

Réglages (JSON choisi dans "Select devices") :
    {"dll_path": "C:/.../McsUsbNet/x64/McsUsbNet.dll", "serial_number": "", "mode": "voltage"}
    serial_number vide = première STG trouvée.
    mode : "voltage" (amplitude en mV, ±8 V) ou "current" (amplitude en µA, défaut).
    Le mode vaut pour tout l'appareil.

Principe (mode "download" de la STG) :
  prepare : le motif (train d'impulsions) est téléchargé dans la mémoire de la STG, sur le canal
            choisi ; le trigger n° (canal - 1) est relié à ce canal et à la sortie sync du même numéro.
  fire    : SendStart(trigger) -> la STG joue le motif (réaction annoncée de 5 µs).
  stop    : SendStop(trigger).
  état    : 1 quand le trigger tourne, 0 sinon, d'après le callback Stg200xPollStatusEvent.

Un canal ne contient qu'un motif : deux actions sur le même canal avec des paramètres différents
lèvent ActionConflict (l'enregistrement ne démarre pas).

À VÉRIFIER dans la doc McsUsbNet (dossier McsUsbNet/docu) ou à l'oscillo : unités (nA pour le
courant, µV pour la tension, µs pour les durées), SetCurrentMode,
STG_DestinationEnumNet.channeldata_current, SendStop, et "repeat = 0 -> répétition infinie".
Tout est regroupé ci-dessous pour être corrigé facilement.
"""
import threading
import time

from devices.driverApi import Action, ActionConflict, DeviceDriver, Param

N_TRIGGERS = 8                     # la STG5 gère jusqu'à 8 canaux (base + 3 satellites)
NANOAMP_PER_UA = 1000              # amplitude envoyée en nA (à vérifier)
REPEAT_FOREVER = 0                 # repeat = 0 : répète jusqu'au stop (à vérifier)
MICROVOLT_PER_MV = 1000            # en mode tension, amplitude envoyée en µV (à vérifier)


def _stimAction(voltage: bool) -> Action:
    amplitude = Param(1000.0, min=-8000.0, max=8000.0, unit="mV") if voltage \
        else Param(50.0, min=-16000.0, max=16000.0, unit="µA")
    return Action(
        f"Stimulation ({'voltage' if voltage else 'current'} pulse train)",
        params={
            "channel": Param(1, min=1, max=N_TRIGGERS),
            "amplitude": amplitude,
            "pulse_width_us": Param(200, min=10, max=1_000_000, unit="µs"),
            "biphasic": Param("yes", choices=["yes", "no"]),
            "frequency_hz": Param(20.0, min=0.1, max=10000.0, unit="Hz"),
            "n_pulses": Param(1, min=0, max=1_000_000, unit="0 = until stop"),
        },
        states={0: "off", 1: "on"}, holdable=True)


class Driver(DeviceDriver):
    name = "MCS STG5"
    actions = {"stim": _stimAction(voltage=False)}

    def __init__(self):
        self.device = None
        self.voltage = False
        self.channelOfKey = {}           # clé -> canal (1..8)
        self.paramsOfChannel = {}        # canal -> paramètres téléchargés
        self.triggerStatus = [0] * N_TRIGGERS
        self.lock = threading.Lock()

    # --- connexion -----------------------------------------------------------------
    def connect(self, settings):
        import clr                                         # pythonnet
        clr.AddReference(settings["dll_path"])
        from Mcs.Usb import CMcsUsbListNet, CStg200xDownloadNet, DeviceEnumNet
        devices = CMcsUsbListNet(DeviceEnumNet.MCS_DEVICE_USB)
        wanted = settings.get("serial_number", "")
        entry = None
        for i in range(devices.Count):
            candidate = devices.GetUsbListEntry(i)
            if not wanted or str(candidate.SerialNumber) == wanted:
                entry = candidate
                break
        if entry is None:
            raise ConnectionError("No STG found (USB plugged in? MC_Stimulus III closed?).")
        self.device = CStg200xDownloadNet()
        self.device.Stg200xPollStatusEvent += self._onStatus
        self.device.Connect(entry)
        self.voltage = settings.get("mode") == "voltage"
        if self.voltage:
            self.device.SetVoltageMode()
        else:
            self.device.SetCurrentMode()
            self.rangeNanoAmp = self.device.GetCurrentRangeInNanoAmp(0)
        self.actions = {"stim": _stimAction(self.voltage)}

    def disconnect(self):
        if self.device is not None:
            self.stopAll()
            self.device.Disconnect()
            self.device = None

    def _onStatus(self, status, stgStatusNet, indexList):
        # Appelé par la DLL dans son propre thread. ("TiggerStatus" : orthographe de l'API)
        with self.lock:
            values = stgStatusNet.TiggerStatus
            for i in range(min(N_TRIGGERS, len(values))):
                self.triggerStatus[i] = 1 if values[i] else 0

    # --- préparation (lent, avant l'enregistrement) ---------------------------------
    def reset(self):
        self.stopAll()
        self.channelOfKey.clear()
        self.paramsOfChannel.clear()

    def prepare(self, key, action, params):
        channel = params["channel"]
        current = self.paramsOfChannel.get(channel)
        if current is not None and current != params:
            users = [k for k, c in self.channelOfKey.items() if c == channel]
            raise ActionConflict(f"STG channel {channel} is already used with other parameters ({', '.join(users)}).")
        if not self.voltage and abs(params["amplitude"]) * NANOAMP_PER_UA > self.rangeNanoAmp:
            raise ValueError(f"Amplitude above the STG range ({self.rangeNanoAmp / 1000:g} µA).")
        self.channelOfKey[key] = channel
        if current is None:
            self.paramsOfChannel[channel] = dict(params)
            self._download(channel, params)
            self._setupTriggers()

    def _download(self, channel, p):
        from Mcs.Usb import STG_DestinationEnumNet
        from System import Array, Int32, UInt64
        amplitude = int(p["amplitude"] * (MICROVOLT_PER_MV if self.voltage else NANOAMP_PER_UA))
        width = int(p["pulse_width_us"])
        period = int(1e6 / p["frequency_hz"])
        if p["biphasic"] == "yes":
            amplitudes, durations = [amplitude, -amplitude, 0], [width, width, max(period - 2 * width, 0)]
        else:
            amplitudes, durations = [amplitude, 0], [width, max(period - width, 0)]
        destination = STG_DestinationEnumNet.channeldata_voltage if self.voltage \
            else STG_DestinationEnumNet.channeldata_current
        self.device.PrepareAndSendData(channel - 1, Array[Int32](amplitudes), Array[UInt64](durations), destination)

    def _setupTriggers(self):
        from System import Array, UInt32
        channelMap, syncMap, repeat = [0] * N_TRIGGERS, [0] * N_TRIGGERS, [0] * N_TRIGGERS
        for channel, p in self.paramsOfChannel.items():
            trigger = channel - 1
            channelMap[trigger] = syncMap[trigger] = 1 << (channel - 1)
            repeat[trigger] = p["n_pulses"] if p["n_pulses"] > 0 else REPEAT_FOREVER
        self.device.SetupTrigger(0, Array[UInt32](channelMap), Array[UInt32](syncMap), Array[UInt32](repeat))

    # --- temps réel -------------------------------------------------------------------
    def fire(self, key):
        self.device.SendStart(1 << (self.channelOfKey[key] - 1))

    def stop(self, key):
        self.device.SendStop(1 << (self.channelOfKey[key] - 1))

    def stopAll(self):
        if self.device is not None:
            self.device.SendStop((1 << N_TRIGGERS) - 1)

    def readState(self, key):
        with self.lock:
            return float(self.triggerStatus[self.channelOfKey[key] - 1])

    # --- tests (boutons dans "Select devices") ---------------------------------------
    def test_ping(self) -> dict:
        """Durée d'un aller-retour USB : SendStop sans aucun trigger (ne stimule pas, n'arrête rien).
        C'est le même chemin que SendStart, donc une bonne estimation du temps d'envoi d'un trigger."""
        times = []
        for _ in range(50):
            t0 = time.perf_counter_ns()
            self.device.SendStop(0)
            times.append((time.perf_counter_ns() - t0) / 1e6)
            time.sleep(0.01)
        ordered = sorted(times)
        return {"calls": len(times), "median_ms": round(ordered[len(times) // 2], 3),
                "mean_ms": round(sum(times) / len(times), 3), "min_ms": round(ordered[0], 3),
                "max_ms": round(ordered[-1], 3), "times_ms": times}       # times_ms : bruts, dans l'ordre
