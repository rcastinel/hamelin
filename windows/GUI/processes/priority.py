"""Priorité du process courant, appelée au début de chaque process (voir config.PROCESS_PRIORITY).

Windows : HIGH / NORMAL / BELOW_NORMAL_PRIORITY_CLASS. Jamais REALTIME (peut geler la machine).
Linux / macOS : nice -5 / 0 / 5 ; monter en priorité y demande les droits root.
Un échec n'est jamais bloquant : le process continue en priorité normale.
"""
import sys

from config import PROCESS_PRIORITY

_NICE = {"high": -5, "normal": 0, "low": 5}


def setPriority(processName: str) -> None:
    level = PROCESS_PRIORITY.get(processName, "normal")
    try:
        import psutil
        process = psutil.Process()
        if sys.platform == "win32":
            process.nice({"high": psutil.HIGH_PRIORITY_CLASS, "normal": psutil.NORMAL_PRIORITY_CLASS,
                          "low": psutil.BELOW_NORMAL_PRIORITY_CLASS}[level])
        elif process.nice() != _NICE[level]:
            process.nice(_NICE[level])
    except Exception as error:
        print(f"[{processName}] priority '{level}' not applied: {error}", file=sys.stderr)
