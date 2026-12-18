"""Analyse du test de latence de bout en bout : un essai + les événements de la chaîne -> délais.

Entrées (toutes en perf_counter_ns, horloge commune aux process) :
  trial   résultat de l'essai (processes/endToEndTestProcess.py) : t_led_ns, first_frame, hardware...
  frames  événements "e2e_frame" du process closed-loop (une image traitée chacun)
  fires   événements "device_fired" du process devices (un ordre exécuté chacun)

Tous les délais sont en ms depuis l'allumage de la LED :
  - côté PC, l'allumage est daté par l'arrivée du "!" de l'Arduino moins le demi aller-retour série
    (incertitude ~1 ms) ;
  - le front matériel (hw_edge_ms) est mesuré par l'Arduino lui-même, à ~30 µs près.
"""
import statistics

# Étapes, dans l'ordre de la chaîne : (colonne, libellé)
STAGES = [
    ("first_frame_ms", "LED -> first frame showing it"),
    ("first_processed_ms", "LED -> first processed frame"),
    ("action_frame_ms", "LED -> frame that triggered"),
    ("action_pose_ms", "LED -> its pose"),
    ("action_decision_ms", "LED -> its decision"),
    ("sent_ms", "LED -> order sent"),
    ("received_ms", "LED -> order received"),
    ("done_ms", "LED -> driver call returned"),
    ("hw_edge_ms", "LED -> first A0 edge (hardware)"),
]
COLUMNS = ["trial", "key", "status", "action_frame_id", *[c for c, _ in STAGES], "device_error"]
WINDOW_MARGIN_MS = 1000          # après la durée d'allumage


def analyzeTrial(trial: dict, frames: list[dict], fires: list[dict], keys: list[str], ledMs: float) -> list[dict]:
    """Une ligne par action testée."""
    if not trial.get("ok"):
        return [{"trial": trial["trial"], "key": k, "status": trial.get("reason") or "failed"} for k in keys]
    tLed = trial["t_led_ns"]
    end = tLed + (ledMs + WINDOW_MARGIN_MS) * 1e6
    ms = lambda t: None if t is None else round((t - tLed) / 1e6, 3)
    inWindow = sorted((f for f in frames if tLed < f["frame_ns"] <= end), key=lambda f: f["frame_ns"])
    firstOn = next((f for f in inWindow if f["led_on"]), None)
    hardware = trial.get("hardware") or {}
    rows = []
    for key in keys:
        row = {"trial": trial["trial"], "key": key,
               "first_frame_ms": ms((trial.get("first_frame") or {}).get("frame_ns")),
               "first_processed_ms": ms(firstOn["frame_ns"]) if firstOn else None,
               "hw_edge_ms": hardware.get("edge_ms")}
        # première commande "fire" de cette action après l'allumage
        sent = next(((f, s) for f in inWindow for s in f["sent"]
                     if s[0] == "fire" and s[1] == key and tLed < s[2] <= end), None)
        if sent is None:
            row["status"] = "LED not seen" if firstOn is None else "no order sent"
            rows.append(row)
            continue
        frame, (_, _, sentNs) = sent
        fire = next((x for x in fires if x["key"] == key and x["sent_ns"] == sentNs), None)
        row.update(status="ok" if fire and not fire["error"] else ("device error" if fire else "order not executed"),
                   action_frame_id=frame["fid"], action_frame_ms=ms(frame["frame_ns"]),
                   action_pose_ms=ms(frame["pose_ns"]), action_decision_ms=ms(frame["decision_ns"]),
                   sent_ms=ms(sentNs), received_ms=ms(fire["received_ns"]) if fire else None,
                   done_ms=ms(fire["done_ns"]) if fire else None, device_error=(fire or {}).get("error"))
        rows.append(row)
    return rows


def summarize(rows: list[dict], keys: list[str]) -> dict:
    """{clé: {"n_trials", "n_ok", étape: stats}} ; stats = n, médiane, moyenne, min, max."""
    summary = {}
    for key in keys:
        mine = [r for r in rows if r["key"] == key]
        entry = {"n_trials": len(mine), "n_ok": sum(r.get("status") == "ok" for r in mine)}
        for column, _ in STAGES:
            values = [r[column] for r in mine if r.get(column) is not None]
            entry[column] = None if not values else {
                "n": len(values), "median": statistics.median(values), "mean": statistics.fmean(values),
                "min": min(values), "max": max(values)}
        summary[key] = entry
    return summary
