"""Process closed-loop : dernière image -> DLC-Live -> décision -> rules -> ordres aux devices.

Il prend toujours l'image la plus récente (comme l'affichage) : réveillé par frameEvent, que le
process caméra lève à chaque image, il ne perd pas de temps à attendre par petits sommeils.
Les ordres partent par fireConn vers le process devices, avec leur instant d'envoi.

Commandes reçues : ("ring", spec) ("configure", decision, rules, areas) ("stims", bool)
                   ("start_log", dossier) ("stop_log",)
                   test de bout en bout : ("e2e_start", test) ("e2e_rearm",) ("e2e_threshold", seuil)
                                          ("e2e_stop",)
Événements : "model_status", "model_ready", "model_error", "cl_frame" (chaque image), "cl_error",
             "e2e_frame" (chaque image, pendant le test de bout en bout)

Test de latence de bout en bout (pop-up ouverte depuis Calibration) : chaque image suit le
chemin habituel (modèle, filtre, expression, zones, rules), puis la LED remplace la décision :
niveau moyen de la zone LED > seuil = "dans la zone" pour les zones des actions testées, "hors
zone" pour les autres, décision forcée à "sûr". Hystérésis, délais et cooldowns s'appliquent
normalement ; seules les actions testées partent, et les stimulations sont en "play".
Les rules sont réarmées avant chaque essai (e2e_rearm) : chaque essai est une première entrée.

Journal pendant un enregistrement (closed-loop, ou baseline avec un modèle chargé) :
  closed_loop.csv  une ligne par image traitée : instants, marqueurs, décision, zones, rules
  cl_events.csv    ordres envoyés (avec le numéro de l'image qui les a déclenchés),
                   play / pause des stimulations, changements de configuration

Instants de chaque ligne de closed_loop.csv (perf_counter_ns, même horloge pour tous les process) :
  request_ns          le process caméra commence à attendre l'image    (process caméra)
  frame_ns            l'image est disponible (après retrieve) : instant de référence de l'image
  published_ns        image copiée dans le ring et rendue visible      (process caméra)
  wake_ns             ce process prend la main pour cette image (fin de l'attente de frameEvent)
  inference_start_ns  image copiée depuis le ring, juste avant getPose
  pose_ns             getPose terminé (pré-traitement + modèle + post-traitement DLC-Live)
  decision_ns         décision, zones et rules calculées
  commands_sent_ns    ordres écrits dans le pipe vers le process devices (vide si aucun ordre)
  loop_end_ns         fin du travail pour cette image (envoi de la pose à l'interface compris)
"""
import csv
import queue
import time
from pathlib import Path

from closedloop.engine import ClosedLoopEngine
from closedloop.expressions import ExpressionError
from inference.poseEstimators import makeEstimator
from ipc.sharedRing import FrameRing
from processes.priority import setPriority

TIME_COLUMNS = ["request_ns", "frame_ns", "published_ns", "wake_ns", "inference_start_ns", "pose_ns",
                "decision_ns", "commands_sent_ns", "loop_end_ns"]


def runClosedLoop(spec, ringSpec, frameEvent, commands, events, fireConn, stop):
    setPriority("closed_loop")
    try:
        events.put(("model_status", "Loading the model…"))
        estimator = makeEstimator(spec)
    except Exception as error:
        events.put(("model_error", f"{type(error).__name__}: {error}"))
        return
    loop = _Loop(estimator, events, fireConn)
    loop.attach(ringSpec)
    events.put(("model_status", "Waiting for an image to initialize the model…"))
    try:
        while not stop.is_set():
            _handleCommands(loop, commands)
            if loop.ring is None or not frameEvent.wait(0.2):
                continue
            wakeNs = time.perf_counter_ns()
            frameEvent.clear()
            loop.processLatestFrame(wakeNs)
    except Exception as error:
        events.put(("model_error", f"{type(error).__name__}: {error}"))
    finally:
        loop.closeLog()


def _handleCommands(loop, commands):
    while True:
        try:
            command = commands.get_nowait()
        except queue.Empty:
            return
        name = command[0]
        if name == "ring":
            loop.attach(command[1])
        elif name == "configure":
            loop.configure(*command[1:])
        elif name == "stims":
            loop.setPlaying(command[1])
        elif name == "start_log":
            loop.openLog(Path(command[1]))
        elif name == "stop_log":
            loop.setPlaying(False)
            loop.closeLog()
        elif name == "e2e_start":
            loop.startEndToEnd(command[1])
        elif name == "e2e_rearm":
            loop.rearmEndToEnd()
        elif name == "e2e_threshold":
            if loop.e2e is not None:
                loop.e2e["threshold"] = command[1]
        elif name == "e2e_stop":
            loop.stopEndToEnd()


class _Loop:
    def __init__(self, estimator, events, fireConn):
        self.estimator, self.events, self.fireConn = estimator, events, fireConn
        self.ring = self.buffer = None
        self.lastFid = -1
        self.engine = None
        self.config = ({}, [], [])
        self.log = None
        self.e2e = None                                     # test de bout en bout en cours

    def attach(self, ringSpec):
        if self.ring is not None:
            self.ring.close()
        self.ring = self.buffer = None
        if ringSpec is not None:
            try:
                self.ring = FrameRing.attach(ringSpec)
                self.buffer = self.ring.newFrameBuffer()
            except FileNotFoundError:
                pass

    def configure(self, decision, rules, areas):
        self.config = (decision, rules, areas)
        if self.engine is None:
            return
        try:
            playing = self.engine.playing
            self.send(self.engine.setPlaying(False))        # arrête une stimulation maintenue
            self.engine.configure(decision, rules, areas)
            self.engine.playing = playing
            self.logEvent("configure", "", "")
        except ExpressionError as error:
            self.events.put(("cl_error", str(error)))

    def setPlaying(self, playing):
        if self.engine is not None:
            self.send(self.engine.setPlaying(playing))
            self.logEvent("stims_play" if playing else "stims_pause", "", "")

    def startEndToEnd(self, test):
        """test : {"keys": clés des actions testées, "zones": leurs zones, "led_zone": (x0, y0, x1, y1)}."""
        x0, y0, x1, y1 = test["led_zone"]
        self.e2e = {"keys": set(test["keys"]), "zones": set(test["zones"]), "threshold": None,
                    "slice": (slice(y0, y1 + 1), slice(x0, x1 + 1))}
        if self.engine is not None:
            self.engine.configure(*self.config)                # rules réarmées
            self.engine.playing = True
        self.logEvent("e2e_start", "", "")

    def rearmEndToEnd(self):
        """Rules remises à zéro (stimulation maintenue arrêtée) : l'essai suivant est une première entrée."""
        if self.e2e is not None and self.engine is not None:
            self.send([c for c in self.engine.setPlaying(False) if c[1] in self.e2e["keys"]])
            self.engine.configure(*self.config)
            self.engine.playing = True

    def stopEndToEnd(self):
        if self.e2e is None:
            return
        keys, self.e2e = self.e2e["keys"], None
        if self.engine is not None:
            self.send([c for c in self.engine.setPlaying(False) if c[1] in keys])
            self.engine.configure(*self.config)
            self.engine.playing = False
        self.logEvent("e2e_stop", "", "")

    def processLatestFrame(self, wakeNs):
        fid = self.ring.latestFid()
        if fid <= self.lastFid:
            return
        info = self.ring.read(self.buffer, fid)
        if info is None:
            return
        self.lastFid = fid
        if self.engine is None:                              # première image : initialisation
            t0 = time.perf_counter()
            markers = self.estimator.init(self.buffer)
            self.engine = ClosedLoopEngine(markers)
            self.configure(*self.config)
            self.events.put(("model_ready", {"markers": markers, "init_s": time.perf_counter() - t0}))
            return
        startNs = time.perf_counter_ns()
        pose = self.estimator.getPose(self.buffer)
        poseNs = time.perf_counter_ns()
        override = level = ledOn = None
        if self.e2e is not None:                             # la LED remplace la décision
            level = float(self.buffer[self.e2e["slice"]].mean())
            ledOn = self.e2e["threshold"] is not None and level > self.e2e["threshold"]
            override = {name: ledOn and name in self.e2e["zones"] for name in self.engine.zones.areas}
        out = self.engine.update(poseNs / 1e9, pose, override)
        decisionNs = time.perf_counter_ns()
        commands = out["commands"] if self.e2e is None else [c for c in out["commands"] if c[1] in self.e2e["keys"]]
        sent = self.send(commands, fid)
        sentNs = time.perf_counter_ns() if sent else None
        if self.e2e is not None:
            self.events.put(("e2e_frame", {
                "fid": fid, "frame_ns": info.frame_ns, "wake_ns": wakeNs, "inference_start_ns": startNs,
                "pose_ns": poseNs, "decision_ns": decisionNs, "level": level, "led_on": ledOn, "sent": sent}))
        self.events.put(("cl_frame", {
            "fid": fid, "frame_ns": info.frame_ns, "done_ns": poseNs, "inference_ms": (poseNs - startNs) / 1e6,
            "pose": [list(out["pose"][m]) for m in self.engine.markers], "sure": out["sure"],
            "point": out["point"], "zones": out["zones"], "outputs": out["outputs"],
            "playing": self.engine.playing}))
        times = (info.request_ns, info.frame_ns, info.published_ns, wakeNs, startNs, poseNs, decisionNs,
                 sentNs or "", time.perf_counter_ns())
        self.logFrame(fid, times, out)

    def send(self, commands, fid=""):
        """Envoie les ordres au process devices ; renvoie [(type, clé, instant d'envoi)]."""
        sent = []
        for kind, key in commands:
            sentNs = time.perf_counter_ns()
            self.fireConn.send((kind, key, sentNs))
            sent.append((kind, key, sentNs))
            self.logEvent(kind, key, sentNs, fid)
        return sent

    # --- journal ------------------------------------------------------------------
    def openLog(self, folder: Path):
        self.closeLog()
        if self.engine is not None:                         # nouvel enregistrement : rules réarmées
            self.engine.configure(*self.config)
            self.engine.playing = False
        markers = self.engine.markers if self.engine else []
        zones = [a["name"] for a in self.config[2]]
        rules = [r["id"] for r in self.config[1]]
        frames = open(folder / "closed_loop.csv", "w", newline="")
        eventsFile = open(folder / "cl_events.csv", "w", newline="")
        frameWriter, eventWriter = csv.writer(frames), csv.writer(eventsFile)
        frameWriter.writerow(["frame_id", *TIME_COLUMNS, "sure", "ref_x", "ref_y",
                              *[f"{m}_{c}" for m in markers for c in ("x", "y", "p")],
                              *[f"in_{z}" for z in zones], *[f"rule_{r}" for r in rules], "stims_playing"])
        eventWriter.writerow(["t_ns", "event", "key", "frame_id"])
        self.log = (frames, frameWriter, eventsFile, eventWriter, markers, zones, rules)
        self.logEvent("recording_start", "", "")

    def logFrame(self, fid, times, out):
        if self.log is None:
            return
        _, writer, _, _, markers, zones, rules = self.log
        point = out["point"] or ("", "")
        writer.writerow([fid, *times, int(out["sure"]), *point,
                         *[f"{v:.3f}" for m in markers for v in out["pose"].get(m, ("", "", ""))],
                         *[int(out["zones"].get(z, False)) for z in zones],
                         *[out["outputs"].get(r, 0) for r in rules], int(self.engine.playing)])

    def logEvent(self, event, key, sentNs, fid=""):
        if self.log is not None:
            self.log[3].writerow([sentNs or time.perf_counter_ns(), event, key, fid])

    def closeLog(self):
        if self.log is not None:
            self.logEvent("recording_stop", "", "")
            self.log[0].close()
            self.log[2].close()
            self.log = None
