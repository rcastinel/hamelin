"""Point d'entrée.

    python main.py          caméras réelles
    python main.py --fake   ajoute une caméra simulée (tester sans matériel)
"""
import argparse
import multiprocessing as mp

from gui.mainWindow import MainWindow
from gui.tclSetup import pointTkinterToTclFiles
from processes.priority import setPriority


def main():
    pointTkinterToTclFiles()
    parser = argparse.ArgumentParser(description="Closed-loop experiment GUI")
    parser.add_argument("--fake", action="store_true", help="offer a simulated camera")
    args = parser.parse_args()
    setPriority("gui")                  # avant de lancer les autres process
    MainWindow(allowFakeCamera=args.fake).run()


if __name__ == "__main__":
    mp.freeze_support()                 # nécessaire si l'app est un jour packagée en .exe
    mp.set_start_method("spawn", force=True)   # comme Windows, sur toutes les plateformes
    main()
