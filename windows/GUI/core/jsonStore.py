"""Lecture / écriture JSON (gère les tableaux numpy et les chemins)."""
import json
from pathlib import Path

import numpy as np


def saveJson(path, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=_toJsonable)


def loadJson(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _toJsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Not JSON serializable: {type(value)}")
