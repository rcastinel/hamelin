"""Rule de décision : la pose est-elle fiable, et où est l'animal ?

    pose brute -> (filtre One-Euro) -> expression de décision -> point de référence
                                   -> appartenance aux zones (hystérésis, incertitude)

Configuration (dict, sauvegardée en JSON) : voir DEFAULT_DECISION.
"""
import cv2
import numpy as np

from closedloop.expressions import compileDecision, compileReference
from closedloop.oneEuro import PoseFilter

DEFAULT_DECISION = {
    "expression": "",               # vide = toujours vrai
    "reference": "",                # vide = moyenne pondérée de tous les marqueurs présents
    "min_confidence": 0.5,          # un marqueur est "présent" au-dessus de cette confiance
    "block_when_unsure": True,      # pas de stimulation quand la décision est fausse
    "unsure_exit_ms": 500,          # incertitude plus longue -> compte comme une sortie de zone
    "hysteresis_in_ms": 0,          # temps dedans avant de compter comme entré (0 = off)
    "hysteresis_out_ms": 0,         # temps dehors avant de compter comme sorti (0 = off)
    "one_euro": {"enabled": False, "min_cutoff": 1.0, "beta": 0.0},
}


class Decision:
    def __init__(self, config: dict, markers: list[str]):
        self.config = {**DEFAULT_DECISION, **config}
        c = self.config
        self.markers = markers
        self.isTrue = compileDecision(c["expression"], markers, c["min_confidence"])
        self.reference = compileReference(c["reference"], markers, c["min_confidence"])
        oneEuro = c["one_euro"]
        self.filter = PoseFilter(oneEuro["min_cutoff"], oneEuro["beta"], c["min_confidence"]) \
            if oneEuro.get("enabled") else None

    def update(self, tS: float, poseArray) -> tuple[bool, tuple | None, dict]:
        """Renvoie (sûr ?, point de référence ou None, pose filtrée)."""
        pose = {name: tuple(float(v) for v in poseArray[i]) for i, name in enumerate(self.markers)}
        if self.filter is not None:
            pose = self.filter(tS, pose)
        point = self.reference(pose)
        sure = point is not None and self.isTrue(pose)
        return sure, point, pose


class ZoneTracker:
    """Appartenance du point de référence à chaque zone, avec hystérésis et gestion de l'incertitude.

    Pendant l'incertitude, l'état des zones est gelé ; au-delà de unsure_exit_ms,
    l'animal est considéré comme sorti de toutes les zones.
    """

    def __init__(self, areas: list[dict], config: dict):
        self.areas = {a["name"]: np.asarray(a["points"], np.float32).reshape(-1, 1, 2)
                      for a in areas if len(a.get("points", [])) >= 3}
        c = {**DEFAULT_DECISION, **config}
        self.inS, self.outS = c["hysteresis_in_ms"] / 1000, c["hysteresis_out_ms"] / 1000
        self.unsureExitS = c["unsure_exit_ms"] / 1000
        self.inside = {name: False for name in self.areas}
        self.changingSince = {name: None for name in self.areas}
        self.unsureSince = None

    def update(self, tS: float, sure: bool, point, rawOverride: dict | None = None) -> dict:
        """rawOverride {zone: dedans ?} remplace l'appartenance brute calculée (test de latence de
        bout en bout) ; l'hystérésis s'applique ensuite normalement. Le calcul réel est quand
        même fait, pour que le test coûte le même temps que l'usage normal."""
        if not sure:
            if self.unsureSince is None:
                self.unsureSince = tS
            if tS - self.unsureSince >= self.unsureExitS:
                for name in self.inside:
                    self.inside[name] = False
                    self.changingSince[name] = None
            return dict(self.inside)
        self.unsureSince = None
        for name, contour in self.areas.items():
            raw = point is not None and cv2.pointPolygonTest(contour, (float(point[0]), float(point[1])), False) >= 0
            if rawOverride is not None:
                raw = rawOverride.get(name, False)
            if raw == self.inside[name]:
                self.changingSince[name] = None
                continue
            if self.changingSince[name] is None:
                self.changingSince[name] = tS
            delay = self.inS if raw else self.outS
            if tS - self.changingSince[name] >= delay:
                self.inside[name] = raw
                self.changingSince[name] = None
        return dict(self.inside)
