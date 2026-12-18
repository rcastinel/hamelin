"""Pop-up "Metadata" : champs libres label / valeur, ajoutables et supprimables.

Rien n'est pris en compte avant "Apply" : fermer sans Apply annule les modifications.
"""
import tkinter as tk

from core.models import LabelValue
from gui.widgets import EditableRows, Popup, saveLoadButtons


class MetadataDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Metadata")
        self.rows = EditableRows(self, ["Label", "Value"])
        self.rows.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.rows.setRows([[f.label, f.value] for f in app.state.metadata])

        bottom = tk.Frame(self)
        bottom.pack(fill=tk.X, padx=10, pady=(0, 10))
        saveLoadButtons(bottom, lambda: app.state.metadataDict(self._fields()), self._load,
                        "metadata.json").pack(side=tk.LEFT)
        tk.Button(bottom, text="Close", command=self.close).pack(side=tk.RIGHT)
        tk.Button(bottom, text="Apply", command=self.apply).pack(side=tk.RIGHT, padx=4)

    def apply(self):
        self.app.state.metadata = self._fields()

    def _fields(self) -> list[LabelValue]:
        return [LabelValue(label, value) for label, value in self.rows.values()]

    def _load(self, data):
        self.rows.setRows(data["fields"])
