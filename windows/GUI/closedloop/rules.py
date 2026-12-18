"""Rules d'action : quand l'animal est dans une zone, déclencher des actions de devices.

Modes :
  single_shot  une seule fois dans tout l'enregistrement
  auto_rearm   une fois par visite (il faut sortir pour pouvoir redéclencher)
  continuous   tant que l'animal est dedans, avec continuous_cooldown :
     "after_each_action" : redéclenche à chaque fois que le cooldown est écoulé
     "between_entries"   : stimulation MAINTENUE de l'entrée à la sortie (start puis stop),
                           le cooldown sépare deux entrées successives
Options : cooldown_s, exit_resets_cooldown (sortir puis revenir annule le cooldown),
entry_delay_ms (temps dans la zone avant la première action de chaque visite).

Quand la décision est fausse et block_when_unsure : aucune action, une stimulation maintenue
s'arrête et le délai d'entrée repart de zéro.
Cette classe est pure (aucun accès matériel) : elle renvoie des commandes ("fire"|"stop", clé).
"""
from dataclasses import dataclass

MODES = ("single_shot", "auto_rearm", "continuous")
CONTINUOUS_COOLDOWNS = ("after_each_action", "between_entries")

DEFAULT_RULE = {
    "id": "", "name": "", "enabled": True, "zone": "", "mode": "auto_rearm",
    "continuous_cooldown": "after_each_action", "cooldown_s": 0.0,
    "exit_resets_cooldown": True, "entry_delay_ms": 0, "actions": [],
}


def actionKey(rule: dict, index: int) -> str:
    """Identifiant unique d'une action de rule, partagé avec le process devices."""
    return f"{rule['id']}#{index}"


@dataclass
class _RuleState:
    inside: bool = False
    readySince: float | None = None     # depuis quand l'animal est dedans ET autorisé
    lastFire: float | None = None
    lastStop: float | None = None
    exitedSinceFire: bool = False
    firedThisVisit: bool = False
    firedEver: bool = False
    holding: bool = False


class RuleEngine:
    def __init__(self, rules: list[dict], blockWhenUnsure: bool):
        self.rules = [{**DEFAULT_RULE, **r} for r in rules]
        self.blockWhenUnsure = blockWhenUnsure
        self.states = {r["id"]: _RuleState() for r in self.rules}

    def keys(self, rule) -> list[str]:
        return [actionKey(rule, i) for i in range(len(rule["actions"]))]

    def update(self, tS: float, zones: dict, sure: bool, playing: bool):
        """Renvoie (commandes [(type, clé)], sortie de chaque rule {id: 0/1})."""
        commands, outputs = [], {}
        for rule in self.rules:
            s = self.states[rule["id"]]
            fired = self._updateRule(rule, s, tS, zones.get(rule["zone"], False), sure, playing, commands)
            outputs[rule["id"]] = 1 if (fired or s.holding) else 0
        return commands, outputs

    def stopAll(self) -> list:
        """Arrête les stimulations maintenues (pause, fin d'enregistrement)."""
        commands = []
        for rule in self.rules:
            s = self.states[rule["id"]]
            if s.holding:
                commands += [("stop", k) for k in self.keys(rule)]
                s.holding = False
        return commands

    def _updateRule(self, rule, s: _RuleState, t, inside, sure, playing, commands) -> bool:
        allowed = playing and rule["enabled"] and (sure or not self.blockWhenUnsure)
        # Entrée / sortie de zone
        if inside and not s.inside:
            s.firedThisVisit = False
        if s.inside and not inside:
            s.exitedSinceFire = True
        s.inside = inside
        # Délai d'entrée : repart de zéro dès que l'animal sort ou que c'est bloqué
        if inside and allowed:
            if s.readySince is None:
                s.readySince = t
        else:
            s.readySince = None
        ready = s.readySince is not None and t - s.readySince >= rule["entry_delay_ms"] / 1000

        mode, held = rule["mode"], rule["mode"] == "continuous" and rule["continuous_cooldown"] == "between_entries"
        if held:
            if s.holding and not (inside and allowed):
                commands += [("stop", k) for k in self.keys(rule)]
                s.holding, s.lastStop = False, t
                return False
            cooled = s.lastStop is None or t - s.lastStop >= rule["cooldown_s"]
            if ready and not s.holding and cooled:
                self._fire(rule, s, t, commands)
                s.holding = True
                return True
            return False

        cooled = s.lastFire is None or t - s.lastFire >= rule["cooldown_s"] \
            or (rule["exit_resets_cooldown"] and s.exitedSinceFire)
        if not ready or not cooled:
            return False
        if mode == "single_shot" and s.firedEver:
            return False
        if mode == "auto_rearm" and s.firedThisVisit:
            return False
        self._fire(rule, s, t, commands)
        return True

    def _fire(self, rule, s: _RuleState, t, commands):
        commands += [("fire", k) for k in self.keys(rule)]
        s.lastFire, s.exitedSinceFire = t, False
        s.firedThisVisit = s.firedEver = True
