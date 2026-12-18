"""Filtre One-Euro : lissage qui s'adapte à la vitesse.

À l'arrêt il lisse fort (le tremblement des keypoints disparaît), en mouvement
rapide il ne lisse presque plus (pas de retard). Deux réglages :
    min_cutoff (Hz) : force du lissage à l'arrêt (plus bas = plus lisse, plus de retard lent)
    beta            : vitesse à laquelle le lissage s'efface quand ça accélère
Réglage : beta = 0, baisser min_cutoff jusqu'à ce que les points ne tremblent plus
à l'arrêt ; puis monter beta jusqu'à ce qu'ils ne traînent plus en mouvement.
"""
import math

D_CUTOFF_HZ = 1.0          # lissage de la vitesse elle-même (valeur standard)
RESET_AFTER_S = 1.0        # un marqueur absent plus longtemps repart de zéro


class OneEuroFilter:
    def __init__(self, minCutoff: float, beta: float):
        self.minCutoff, self.beta = minCutoff, beta
        self.t = self.x = self.dx = None

    def __call__(self, t: float, x: float) -> float:
        if self.t is None or t - self.t > RESET_AFTER_S:
            self.t, self.x, self.dx = t, x, 0.0
            return x
        dt = t - self.t
        if dt <= 0:
            return self.x
        aD = _alpha(dt, D_CUTOFF_HZ)
        self.dx = aD * (x - self.x) / dt + (1 - aD) * self.dx
        a = _alpha(dt, self.minCutoff + self.beta * abs(self.dx))
        self.x = a * x + (1 - a) * self.x
        self.t = t
        return self.x


class PoseFilter:
    """Un filtre par coordonnée de chaque marqueur. Les marqueurs peu sûrs ne sont pas filtrés
    (ils ne nourrissent pas le filtre et restent tels quels)."""

    def __init__(self, minCutoff: float, beta: float, minConfidence: float):
        self.minCutoff, self.beta, self.minConfidence = minCutoff, beta, minConfidence
        self.filters = {}

    def __call__(self, t: float, pose: dict) -> dict:
        out = {}
        for name, (x, y, p) in pose.items():
            if p < self.minConfidence:
                out[name] = (x, y, p)
                continue
            fx, fy = self.filters.setdefault(name, (OneEuroFilter(self.minCutoff, self.beta),
                                                    OneEuroFilter(self.minCutoff, self.beta)))
            out[name] = (fx(t, x), fy(t, y), p)
        return out


def _alpha(dt: float, cutoff: float) -> float:
    tau = 1.0 / (2 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)
