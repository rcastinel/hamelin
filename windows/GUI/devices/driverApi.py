"""Ce qu'un driver de device doit fournir. Un driver = UN fichier Python avec une classe `Driver`.

    from devices.driverApi import Action, DeviceDriver, Param

    class Driver(DeviceDriver):
        name = "Mon appareil"
        actions = {
            "pulse": Action("Pulse", params={"duration_ms": Param(10, min=1, max=1000, unit="ms")},
                            states={0: "off", 1: "on"}, holdable=False),
        }
        def connect(self, settings): ...            # settings : dict lu dans un JSON optionnel
        def prepare(self, key, action, params): ... # LENT, avant l'enregistrement (lève ActionConflict)
        def fire(self, key): ...                    # RAPIDE, au moment de la décision
        def readState(self, key) -> float: ...      # état relu sur l'appareil, ou dernier état écrit
        def test_ping(self) -> dict: ...            # test_* : bouton dans "Select devices"

`key` identifie une action préparée (une action d'une rule) : l'app prépare chaque action
des rules avant l'enregistrement, puis ne fait plus que fire / stop avec sa clé.
Les méthodes test_* renvoient un dict de résultats affiché tel quel (une liste est résumée
à son nombre de valeurs ; renvoyer aussi les mesures brutes en liste, elles sont enregistrées
avec "Save test results") ; elles ne sont jamais
proposées comme actions dans les rules.
"""
import importlib.util
import inspect
from pathlib import Path


class Param:
    """Paramètre d'une action. Le type vient de la valeur par défaut (int, float ou texte)."""

    def __init__(self, default, min=None, max=None, choices=None, unit=""):
        self.default, self.min, self.max, self.choices, self.unit = default, min, max, choices, unit

    def describe(self) -> dict:
        return {"type": type(self.default).__name__, "default": self.default, "min": self.min,
                "max": self.max, "choices": self.choices, "unit": self.unit}


class Action:
    """states : {valeur: nom} pour un ensemble d'états, ou stateRange : (min, max) pour une plage.
    holdable : l'action peut être maintenue (fire puis stop), pour le mode continuous "between entries"."""

    def __init__(self, label, params=None, states=None, stateRange=None, holdable=False):
        self.label, self.params = label, params or {}
        self.states, self.stateRange, self.holdable = states, stateRange, holdable

    def describe(self) -> dict:
        values = list(self.states) if self.states else []
        stateRange = self.stateRange or ((min(values), max(values)) if values else (0, 1))
        return {"label": self.label, "params": {n: p.describe() for n, p in self.params.items()},
                "states": {str(k): v for k, v in (self.states or {}).items()},
                "state_range": list(stateRange), "holdable": self.holdable}


class ActionConflict(Exception):
    """Levée par prepare() quand deux actions ne peuvent pas coexister (ex. même canal, autres paramètres)."""


class DeviceDriver:
    name = "device"
    actions: dict = {}

    def connect(self, settings: dict) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def reset(self) -> None:
        """Oublie toutes les actions préparées (avant une nouvelle préparation)."""

    def prepare(self, key: str, action: str, params: dict) -> None:
        raise NotImplementedError

    def fire(self, key: str) -> None:
        raise NotImplementedError

    def stop(self, key: str) -> None:
        pass

    def stopAll(self) -> None:
        pass

    def readState(self, key: str) -> float:
        return 0.0

    def tests(self) -> list[str]:
        return [name for name, _ in inspect.getmembers(self, inspect.ismethod) if name.startswith("test_")]


def loadDriver(path) -> DeviceDriver:
    """Charge la classe Driver d'un fichier .py et renvoie une instance."""
    path = Path(path)
    spec = importlib.util.spec_from_file_location(f"driver_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "Driver"):
        raise ImportError(f"{path.name} has no class named Driver.")
    return module.Driver()


def describeDriver(driver: DeviceDriver) -> dict:
    return {"name": driver.name, "actions": {n: a.describe() for n, a in driver.actions.items()},
            "tests": driver.tests()}


def checkParams(spec: dict, params: dict) -> dict:
    """Valide et convertit des paramètres saisis (texte) selon la description d'une action."""
    out = {}
    for name, p in spec["params"].items():
        raw = params.get(name, p["default"])
        try:
            value = {"int": int, "float": float}.get(p["type"], str)(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{name}: expected a {p['type']} number.") from None
        if p["choices"] and value not in p["choices"]:
            raise ValueError(f"{name}: choose one of {p['choices']}.")
        if p["min"] is not None and value < p["min"] or p["max"] is not None and value > p["max"]:
            raise ValueError(f"{name}: must be between {p['min']} and {p['max']}.")
        out[name] = value
    return out
