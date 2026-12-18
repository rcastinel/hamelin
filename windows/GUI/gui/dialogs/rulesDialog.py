"""Pop-up "Setup rules" : la rule de décision, puis la liste des rules d'action.

Décision : expression en texte (vérifiée pendant la frappe, et évaluée en direct sur la pose
actuelle si le modèle tourne), point de référence, confiance minimale, gestion de
l'incertitude, hystérésis, filtre One-Euro. Rien n'est pris en compte avant Apply.
Les rules d'action s'éditent dans leur propre fenêtre (RuleEditorDialog).
Pendant un enregistrement closed-loop, la configuration est verrouillée.
"""
import time
import tkinter as tk
from tkinter import messagebox, ttk

from closedloop.decision import DEFAULT_DECISION
from closedloop.expressions import ExpressionError, checkSyntax, compileDecision, compileReference
from closedloop.rules import DEFAULT_RULE
from gui.dialogs.ruleEditorDialog import RuleEditorDialog
from gui.widgets import Popup, saveLoadButtons

MODE_NAMES = {"single_shot": "single shot", "auto_rearm": "auto re-arm", "continuous": "continuous"}


class RulesDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Setup rules")
        self.lastLiveUpdate = 0.0
        self._buildDecision(app.state.decision)
        self._buildRules()
        bottom = tk.Frame(self)
        bottom.pack(fill=tk.X, padx=10, pady=8)
        saveLoadButtons(bottom, app.state.rulesDict, self._load, "rules.json").pack(side=tk.LEFT)
        tk.Button(bottom, text="Close", command=self.close).pack(side=tk.RIGHT)
        self.listen("cl_frame", self._onFrame)
        self._refreshRules()

    # ================================================================ décision
    def _buildDecision(self, d):
        d = {**DEFAULT_DECISION, **d}
        box = tk.LabelFrame(self, text="Decision: is the pose reliable, and where is the animal?")
        box.pack(fill=tk.X, padx=10, pady=(10, 4))
        self.expression, self.reference = tk.StringVar(value=d["expression"]), tk.StringVar(value=d["reference"])
        rows = (("Decision", self.expression, "count(snout, left_ear, right_ear, p=0.8) >= 2 and implant.p > 0.6"),
                ("Reference point", self.reference, "mean(snout, left_ear, right_ear)"))
        self.liveLabels = []
        for row, (label, var, example) in enumerate(rows):
            tk.Label(box, text=label).grid(row=2 * row, column=0, sticky="w", padx=4)
            tk.Entry(box, textvariable=var, width=62, font=("TkFixedFont", 10)).grid(row=2 * row, column=1, padx=4, pady=2)
            live = tk.Label(box, text="", anchor="w", fg="gray")
            live.grid(row=2 * row + 1, column=1, sticky="w", padx=4)
            self.liveLabels.append(live)
            var.trace_add("write", lambda *_: self._checkSyntax())
        tk.Label(box, text="Markers: name (present), name.p name.x name.y, count(..., p=0.8), mean(...), xor(...), "
                           "and / or / not. Empty decision = always true; empty reference = mean of all markers.",
                 fg="gray", wraplength=600, justify=tk.LEFT).grid(row=4, column=0, columnspan=2, sticky="w", padx=4)
        self.markersLabel = tk.Label(box, text="", anchor="w", font=("TkFixedFont", 9))
        self.markersLabel.grid(row=5, column=0, columnspan=2, sticky="w", padx=4)

        options = tk.Frame(box)
        options.grid(row=6, column=0, columnspan=2, sticky="w", padx=4, pady=4)
        self.fields = {}

        def number(parent, key, value, width=6):
            entry = tk.Entry(parent, width=width)
            entry.insert(0, f"{value:g}")
            self.fields[key] = entry
            return entry

        line1 = tk.Frame(options)
        line1.pack(anchor="w")
        tk.Label(line1, text="Min confidence").pack(side=tk.LEFT)
        number(line1, "min_confidence", d["min_confidence"]).pack(side=tk.LEFT, padx=(2, 12))
        self.block = tk.BooleanVar(value=d["block_when_unsure"])
        tk.Checkbutton(line1, text="Block stimulations when the decision is false", variable=self.block).pack(side=tk.LEFT)
        line2 = tk.Frame(options)
        line2.pack(anchor="w")
        tk.Label(line2, text="Uncertainty longer than").pack(side=tk.LEFT)
        number(line2, "unsure_exit_ms", d["unsure_exit_ms"]).pack(side=tk.LEFT, padx=2)
        tk.Label(line2, text="ms counts as leaving the zone (0 = at once)").pack(side=tk.LEFT)
        line3 = tk.Frame(options)
        line3.pack(anchor="w")
        tk.Label(line3, text="Hysteresis (0 = off): entry").pack(side=tk.LEFT)
        number(line3, "hysteresis_in_ms", d["hysteresis_in_ms"]).pack(side=tk.LEFT, padx=2)
        tk.Label(line3, text="ms   exit").pack(side=tk.LEFT)
        number(line3, "hysteresis_out_ms", d["hysteresis_out_ms"]).pack(side=tk.LEFT, padx=2)
        tk.Label(line3, text="ms").pack(side=tk.LEFT)
        line4 = tk.Frame(options)
        line4.pack(anchor="w")
        self.oneEuro = tk.BooleanVar(value=d["one_euro"]["enabled"])
        tk.Checkbutton(line4, text="One-Euro filter on positions:  min_cutoff", variable=self.oneEuro).pack(side=tk.LEFT)
        number(line4, "min_cutoff", d["one_euro"]["min_cutoff"]).pack(side=tk.LEFT, padx=2)
        tk.Label(line4, text="Hz   beta").pack(side=tk.LEFT)
        number(line4, "beta", d["one_euro"]["beta"]).pack(side=tk.LEFT, padx=2)
        tk.Button(box, text="Apply", command=self.applyDecision).grid(row=7, column=1, sticky="e", padx=4, pady=4)
        self._checkSyntax()

    def _readDecision(self) -> dict:
        try:
            values = {key: float(entry.get()) for key, entry in self.fields.items()}
        except ValueError:
            raise ValueError("Confidence, delays and filter settings must be numbers.") from None
        markers = self.app.state.markers or None
        for text in (self.expression.get(), self.reference.get()):
            checkSyntax(text, markers)
        return {"expression": self.expression.get().strip(), "reference": self.reference.get().strip(),
                "min_confidence": values["min_confidence"], "block_when_unsure": self.block.get(),
                "unsure_exit_ms": values["unsure_exit_ms"], "hysteresis_in_ms": values["hysteresis_in_ms"],
                "hysteresis_out_ms": values["hysteresis_out_ms"],
                "one_euro": {"enabled": self.oneEuro.get(), "min_cutoff": values["min_cutoff"], "beta": values["beta"]}}

    def applyDecision(self):
        if self._locked():
            return
        try:
            self.app.state.decision = self._readDecision()
        except (ValueError, ExpressionError) as error:
            messagebox.showerror("Decision", str(error), parent=self)
            return
        self.app.pushClosedLoopConfig()

    def _checkSyntax(self):
        """Vérification pendant la frappe (les noms de marqueurs ne sont connus qu'avec un modèle)."""
        for var, label in zip((self.expression, self.reference), self.liveLabels):
            try:
                checkSyntax(var.get(), self.app.state.markers or None)
                label.configure(text="ok" if var.get().strip() else "(empty)", fg="gray")
            except ExpressionError as error:
                label.configure(text=str(error), fg="red")

    def _onFrame(self, frame):
        """Évaluation en direct sur la pose actuelle (texte tapé, même avant Apply)."""
        if time.perf_counter() - self.lastLiveUpdate < 0.2 or not self.app.state.markers:
            return
        self.lastLiveUpdate = time.perf_counter()
        markers = self.app.state.markers
        pose = {m: tuple(frame["pose"][i]) for i, m in enumerate(markers)}
        try:
            minConfidence = float(self.fields["min_confidence"].get())
        except ValueError:
            return
        self.markersLabel.configure(text="Now: " + "  ".join(f"{m} {pose[m][2]:.2f}" for m in markers))
        try:
            value = compileDecision(self.expression.get(), markers, minConfidence)(pose)
            self.liveLabels[0].configure(text=f"now: {'TRUE' if value else 'FALSE'}",
                                         fg="dark green" if value else "red")
            point = compileReference(self.reference.get(), markers, minConfidence)(pose)
            self.liveLabels[1].configure(text=f"now: ({point[0]:.0f}, {point[1]:.0f}) px" if point
                                         else "now: none (no marker present)", fg="dark green" if point else "red")
        except ExpressionError as error:
            self.liveLabels[0].configure(text=str(error), fg="red")

    # ================================================================ rules d'action
    def _buildRules(self):
        box = tk.LabelFrame(self, text="Action rules")
        box.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        self.tree = ttk.Treeview(box, columns=("on", "name", "zone", "mode", "actions"), show="headings", height=6)
        for column, title, width in (("on", "On", 40), ("name", "Name", 120), ("zone", "Zone", 100),
                                     ("mode", "Mode", 160), ("actions", "Actions", 230)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="w")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.tree.bind("<Double-1>", lambda e: self.editRule())
        buttons = tk.Frame(box)
        buttons.pack(fill=tk.X, padx=4, pady=(0, 4))
        for text, command in (("+", self.addRule), ("Edit…", self.editRule),
                              ("Enable / disable", self.toggleRule), ("Delete", self.deleteRule)):
            tk.Button(buttons, text=text, command=command).pack(side=tk.LEFT, padx=2)

    def _refreshRules(self, select=None):
        self.tree.delete(*self.tree.get_children())
        for i, rule in enumerate(self.app.state.rules):
            mode = MODE_NAMES[rule["mode"]]
            if rule["mode"] == "continuous":
                mode += " (held)" if rule["continuous_cooldown"] == "between_entries" else " (repeated)"
            actions = ", ".join(f"{a['device']}.{a['action']}" for a in rule["actions"]) or "-"
            self.tree.insert("", tk.END, iid=str(i), values=("yes" if rule["enabled"] else "no", rule["name"],
                                                             rule["zone"], mode, actions))
        if select is not None:
            self.tree.selection_set([str(select)])

    def _selected(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def addRule(self):
        if self._locked():
            return
        ids = {r["id"] for r in self.app.state.rules}
        n = 1
        while f"r{n}" in ids:
            n += 1
        rule = {**DEFAULT_RULE, "id": f"r{n}", "name": f"rule {n}"}
        RuleEditorDialog(self.app, rule, onApply=self._saveRule)

    def editRule(self):
        index = self._selected()
        if index is not None and not self._locked():
            RuleEditorDialog(self.app, self.app.state.rules[index], onApply=self._saveRule)

    def _saveRule(self, rule) -> bool:
        if self._locked():
            return False
        rules = self.app.state.rules
        index = next((i for i, r in enumerate(rules) if r["id"] == rule["id"]), None)
        if index is None:
            rules.append(rule)
            index = len(rules) - 1
        else:
            rules[index] = rule
        self.app.pushClosedLoopConfig()
        if self.winfo_exists():
            self._refreshRules(select=index)
        return True

    def toggleRule(self):
        index = self._selected()
        if index is not None and not self._locked():
            self.app.state.rules[index]["enabled"] = not self.app.state.rules[index]["enabled"]
            self.app.pushClosedLoopConfig()
            self._refreshRules(select=index)

    def deleteRule(self):
        index = self._selected()
        if index is not None and not self._locked():
            del self.app.state.rules[index]
            self.app.pushClosedLoopConfig()
            self._refreshRules()

    # ================================================================ divers
    def _load(self, data):
        if self._locked():
            return
        self.app.state.decision = {**DEFAULT_DECISION, **data.get("decision", {})}
        self.app.state.rules = [{**DEFAULT_RULE, **r} for r in data.get("rules", [])]
        d = self.app.state.decision
        self.expression.set(d["expression"])
        self.reference.set(d["reference"])
        self.block.set(d["block_when_unsure"])
        self.oneEuro.set(d["one_euro"]["enabled"])
        values = {**d, "min_cutoff": d["one_euro"]["min_cutoff"], "beta": d["one_euro"]["beta"]}
        for key, entry in self.fields.items():
            entry.delete(0, tk.END)
            entry.insert(0, f"{values[key]:g}")
        self.app.pushClosedLoopConfig()
        self._refreshRules()

    def _locked(self) -> bool:
        if self.app.recording.locked:
            messagebox.showinfo("Rules", "Rules are locked during a closed-loop recording or an end-to-end test.", parent=self)
            return True
        return False
