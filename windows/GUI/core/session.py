"""Dossier de session : un dossier unique par enregistrement, avec tous les réglages.

    <nom>_session_DD-MM-YYYY_hh-mm-ss/
        video.avi, timestamps.csv, recording_summary.json   (écrits par le recorder)
        session.json            date/heure, paramètres, résumé final
        metadata.json, animal.json, areas.json, camera_settings.json, calibration.json
    + avec un modèle chargé (closed-loop, ou baseline) : model.json, rules.json,
      closed_loop.csv, cl_events.csv (process closed-loop)
    + en closed-loop : devices.json, device_log.csv (process devices)
"""
import platform
import sys
from datetime import datetime
from pathlib import Path

import cv2

from core.jsonStore import loadJson, saveJson

SESSION_FILE = "session.json"
DATE_FORMAT = "%d-%m-%Y_%H-%M-%S"


def createSessionFolder(root, name: str) -> tuple[Path, datetime]:
    """Crée root/<name>_session_<date> sans jamais écraser un dossier existant."""
    return createDatedFolder(root, f"{_safe(name) or 'rec'}_session")


def createDatedFolder(root, prefix: str) -> tuple[Path, datetime]:
    """Crée root/<prefix>_<DD-MM-YYYY_hh-mm-ss> (suffixe _2, _3... si le nom existe déjà)."""
    start = datetime.now()
    base = Path(root) / f"{prefix}_{start.strftime(DATE_FORMAT)}"
    folder, n = base, 2
    while folder.exists():
        folder = base.with_name(f"{base.name}_{n}")
        n += 1
    folder.mkdir(parents=True)
    return folder, start


def datedFile(root, prefix: str, extension: str) -> Path:
    """Chemin libre root/<prefix>_<DD-MM-YYYY_hh-mm-ss><extension> (le fichier n'est pas créé)."""
    base = Path(root) / f"{_safe(prefix)}_{datetime.now().strftime(DATE_FORMAT)}"
    path, n = base.with_name(base.name + extension), 2
    while path.exists():
        path = base.with_name(f"{base.name}_{n}{extension}")
        n += 1
    return path


def writeSessionSnapshot(folder: Path, state, start: datetime, recordingParams: dict,
                         closedLoop: bool = False, withModel: bool = False) -> None:
    """Enregistre tous les réglages au début de l'enregistrement."""
    if closedLoop or withModel:
        saveJson(folder / "model.json", state.modelDict())
        saveJson(folder / "rules.json", state.rulesDict())
    if closedLoop:
        saveJson(folder / "devices.json", state.devicesDict())
    saveJson(folder / "metadata.json", state.metadataDict())
    saveJson(folder / "animal.json", state.animalsDict())
    saveJson(folder / "areas.json", state.areasDict())
    saveJson(folder / "camera_settings.json", state.cameraSettingsDict())
    saveJson(folder / "calibration.json", state.calibration or {})
    animal = state.currentAnimal()
    saveJson(folder / SESSION_FILE, {
        "session_start": start.strftime("%d-%m-%Y %H:%M:%S"),
        "session_start_iso": start.isoformat(),
        "animal_id": animal.id if animal else None,
        "type": "closed-loop" if closedLoop else "baseline",
        "pose_logged": closedLoop or withModel,
        "recording": recordingParams,
        "software": {"python": sys.version, "opencv": cv2.__version__,
                     "platform": platform.platform()},
    })


def finalizeSession(folder: Path, state, summary: dict) -> None:
    """Ajoute l'heure de fin et le résumé, et met à jour les réglages (état final)."""
    path = Path(folder) / SESSION_FILE
    session = loadJson(path)
    end = datetime.now()
    session["session_end"] = end.strftime("%d-%m-%Y %H:%M:%S")
    session["session_end_iso"] = end.isoformat()
    session["recording_summary"] = summary
    saveJson(path, session)
    saveJson(Path(folder) / "areas.json", state.areasDict())
    saveJson(Path(folder) / "camera_settings.json", state.cameraSettingsDict())


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip())
