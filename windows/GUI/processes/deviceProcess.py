"""Process devices : charge les drivers et exécute leurs actions.

Deux entrées, attendues ensemble (le process dort tant que rien n'arrive) :
  fastConn  ordres temps réel du process closed-loop : ("fire"|"stop", clé, t_envoi_ns)
  slowConn  requêtes de l'interface, avec réponse sur le même tuyau :
              ("prepare", [(clé, device, action, params), ...])  -> ("prepared", erreurs)
              ("test", device, nom_du_test)                      -> ("test_result", dict | erreur)
              ("stop_all",) ("start_log", dossier) ("stop_log",)  -> ("ok",)
              ("report_fires", bool)                             -> ("ok",)
Événements (Queue commune) : "device_state" à chaque changement d'état relu ;
  "device_fired" après chaque ordre exécuté, si report_fires (test de latence de bout en bout).
  Il part APRÈS l'appel au driver : il ne retarde pas l'action.

Sécurité : un ordre arrivé plus de STALE_COMMAND_MS après son envoi est ignoré (et noté),
et tout est arrêté à la fermeture.
"""
import csv
import time
import traceback
from multiprocessing.connection import wait
from pathlib import Path

from devices.driverApi import describeDriver, loadDriver
from processes.priority import setPriority

STATE_PERIOD_S = 0.005          # relecture des états (au plus ~1/15 ms sous Windows)
STALE_COMMAND_MS = 100
LOG_NAME = "device_log.csv"


def runDevices(specs, fastConn, slowConn, events, stop):
    setPriority("devices")
    drivers, description = {}, {}
    for spec in specs:                                   # spec : {label, path, settings}
        try:
            driver = loadDriver(spec["path"])
            driver.connect(spec.get("settings") or {})
            drivers[spec["label"]] = driver
            description[spec["label"]] = describeDriver(driver)
        except Exception as error:
            description[spec["label"]] = {"error": f"{type(error).__name__}: {error}"}
    _drain(fastConn)                                     # ordres périmés d'une session précédente
    slowConn.send(("ready", description))

    owner = {}                                           # clé -> label du device
    states = {}
    log = None
    options = {"report_fires": False}
    try:
        while not stop.is_set():
            for conn in wait([fastConn, slowConn], timeout=STATE_PERIOD_S):
                if conn is fastConn:
                    kind, key, sentNs = fastConn.recv()
                    log = _execute(drivers, owner, kind, key, sentNs, log,
                                   events if options["report_fires"] else None)
                else:
                    request = slowConn.recv()
                    reply, log = _handleRequest(request, drivers, owner, states, log, options)
                    slowConn.send(reply)
            for key, label in owner.items():             # états relus
                value = drivers[label].readState(key)
                if states.get(key) != value:
                    states[key] = value
                    t = time.perf_counter_ns()
                    events.put(("device_state", {"key": key, "device": label, "value": value, "t_ns": t}))
                    _write(log, t, "state", key, value, "")
    finally:
        for driver in drivers.values():
            try:
                driver.stopAll()
                driver.disconnect()
            except Exception:
                pass
        if log is not None:
            log[0].close()


def _execute(drivers, owner, kind, key, sentNs, log, report=None):
    receivedNs = time.perf_counter_ns()
    label = owner.get(key)
    if label is None:
        _write(log, receivedNs, "unknown_key", key, "", sentNs)
        return log
    if (receivedNs - sentNs) / 1e6 > STALE_COMMAND_MS:
        _write(log, receivedNs, f"{kind}_dropped_stale", key, "", sentNs)
        return log
    error = None
    try:
        getattr(drivers[label], kind)(key)               # fire ou stop
    except Exception as e:
        error = str(e)
    doneNs = time.perf_counter_ns()
    _write(log, doneNs, f"{kind}_{'error' if error else 'done'}", key, error or "", sentNs, receivedNs)
    if report is not None:
        report.put(("device_fired", {"kind": kind, "key": key, "device": label, "sent_ns": sentNs,
                                     "received_ns": receivedNs, "done_ns": doneNs, "error": error}))
    return log


def _handleRequest(request, drivers, owner, states, log, options):
    name = request[0]
    try:
        if name == "prepare":
            errors = []
            owner.clear()
            states.clear()
            for driver in drivers.values():
                driver.reset()
            for key, label, action, params in request[1]:
                if label not in drivers:
                    errors.append(f"{label}: device not connected.")
                    continue
                try:
                    drivers[label].prepare(key, action, params)
                    owner[key] = label
                except Exception as error:
                    errors.append(f"{label} / {action}: {error}")
            return ("prepared", errors), log
        if name == "test":
            return ("test_result", getattr(drivers[request[1]], request[2])()), log
        if name == "report_fires":
            options["report_fires"] = bool(request[1])
        elif name == "stop_all":
            for driver in drivers.values():
                driver.stopAll()
        elif name == "start_log":
            log = _openLog(Path(request[1]))
        elif name == "stop_log" and log is not None:
            log[0].close()
            log = None
        return ("ok",), log
    except Exception as error:
        return ("error", f"{type(error).__name__}: {error}\n{traceback.format_exc(limit=2)}"), log


def _openLog(folder: Path):
    f = open(folder / LOG_NAME, "w", newline="")
    writer = csv.writer(f)
    writer.writerow(["t_ns", "event", "key", "value", "sent_ns", "received_ns"])
    return f, writer


def _write(log, t, event, key, value, sentNs, receivedNs=""):
    if log is not None:
        log[1].writerow([t, event, key, value, sentNs, receivedNs])


def _drain(conn):
    while conn.poll():
        conn.recv()
