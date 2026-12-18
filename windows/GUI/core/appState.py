"""Tout ce que l'utilisateur règle dans l'interface, au même endroit.

Les pop-ups modifient cet objet ; l'enregistrement en fait une copie dans le
dossier de session. Les méthodes *Dict() donnent le contenu des fichiers JSON :
ce sont les mêmes pour le bouton "Save" d'une pop-up et pour la session.
"""
from dataclasses import dataclass, field

from closedloop.decision import DEFAULT_DECISION
from core.models import Animal, Area, LabelValue


@dataclass
class AppState:
    cameraInfo: dict = field(default_factory=dict)        # describe() de la caméra ouverte
    cameraRequested: dict = field(default_factory=dict)   # dernières valeurs demandées
    cameraReadback: dict = field(default_factory=dict)    # valeurs relues (.get())
    cameraMeasured: dict = field(default_factory=dict)    # mesures sur les images (fps, taille...)
    metadata: list[LabelValue] = field(default_factory=list)
    animals: list[Animal] = field(default_factory=list)
    currentAnimalIndex: int | None = None
    areas: list[Area] = field(default_factory=list)
    calibration: dict | None = None
    # --- closed-loop
    model: dict | None = None                  # modèle choisi (voir ModelDialog)
    markers: list[str] = field(default_factory=list)   # noms des marqueurs, quand le modèle est prêt
    devices: list[dict] = field(default_factory=list)  # [{label, path, settings_path}]
    deviceDescriptions: dict = field(default_factory=dict)   # actions et tests de chaque device connecté
    decision: dict = field(default_factory=lambda: dict(DEFAULT_DECISION))
    rules: list[dict] = field(default_factory=list)
    # --- tests
    testsFolder: str = ""                       # dossier où sont rangés les résultats des tests

    # --- accès pratiques ----------------------------------------------------
    def currentAnimal(self) -> Animal | None:
        if self.currentAnimalIndex is None or self.currentAnimalIndex >= len(self.animals):
            return None
        return self.animals[self.currentAnimalIndex]

    def frameSize(self) -> list | None:
        if "measured_width" not in self.cameraMeasured:
            return None
        return [self.cameraMeasured["measured_width"], self.cameraMeasured["measured_height"]]

    # --- contenu des fichiers JSON -------------------------------------------
    def cameraSettingsDict(self) -> dict:
        return {"camera": self.cameraInfo, "requested": self.cameraRequested,
                "readback": self.cameraReadback, "measured": self.cameraMeasured}

    def metadataDict(self, fields: list[LabelValue] | None = None) -> dict:
        fields = self.metadata if fields is None else fields
        return {"fields": [[f.label, f.value] for f in fields]}

    def animalsDict(self, animals: list[Animal] | None = None, currentIndex: int | None = None) -> dict:
        if animals is None:
            animals, currentIndex = self.animals, self.currentAnimalIndex
        current = animals[currentIndex] if currentIndex is not None and currentIndex < len(animals) else None
        return {"animals": [[a.id, a.details] for a in animals],
                "current_animal_id": current.id if current else None}

    def rulesDict(self) -> dict:
        return {"decision": self.decision, "rules": self.rules}

    def modelDict(self) -> dict:
        return {"model": self.model, "markers": self.markers}

    def devicesDict(self) -> dict:
        return {"devices": self.devices, "descriptions": self.deviceDescriptions}

    def areasForClosedLoop(self) -> list[dict]:
        return [{"name": a.name, "points": a.points} for a in self.areas if len(a.points) >= 3]

    def areasDict(self, areas: list[Area] | None = None) -> dict:
        areas = self.areas if areas is None else areas
        return {"frame_size": self.frameSize(), "areas": [a.toDict() for a in areas]}
