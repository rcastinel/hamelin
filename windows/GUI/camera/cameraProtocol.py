"""Interface commune à toutes les caméras.

Pour ajouter une caméra (Optitrack, Basler...), il suffit d'écrire une classe qui
respecte ce protocole : le reste de l'application ne connaît que ces méthodes.
"""
from typing import Protocol

import numpy as np

# (instant de l'image : time.perf_counter_ns() pris dès que l'image est disponible, image BGR)
type FrameAndTimestamp = tuple[int, np.ndarray]


class Camera(Protocol):
    def open(self) -> None:
        """Ouvre la caméra. Lève OSError si elle ne répond pas."""
        ...

    def getFrame(self) -> FrameAndTimestamp | None:
        """Attend la prochaine image. None si la lecture a échoué."""
        ...

    def listProperties(self) -> list[str]:
        """Noms des réglages image que l'on peut essayer (EXPOSURE, GAIN...)."""
        ...

    def getProperty(self, name: str) -> float | str | None:
        """Valeur relue (.get()). None si la caméra ne sait pas la relire."""
        ...

    def setProperty(self, name: str, value: float) -> None:
        ...

    def setFormat(self, width: int, height: int, fps: float, fourcc: str) -> None:
        """Demande une résolution, un fps et un format de flux."""
        ...

    def showDriverDialog(self) -> bool:
        """Ouvre le panneau de réglages du driver, s'il existe."""
        ...

    def describe(self) -> dict:
        """Infos à afficher et à sauvegarder (index, backend...)."""
        ...

    def close(self) -> None:
        ...
