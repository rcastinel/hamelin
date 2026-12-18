"""Briques d'interface réutilisées par plusieurs pop-ups."""
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from core.jsonStore import loadJson, saveJson


class Popup(tk.Toplevel):
    """Fenêtre pop-up qui se désabonne de l'EventBus quand on la ferme."""

    def __init__(self, app, title: str):
        super().__init__(app.root)
        self.app = app
        self.title(title)
        self._unsubscribers = []
        self.protocol("WM_DELETE_WINDOW", self.close)

    def listen(self, kind: str, callback) -> None:
        self._unsubscribers.append(self.app.bus.subscribe(kind, callback))

    def close(self) -> None:
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self.destroy()


class EditableRows(tk.Frame):
    """Tableau de lignes éditables (ex. label | valeur), avec + pour ajouter et − pour supprimer.

    selectable=True ajoute un bouton radio par ligne (ex. animal courant).
    Les valeurs ne vont nulle part toutes seules : la pop-up les lit avec values()
    et selectedIndex() quand on clique sur "Apply".
    """

    def __init__(self, parent, headers: list[str], selectable=False):
        super().__init__(parent)
        self.headers, self.selectable = headers, selectable
        self.rows = []                                  # [[StringVar, ...], ...]
        self.selected = tk.IntVar(value=-1)
        self.table = tk.Frame(self)
        self.table.pack(fill=tk.BOTH, expand=True)
        tk.Button(self, text="+", width=3, command=self.addRow).pack(anchor="w", pady=4)

    def setRows(self, values: list[list[str]], selectedIndex: int | None = None) -> None:
        self.rows = [[tk.StringVar(value=v) for v in row] for row in values]
        self.selected.set(-1 if selectedIndex is None else selectedIndex)
        self._redraw()

    def addRow(self) -> None:
        self.rows.append([tk.StringVar() for _ in self.headers])
        if self.selectable and self.selected.get() < 0:
            self.selected.set(len(self.rows) - 1)
        self._redraw()

    def removeRow(self, index: int) -> None:
        del self.rows[index]
        selected = self.selected.get()
        if selected == index:
            self.selected.set(-1)
        elif selected > index:
            self.selected.set(selected - 1)
        self._redraw()

    def values(self) -> list[list[str]]:
        return [[v.get() for v in row] for row in self.rows]

    def selectedIndex(self) -> int | None:
        selected = self.selected.get()
        return selected if 0 <= selected < len(self.rows) else None

    def _redraw(self) -> None:
        for widget in self.table.winfo_children():
            widget.destroy()
        offset = 1 if self.selectable else 0
        if self.selectable:
            tk.Label(self.table, text="Current").grid(row=0, column=0)
        for col, header in enumerate(self.headers):
            tk.Label(self.table, text=header).grid(row=0, column=col + offset, sticky="w")
        for r, row in enumerate(self.rows, start=1):
            if self.selectable:
                tk.Radiobutton(self.table, variable=self.selected, value=r - 1).grid(row=r, column=0)
            for col, var in enumerate(row):
                width = 18 if col == 0 else 40
                tk.Entry(self.table, textvariable=var, width=width).grid(row=r, column=col + offset, padx=2, pady=1)
            tk.Button(self.table, text="−", width=2,
                      command=lambda i=r - 1: self.removeRow(i)).grid(row=r, column=len(row) + offset)


def saveLoadButtons(parent, getData, setData, defaultName: str) -> tk.Frame:
    """Boutons 'Save JSON…' / 'Load JSON…' branchés sur getData() / setData(data)."""
    frame = tk.Frame(parent)

    def save():
        path = filedialog.asksaveasfilename(parent=parent, defaultextension=".json", initialfile=defaultName,
                                            filetypes=[("JSON", "*.json")])
        if path:
            saveJson(path, getData())

    def load():
        path = filedialog.askopenfilename(parent=parent, filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            setData(loadJson(path))
        except Exception as error:
            messagebox.showerror("Load failed", f"{path}\n{error}", parent=parent)

    tk.Button(frame, text="Save JSON…", command=save).pack(side=tk.LEFT, padx=2)
    tk.Button(frame, text="Load JSON…", command=load).pack(side=tk.LEFT, padx=2)
    return frame


class SaveTestResults(tk.Frame):
    """Case "Save test results" et dossier où ranger les résultats.

    Le dossier est commun à tous les tests (AppState.testsFolder) : choisi une fois, il est
    repris par les autres pop-ups. extraOption ajoute une seconde case (ex. "Save images"),
    active seulement quand la première est cochée.
    """

    def __init__(self, parent, state, extraOption: str | None = None):
        super().__init__(parent)
        self.state = state
        self.enabled, self.extra = tk.BooleanVar(value=False), tk.BooleanVar(value=False)
        tk.Checkbutton(self, text="Save test results", variable=self.enabled,
                       command=self._toggled).pack(side=tk.LEFT)
        self.extraBox = None
        if extraOption:
            self.extraBox = tk.Checkbutton(self, text=extraOption, variable=self.extra, state=tk.DISABLED)
            self.extraBox.pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(self, text="Folder…", command=self.chooseFolder).pack(side=tk.RIGHT)
        self.folderLabel = tk.Label(self, fg="gray", anchor="e")
        self.folderLabel.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=4)
        self._showFolder()

    def folder(self) -> Path | None:
        """Dossier où enregistrer, ou None si la case n'est pas cochée."""
        return Path(self.state.testsFolder) if self.enabled.get() and self.state.testsFolder else None

    def extraChecked(self) -> bool:
        return self.folder() is not None and self.extra.get()

    def chooseFolder(self) -> None:
        path = filedialog.askdirectory(parent=self, title="Folder for test results",
                                       initialdir=self.state.testsFolder or None)
        if path:
            self.state.testsFolder = path
        self._showFolder()

    def _toggled(self) -> None:
        if self.enabled.get() and not self.state.testsFolder:
            self.chooseFolder()
            if not self.state.testsFolder:
                self.enabled.set(False)
        if self.extraBox is not None:
            self.extraBox.configure(state=tk.NORMAL if self.enabled.get() else tk.DISABLED)

    def _showFolder(self) -> None:
        folder = self.state.testsFolder
        self.folderLabel.configure(text=("…" + folder[-37:]) if len(folder) > 38 else (folder or "no folder chosen"))
