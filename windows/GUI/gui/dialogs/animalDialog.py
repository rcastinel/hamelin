"""Pop-up "Select animal" : une ligne par animal (ID, détails), et l'animal courant.

Rien n'est pris en compte avant "Apply" : fermer sans Apply annule les modifications.
"""
import tkinter as tk

from core.models import Animal
from gui.widgets import EditableRows, Popup, saveLoadButtons


class AnimalDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Select animal")
        tk.Label(self, text="One line per animal. The selected one is saved with the recordings."
                 ).pack(anchor="w", padx=10, pady=(10, 0))
        self.rows = EditableRows(self, ["ID", "Details"], selectable=True)
        self.rows.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.rows.setRows([[a.id, a.details] for a in app.state.animals], app.state.currentAnimalIndex)

        bottom = tk.Frame(self)
        bottom.pack(fill=tk.X, padx=10, pady=(0, 10))
        saveLoadButtons(bottom, lambda: app.state.animalsDict(self._animals(), self.rows.selectedIndex()),
                        self._load, "animals.json").pack(side=tk.LEFT)
        tk.Button(bottom, text="Close", command=self.close).pack(side=tk.RIGHT)
        tk.Button(bottom, text="Apply", command=self.apply).pack(side=tk.RIGHT, padx=4)

    def apply(self):
        self.app.state.animals = self._animals()
        self.app.state.currentAnimalIndex = self.rows.selectedIndex()

    def _animals(self) -> list[Animal]:
        return [Animal(animalId, details) for animalId, details in self.rows.values()]

    def _load(self, data):
        rows = data["animals"]
        ids = [r[0] for r in rows]
        current = data.get("current_animal_id")
        self.rows.setRows(rows, ids.index(current) if current in ids else None)
