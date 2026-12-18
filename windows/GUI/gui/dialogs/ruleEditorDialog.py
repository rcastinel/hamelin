"""Édition d'UNE rule d'action (ouverte depuis "Setup rules").

Zone, mode de déclenchement, cooldown, délai d'entrée, et une ou plusieurs actions
(d'une ou plusieurs devices). Le formulaire de paramètres de chaque action est construit
à partir de la description fournie par son driver. Rien n'est pris en compte avant Apply.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from closedloop.rules import DEFAULT_RULE
from devices.driverApi import checkParams

MODES = [("single_shot", "Single shot (once per recording)"),
         ("auto_rearm", "Auto re-arm (once per visit)"),
         ("continuous", "Continuous")]


class RuleEditorDialog(tk.Toplevel):
    def __init__(self, app, rule: dict, onApply):
        super().__init__(app.root)
        self.app, self.onApply = app, onApply
        self.rule = {**DEFAULT_RULE, **rule}
        self.title(f"Rule: {self.rule['name']}")
        self.actionRows = []

        top = tk.Frame(self)
        top.pack(fill=tk.X, padx=10, pady=(10, 4))
        tk.Label(top, text="Name").grid(row=0, column=0, sticky="w")
        self.name = tk.Entry(top, width=20)
        self.name.insert(0, self.rule["name"])
        self.name.grid(row=0, column=1, padx=4)
        tk.Label(top, text="Zone").grid(row=0, column=2, sticky="w")
        self.zone = ttk.Combobox(top, values=[a.name for a in app.state.areas], width=18, state="readonly")
        self.zone.set(self.rule["zone"])
        self.zone.grid(row=0, column=3, padx=4)
        self.enabled = tk.BooleanVar(value=self.rule["enabled"])
        tk.Checkbutton(top, text="Enabled", variable=self.enabled).grid(row=0, column=4, padx=8)

        modeBox = tk.LabelFrame(self, text="Trigger")
        modeBox.pack(fill=tk.X, padx=10, pady=4)
        self.mode = tk.StringVar(value=self.rule["mode"])
        for value, text in MODES:
            tk.Radiobutton(modeBox, text=text, variable=self.mode, value=value, command=self._refreshModeWidgets
                           ).pack(anchor="w", padx=4)
        self.continuousBox = tk.Frame(modeBox)
        self.continuousBox.pack(anchor="w", padx=28)
        tk.Label(self.continuousBox, text="Cooldown applies:").pack(side=tk.LEFT)
        self.continuousCooldown = tk.StringVar(value=self.rule["continuous_cooldown"])
        tk.Radiobutton(self.continuousBox, text="after each action (repeated while inside)",
                       variable=self.continuousCooldown, value="after_each_action",
                       command=self._refreshModeWidgets).pack(side=tk.LEFT)
        tk.Radiobutton(self.continuousBox, text="between two entries (held while inside)",
                       variable=self.continuousCooldown, value="between_entries",
                       command=self._refreshModeWidgets).pack(side=tk.LEFT)

        timing = tk.Frame(modeBox)
        timing.pack(anchor="w", padx=4, pady=4)
        tk.Label(timing, text="Cooldown (s)").pack(side=tk.LEFT)
        self.cooldown = tk.Entry(timing, width=6)
        self.cooldown.insert(0, f"{self.rule['cooldown_s']:g}")
        self.cooldown.pack(side=tk.LEFT, padx=(2, 10))
        self.exitResets = tk.BooleanVar(value=self.rule["exit_resets_cooldown"])
        self.exitResetsCheck = tk.Checkbutton(timing, text="Leaving and re-entering resets the cooldown",
                                              variable=self.exitResets)
        self.exitResetsCheck.pack(side=tk.LEFT)
        tk.Label(timing, text="Entry delay (ms)").pack(side=tk.LEFT, padx=(10, 2))
        self.entryDelay = tk.Entry(timing, width=6)
        self.entryDelay.insert(0, f"{self.rule['entry_delay_ms']:g}")
        self.entryDelay.pack(side=tk.LEFT)

        self.actionsBox = tk.LabelFrame(self, text="Actions (all fired together)")
        self.actionsBox.pack(fill=tk.X, padx=10, pady=4)
        for action in self.rule["actions"]:
            self._addActionRow(action)
        tk.Button(self, text="+ Add action", command=lambda: self._addActionRow(None)).pack(anchor="w", padx=10)

        bottom = tk.Frame(self)
        bottom.pack(fill=tk.X, padx=10, pady=10)
        tk.Button(bottom, text="Close", command=self.destroy).pack(side=tk.RIGHT)
        tk.Button(bottom, text="Apply", command=self.apply).pack(side=tk.RIGHT, padx=4)
        self._refreshModeWidgets()

    # --- actions ------------------------------------------------------------------
    def _addActionRow(self, action):
        descriptions = self.app.state.deviceDescriptions
        devices = [label for label, d in descriptions.items() if "error" not in d]
        if action is None and not devices:
            messagebox.showinfo("Rule", "Connect the devices first (Select devices).", parent=self)
            return
        row = _ActionRow(self.actionsBox, descriptions, devices, action, onRemove=self._removeActionRow)
        self.actionRows.append(row)

    def _removeActionRow(self, row):
        self.actionRows.remove(row)
        row.destroy()

    def _refreshModeWidgets(self):
        continuous = self.mode.get() == "continuous"
        held = continuous and self.continuousCooldown.get() == "between_entries"
        for widget in self.continuousBox.winfo_children():
            widget.configure(state=tk.NORMAL if continuous else tk.DISABLED)
        self.exitResetsCheck.configure(state=tk.DISABLED if held else tk.NORMAL)

    # --- validation ---------------------------------------------------------------
    def apply(self):
        try:
            rule = self._readRule()
        except ValueError as error:
            messagebox.showerror("Rule", str(error), parent=self)
            return
        if self.onApply(rule):
            self.rule = rule
            self.title(f"Rule: {rule['name']}")

    def _readRule(self) -> dict:
        name = self.name.get().strip()
        if not name:
            raise ValueError("Give the rule a name.")
        if not self.zone.get():
            raise ValueError("Choose a zone (draw areas in Select areas).")
        try:
            cooldown = float(self.cooldown.get())
            entryDelay = float(self.entryDelay.get())
            assert cooldown >= 0 and entryDelay >= 0
        except (ValueError, AssertionError):
            raise ValueError("Cooldown and entry delay must be positive numbers.") from None
        mode, continuousCooldown = self.mode.get(), self.continuousCooldown.get()
        if mode == "continuous" and continuousCooldown == "after_each_action" and cooldown <= 0:
            raise ValueError("A continuous rule repeated after each action needs a cooldown > 0 (its period).")
        held = mode == "continuous" and continuousCooldown == "between_entries"
        actions = [row.read(needsHold=held) for row in self.actionRows]
        return {**self.rule, "name": name, "zone": self.zone.get(), "enabled": self.enabled.get(),
                "mode": mode, "continuous_cooldown": continuousCooldown, "cooldown_s": cooldown,
                "exit_resets_cooldown": self.exitResets.get(), "entry_delay_ms": entryDelay, "actions": actions}


class _ActionRow(tk.Frame):
    """Une action : device, action, puis un champ par paramètre (d'après la description du driver)."""

    def __init__(self, parent, descriptions, devices, action, onRemove):
        super().__init__(parent)
        self.pack(fill=tk.X, padx=4, pady=3)
        self.descriptions = descriptions
        self.stored = action or {}
        self.device = ttk.Combobox(self, values=devices, width=14, state="readonly")
        self.action = ttk.Combobox(self, width=10, state="readonly")
        self.device.pack(side=tk.LEFT)
        self.action.pack(side=tk.LEFT, padx=4)
        self.paramsFrame = tk.Frame(self)
        self.paramsFrame.pack(side=tk.LEFT)
        tk.Button(self, text="−", width=2, command=lambda: onRemove(self)).pack(side=tk.RIGHT)
        self.fields = {}
        self.device.bind("<<ComboboxSelected>>", lambda e: self._onDevice())
        self.action.bind("<<ComboboxSelected>>", lambda e: self._buildParams())
        if action:
            self.device.set(action["device"])
            self._onDevice(keep=action["action"])
        elif devices:
            self.device.set(devices[0])
            self._onDevice()

    def _spec(self):
        return self.descriptions.get(self.device.get(), {}).get("actions", {}).get(self.action.get())

    def _onDevice(self, keep=None):
        actions = list(self.descriptions.get(self.device.get(), {}).get("actions", {}))
        self.action.configure(values=actions)
        self.action.set(keep or (actions[0] if actions else ""))
        self._buildParams()

    def _buildParams(self):
        for widget in self.paramsFrame.winfo_children():
            widget.destroy()
        self.fields.clear()
        spec = self._spec()
        storedParams = self.stored.get("params", {}) if self.stored.get("action") == self.action.get() else {}
        if spec is None:                                          # device pas connecté : on garde les valeurs
            params = {name: {"choices": None, "unit": "", "default": value} for name, value in storedParams.items()}
            tk.Label(self.paramsFrame, text="(device not connected)", fg="gray").pack(side=tk.LEFT)
        else:
            params = spec["params"]
        for name, p in params.items():
            tk.Label(self.paramsFrame, text=name).pack(side=tk.LEFT, padx=(6, 1))
            value = storedParams.get(name, p["default"])
            if p["choices"]:
                field = ttk.Combobox(self.paramsFrame, values=p["choices"], width=5, state="readonly")
                field.set(value)
            else:
                field = tk.Entry(self.paramsFrame, width=7)
                field.insert(0, str(value))
            if spec is None:
                field.configure(state="disabled")
            field.pack(side=tk.LEFT)
            if p["unit"]:
                tk.Label(self.paramsFrame, text=p["unit"], fg="gray").pack(side=tk.LEFT)
            self.fields[name] = field

    def read(self, needsHold: bool) -> dict:
        device, action = self.device.get(), self.action.get()
        if not device or not action:
            raise ValueError("Each action needs a device and an action.")
        values = {name: field.get() for name, field in self.fields.items()}
        spec = self._spec()
        if spec is None:                                          # valeurs gardées telles quelles
            return {"device": device, "action": action, "params": dict(self.stored.get("params", {}))}
        try:
            params = checkParams(spec, values)
        except ValueError as error:
            raise ValueError(f"{device} / {action}: {error}") from None
        if needsHold and not spec["holdable"]:
            raise ValueError(f"{device} / {action} cannot be held (start then stop): choose another mode.")
        return {"device": device, "action": action, "params": params}
