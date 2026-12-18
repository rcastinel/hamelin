"""Toute la chaîne de décision pour une image : pose -> décision -> zones -> rules -> commandes.

Pur et sans matériel : on peut le tester, ou le rejouer sur des poses enregistrées.
"""
from closedloop.decision import DEFAULT_DECISION, Decision, ZoneTracker
from closedloop.rules import RuleEngine


class ClosedLoopEngine:
    def __init__(self, markers: list[str]):
        self.markers = markers
        self.playing = False
        self.configure(DEFAULT_DECISION, [], [])

    def configure(self, decision: dict, rules: list[dict], areas: list[dict]) -> None:
        """Nouvelle configuration (lève ExpressionError si une expression est invalide)."""
        self.decisionConfig = {**DEFAULT_DECISION, **decision}
        self.decision = Decision(self.decisionConfig, self.markers)
        self.zones = ZoneTracker(areas, self.decisionConfig)
        self.rules = RuleEngine([r for r in rules], self.decisionConfig["block_when_unsure"])

    def setPlaying(self, playing: bool) -> list:
        """Play / pause des stimulations ; la pause arrête les stimulations maintenues."""
        self.playing = playing
        return [] if playing else self.rules.stopAll()

    def update(self, tS: float, poseArray, zoneOverride: dict | None = None) -> dict:
        """zoneOverride (test de bout en bout) : {zone: dedans ?} remplace le résultat réel. Tout
        est calculé comme d'habitude (filtre, expression, point, zones), puis la décision est
        forcée à "sûr" et l'appartenance brute aux zones remplacée ; hystérésis, délai d'entrée,
        modes et cooldowns s'appliquent ensuite normalement."""
        sure, point, pose = self.decision.update(tS, poseArray)
        if zoneOverride is not None:
            sure = True
        zones = self.zones.update(tS, sure, point, zoneOverride)
        commands, outputs = self.rules.update(tS, zones, sure, self.playing)
        return {"sure": sure, "point": point, "pose": pose, "zones": zones,
                "commands": commands, "outputs": outputs}
