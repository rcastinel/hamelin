"""Liste des caméras disponibles.

Sous Windows, si le paquet optionnel `pygrabber` est installé, on obtient les
noms DirectShow (dans le même ordre que les index OpenCV). Sinon, on essaie
d'ouvrir les premiers index un par un.
"""
import platform

import cv2

from config import CAMERA_SCAN_MAX_INDEX


def listCameras(skipIndices=()) -> list[tuple[int, str]]:
    """Renvoie [(index, nom)]. Les index dans skipIndices (déjà ouverts) ne sont pas testés."""
    names = _directShowNames()
    if names is not None:
        return list(enumerate(names))

    backend = cv2.CAP_DSHOW if platform.system() == "Windows" else cv2.CAP_ANY
    found = []
    for index in range(CAMERA_SCAN_MAX_INDEX):
        if index in skipIndices:
            found.append((index, "camera in use"))
            continue
        cap = cv2.VideoCapture(index, backend)
        if cap.isOpened():
            found.append((index, f"camera {index}"))
        cap.release()
    return found


def _directShowNames() -> list[str] | None:
    if platform.system() != "Windows":
        return None
    try:
        from pygrabber.dshow_graph import FilterGraph
        return FilterGraph().get_input_devices()
    except Exception:
        return None
