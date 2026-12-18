"""Aide tkinter à trouver Tcl/Tk sous Windows.

Avec un Python "extrait" (pas installé) utilisé via un venv, tkinter ne cherche
pas toujours les fichiers Tcl/Tk au bon endroit ("Can't find a usable init.tcl").
On lui indique alors les dossiers du Python de base : <base_prefix>\\tcl\\tcl8.x et tk8.x.
À appeler avant de créer la fenêtre tkinter. Ne fait rien si c'est déjà réglé.
"""
import os
import sys
from pathlib import Path


def pointTkinterToTclFiles() -> None:
    if sys.platform != "win32":
        return
    tclRoot = Path(sys.base_prefix) / "tcl"
    for variable, pattern, markerFile in (("TCL_LIBRARY", "tcl[89].*", "init.tcl"),
                                          ("TK_LIBRARY", "tk[89].*", "tk.tcl")):
        if variable in os.environ:
            continue
        candidates = sorted(p for p in tclRoot.glob(pattern) if (p / markerFile).exists())
        if candidates:
            os.environ[variable] = str(candidates[-1])
