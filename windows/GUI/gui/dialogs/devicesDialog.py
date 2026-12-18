"""Pop-up "Select devices" : choisir les drivers (un fichier .py par device), les connecter,
et lancer leurs tests (méthodes test_* du driver, ex. test_ping).

Chaque device a un nom (utilisé dans les rules), un fichier driver et, si besoin,
un fichier de réglages JSON (ex. chemin de la DLL, numéro de série).
"Save test results" : chaque test est enregistré dans <dossier>/<device>_<test>_<date>.json.
"""
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from core.jsonStore import loadJson, saveJson
from core.session import datedFile
from gui.widgets import Popup, SaveTestResults

DRIVERS_FOLDER = Path(__file__).resolve().parents[2] / "devices" / "drivers"


class DevicesDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Select devices")
        self.tree = ttk.Treeview(self, columns=("label", "driver", "settings", "status"), show="headings", height=5)
        for column, title, width in (("label", "Name", 120), ("driver", "Driver file", 170),
                                     ("settings", "Settings", 130), ("status", "Status", 170)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="w")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 4))
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._showSelected())

        nameRow = tk.Frame(self)
        nameRow.pack(fill=tk.X, padx=10)
        tk.Label(nameRow, text="Name:").pack(side=tk.LEFT)
        self.nameEntry = tk.Entry(nameRow, width=20)
        self.nameEntry.pack(side=tk.LEFT, padx=4)
        tk.Button(nameRow, text="Rename", command=self.rename).pack(side=tk.LEFT)

        actions = tk.Frame(self)
        actions.pack(fill=tk.X, padx=10, pady=4)
        for text, command in (("Add driver…", self.addDriver), ("Settings file…", self.chooseSettings),
                              ("Remove", self.remove)):
            tk.Button(actions, text=text, command=command).pack(side=tk.LEFT, padx=2)
        tk.Button(actions, text="Disconnect", command=self.disconnect).pack(side=tk.RIGHT, padx=2)
        tk.Button(actions, text="Connect", command=self.connect).pack(side=tk.RIGHT, padx=2)

        self.detailBox = tk.LabelFrame(self, text="Selected device")
        self.detailBox.pack(fill=tk.X, padx=10, pady=4)
        self.details = tk.Label(self.detailBox, text="", justify=tk.LEFT, anchor="w", wraplength=560)
        self.details.pack(fill=tk.X, padx=6, pady=4)
        self.testButtons = tk.Frame(self.detailBox)
        self.testButtons.pack(fill=tk.X, padx=6, pady=(0, 4))
        self.saveOptions = SaveTestResults(self, app.state)
        self.saveOptions.pack(fill=tk.X, padx=10, pady=(4, 0))
        self.results = tk.Text(self, height=7, width=72, font=("TkFixedFont", 9))
        self.results.pack(padx=10, pady=4)
        tk.Button(self, text="Close", command=self.close).pack(anchor="e", padx=10, pady=(0, 10))
        self._refresh()

    # --- liste ------------------------------------------------------------------
    def _refresh(self, select=None):
        self.tree.delete(*self.tree.get_children())
        descriptions = self.app.state.deviceDescriptions if self.app.manager.areDevicesRunning() else {}
        for i, device in enumerate(self.app.state.devices):
            description = descriptions.get(device["label"])
            status = "not connected" if description is None else description.get("error", "connected")
            self.tree.insert("", tk.END, iid=str(i), values=(device["label"], Path(device["path"]).name,
                                                             Path(device["settings_path"]).name if device.get("settings_path") else "-",
                                                             status))
        if select is not None:
            self.tree.selection_set([str(select)])
        self._showSelected()

    def _selected(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def _showSelected(self):
        for widget in self.testButtons.winfo_children():
            widget.destroy()
        index = self._selected()
        self.nameEntry.delete(0, tk.END)
        if index is None:
            self.details.configure(text="")
            return
        device = self.app.state.devices[index]
        self.nameEntry.insert(0, device["label"])
        description = self.app.state.deviceDescriptions.get(device["label"]) \
            if self.app.manager.areDevicesRunning() else None
        if description is None:
            self.details.configure(text="Not connected: press Connect.")
        elif "error" in description:
            self.details.configure(text=f"Connection failed: {description['error']}", fg="red")
        else:
            lines = [f"{description['name']} - actions:"]
            for name, action in description["actions"].items():
                params = ", ".join(f"{p} ({spec['unit'] or spec['type']})" for p, spec in action["params"].items())
                lines.append(f"  {name}: {action['label']} [{params}]")
            self.details.configure(text="\n".join(lines), fg="black")
            for test in description["tests"]:
                tk.Button(self.testButtons, text=test, command=lambda t=test: self.runTest(device["label"], t)
                          ).pack(side=tk.LEFT, padx=2)

    # --- édition ----------------------------------------------------------------
    def addDriver(self):
        path = filedialog.askopenfilename(parent=self, initialdir=DRIVERS_FOLDER, filetypes=[("Python driver", "*.py")])
        if not path:
            return
        labels = {d["label"] for d in self.app.state.devices}
        label, n = Path(path).stem.upper(), 2
        while label in labels:
            label, n = f"{Path(path).stem.upper()}_{n}", n + 1
        self.app.state.devices.append({"label": label, "path": path, "settings_path": ""})
        self._refresh(select=len(self.app.state.devices) - 1)

    def chooseSettings(self):
        index = self._selected()
        if index is None:
            return
        path = filedialog.askopenfilename(parent=self, filetypes=[("JSON", "*.json")])
        if path:
            self.app.state.devices[index]["settings_path"] = path
            self._refresh(select=index)

    def rename(self):
        index = self._selected()
        label = self.nameEntry.get().strip()
        if index is None or not label:
            return
        if any(d["label"] == label for i, d in enumerate(self.app.state.devices) if i != index):
            messagebox.showerror("Devices", f"'{label}' is already used.", parent=self)
            return
        old = self.app.state.devices[index]["label"]
        self.app.state.devices[index]["label"] = label
        for rule in self.app.state.rules:                       # les rules suivent le nouveau nom
            for action in rule["actions"]:
                if action["device"] == old:
                    action["device"] = label
        self._refresh(select=index)

    def remove(self):
        index = self._selected()
        if index is not None:
            del self.app.state.devices[index]
            self._refresh()

    # --- connexion et tests -----------------------------------------------------------
    def connect(self):
        if self.app.recording.locked:
            messagebox.showinfo("Devices", "Devices are locked " + "during a closed-loop recording or an end-to-end test.", parent=self)
            return
        try:
            specs = [{"label": d["label"], "path": d["path"],
                      "settings": loadJson(d["settings_path"]) if d.get("settings_path") else {}}
                     for d in self.app.state.devices]
        except Exception as error:
            messagebox.showerror("Devices", f"Settings file: {error}", parent=self)
            return
        self.configure(cursor="watch")
        self.update()
        try:
            self.app.state.deviceDescriptions = self.app.manager.startDevices(specs)
        except Exception as error:
            messagebox.showerror("Devices", str(error), parent=self)
        finally:
            self.configure(cursor="")
        self._refresh(select=self._selected())

    def disconnect(self):
        if self.app.recording.locked:
            messagebox.showinfo("Devices", "Devices are locked " + "during a closed-loop recording or an end-to-end test.", parent=self)
            return
        self.app.manager.stopDevices()
        self._refresh(select=self._selected())

    def runTest(self, label, test):
        self.configure(cursor="watch")
        self.update()
        start = datetime.now()
        try:
            reply = self.app.manager.deviceRequest("test", label, test)
            ok = reply[0] == "test_result"
            result = reply[1] if ok else {"error": str(reply[1])}
        except Exception as error:
            ok, result = False, {"error": str(error)}
        finally:
            self.configure(cursor="")
        text = "\n".join(f"{k}: {f'{len(v)} values' if isinstance(v, list) else v}" for k, v in result.items())
        saved = self._saveTest(label, test, start, ok, result)
        self.results.delete("1.0", tk.END)
        self.results.insert("1.0", f"{label} - {test}\n{text}" + (f"\n\nSaved in {saved}" if saved else ""))

    def _saveTest(self, label, test, start, ok, result):
        """Résultat complet (mesures brutes comprises) + device et réglages, si la case est cochée."""
        root = self.saveOptions.folder()
        if root is None:
            return None
        device = next((d for d in self.app.state.devices if d["label"] == label), {})
        try:
            settings = loadJson(device["settings_path"]) if device.get("settings_path") else {}
        except Exception as error:
            settings = {"error": str(error)}
        root.mkdir(parents=True, exist_ok=True)
        path = datedFile(root, f"{label}_{test}", ".json")
        saveJson(path, {"device": label, "driver": device.get("path"), "settings_file": device.get("settings_path"),
                        "settings": settings, "test": test, "date": start.isoformat(), "success": ok,
                        "result": result})
        return path
