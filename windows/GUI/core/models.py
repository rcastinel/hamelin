"""Données éditées dans l'interface. Chaque classe sait se convertir en dict (JSON)."""
from dataclasses import asdict, dataclass, field


@dataclass
class Area:
    name: str
    color: str                                    # "#rrggbb"
    points: list = field(default_factory=list)   # [[x, y], ...] en pixels de l'image brute
    visible: bool = True
    shape: str = "polygon"                        # "polygon" (tracé libre) ou "circle"
    # Pour un cercle : les deux clics (pixels bruts) et la correction de distorsion.
    # {"center_px", "edge_px", "corrected", + "center", "radius", "unit", "space" (infos)}
    # `points` contient alors le cercle sous forme de polygone, tel qu'il apparaît dans l'image.
    circle: dict | None = None

    def toDict(self) -> dict:
        return asdict(self)

    @classmethod
    def fromDict(cls, d: dict) -> "Area":
        return cls(d["name"], d["color"], [list(p) for p in d.get("points", [])], d.get("visible", True),
                   d.get("shape", "polygon"), d.get("circle"))


@dataclass
class Animal:
    id: str
    details: str = ""


@dataclass
class LabelValue:
    """Un champ de métadonnées libre."""
    label: str
    value: str = ""
