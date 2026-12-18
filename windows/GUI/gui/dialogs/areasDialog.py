"""Pop-up "Select areas" : liste des zones, tracé sur l'image (libre ou cercle).

Le tracé se fait sur l'image figée (pause) ou sur le live, selon l'état du stream.
Pendant le tracé, seuls "Live", les zones et la zone en cours sont affichés.

- Tracé libre : un polygone. Si "Allow overlapping areas" est décoché, un trait qui
  traverse une autre zone la contourne automatiquement (points mitoyens ajoutés au clic).
- Cercle : deux clics, le centre puis un point du bord. Le rayon se modifie ensuite ici.
  "Correct with calibration" construit un cercle rond au sol (ou dans l'image corrigée)
  puis le déforme comme l'objectif.
"""
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

from config import AREA_COLORS
from core.areaGeometry import circleGeometry, constrainPoint, edgeForRadius, polygonsOverlap
from core.jsonStore import loadJson, saveJson
from core.models import Area
from gui.overlays import hexToBgr
from gui.pointPicker import PointPicker
from gui.widgets import Popup

HELP = {"free": "Left click: add point | right click: undo | double click or Enter: finish | Esc: cancel",
        "circle": "Click the center, then a point on the edge | right click: undo | Esc: cancel"}


class AreasDialog(Popup):
    def __init__(self, app):
        super().__init__(app, "Select areas")
        self.picker = None

        self.tree = ttk.Treeview(self, columns=("visible", "name", "shape", "points"), show="headings",
                                 height=8, selectmode="extended")
        for column, title, width in (("visible", "Shown", 60), ("name", "Name", 180),
                                     ("shape", "Shape", 70), ("points", "Points", 60)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="w")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 4))
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._onSelect())

        nameRow = tk.Frame(self)
        nameRow.pack(fill=tk.X, padx=10)
        tk.Label(nameRow, text="Name:").pack(side=tk.LEFT)
        self.nameEntry = tk.Entry(nameRow, width=25)
        self.nameEntry.pack(side=tk.LEFT, padx=4)
        self.nameEntry.bind("<Return>", lambda e: self.rename())
        tk.Button(nameRow, text="Rename", command=self.rename).pack(side=tk.LEFT)

        modeRow = tk.Frame(self)
        modeRow.pack(fill=tk.X, padx=10, pady=(4, 0))
        tk.Label(modeRow, text="Drawing mode:").pack(side=tk.LEFT)
        self.drawMode = tk.StringVar(value="free")
        tk.Radiobutton(modeRow, text="Free", variable=self.drawMode, value="free").pack(side=tk.LEFT)
        tk.Radiobutton(modeRow, text="Circle", variable=self.drawMode, value="circle").pack(side=tk.LEFT)
        self.allowOverlap = tk.BooleanVar(value=False)
        tk.Checkbutton(modeRow, text="Allow overlapping areas", variable=self.allowOverlap
                       ).pack(side=tk.LEFT, padx=12)

        actions = tk.Frame(self)
        actions.pack(fill=tk.X, padx=10, pady=4)
        for text, command in (("+", self.addArea), ("Draw", self.drawSelected), ("Color…", self.chooseColor),
                              ("Show / hide", self.toggleVisible), ("Delete", self.deleteSelected)):
            tk.Button(actions, text=text, command=command).pack(side=tk.LEFT, padx=2)

        circleBox = tk.LabelFrame(self, text="Circle (selected circle, and new circles)")
        circleBox.pack(fill=tk.X, padx=10, pady=4)
        tk.Label(circleBox, text="Radius:").pack(side=tk.LEFT, padx=(4, 2))
        self.radiusEntry = tk.Entry(circleBox, width=8)
        self.radiusEntry.pack(side=tk.LEFT)
        self.radiusUnit = tk.Label(circleBox, text="", width=3, anchor="w")
        self.radiusUnit.pack(side=tk.LEFT)
        self.corrected = tk.BooleanVar(value=False)
        tk.Checkbutton(circleBox, text="Correct with calibration", variable=self.corrected).pack(side=tk.LEFT, padx=8)
        tk.Button(circleBox, text="Apply", command=self.applyCircle).pack(side=tk.LEFT, padx=4, pady=4)

        files = tk.Frame(self)
        files.pack(fill=tk.X, padx=10, pady=4)
        tk.Button(files, text="Load…", command=self.load).pack(side=tk.LEFT, padx=2)
        tk.Button(files, text="Save all…", command=lambda: self.save(self.app.state.areas)).pack(side=tk.LEFT, padx=2)
        tk.Button(files, text="Save selection…", command=lambda: self.save(self._selectedAreas())
                  ).pack(side=tk.LEFT, padx=2)
        tk.Button(files, text="Close", command=self.close).pack(side=tk.RIGHT)

        # Barre affichée seulement pendant un tracé
        self.drawingBar = tk.Frame(self, bg="#fff3c4")
        self.drawingLabel = tk.Label(self.drawingBar, text="", bg="#fff3c4", wraplength=420, justify=tk.LEFT)
        self.drawingLabel.pack(side=tk.LEFT, padx=6, pady=4)
        tk.Button(self.drawingBar, text="Cancel", command=lambda: self.picker.cancel()).pack(side=tk.RIGHT, padx=2)
        tk.Button(self.drawingBar, text="Finish", command=lambda: self.picker.finish()).pack(side=tk.RIGHT, padx=2)

        self._refreshTree()

    # --- liste ------------------------------------------------------------------
    def _refreshTree(self, select=None):
        self.tree.delete(*self.tree.get_children())
        for i, area in enumerate(self.app.state.areas):
            tag = f"area{i}"
            self.tree.insert("", tk.END, iid=str(i), tags=(tag,),
                             values=("yes" if area.visible else "no", area.name, area.shape, len(area.points)))
            self.tree.tag_configure(tag, background=area.color)
        if select is not None:
            self.tree.selection_set([str(select)])
        self.app.requestRedraw()
        self.app.pushClosedLoopConfig()           # les zones servent aussi au closed-loop

    def _selectedIndices(self) -> list[int]:
        return [int(iid) for iid in self.tree.selection()]

    def _selectedAreas(self) -> list[Area]:
        return [self.app.state.areas[i] for i in self._selectedIndices()]

    def _onSelect(self):
        """Remplit le nom, et le rayon si la zone sélectionnée est un cercle."""
        areas = self._selectedAreas()
        self.nameEntry.delete(0, tk.END)
        self.radiusEntry.delete(0, tk.END)
        self.radiusUnit.configure(text="")
        if len(areas) != 1:
            return
        area = areas[0]
        self.nameEntry.insert(0, area.name)
        if area.shape == "circle":
            self.radiusEntry.insert(0, f"{area.circle['radius']:.2f}")
            self.radiusUnit.configure(text=area.circle["unit"])
            self.corrected.set(area.circle["corrected"])

    def _nextColor(self) -> str:
        used = {a.color for a in self.app.state.areas}
        free = [c for c in AREA_COLORS if c not in used]
        return free[0] if free else AREA_COLORS[len(self.app.state.areas) % len(AREA_COLORS)]

    # --- tracé ------------------------------------------------------------------
    def addArea(self):
        areas = self.app.state.areas
        areas.append(Area(name=f"area {len(areas) + 1}", color=self._nextColor()))
        self._refreshTree(select=len(areas) - 1)
        self.drawSelected()

    def drawSelected(self):
        indices = self._selectedIndices()
        if len(indices) != 1 or self.picker is not None:
            messagebox.showinfo("Areas", "Select one area to draw.", parent=self)
            return
        index, area = indices[0], self.app.state.areas[indices[0]]
        others = [a for a in self.app.state.areas if a is not area and len(a.points) >= 3]
        mode = self.drawMode.get()
        if mode == "circle" and self.corrected.get() and self._calibration() is None:
            return

        if mode == "free":
            def done(points):
                area.shape, area.circle, area.points = "polygon", None, points
                self._endDrawing(index)

            def constrain(previous, point):        # la case peut être cochée pendant le tracé
                if self.allowOverlap.get():
                    return [point]
                return constrainPoint(previous, point, [o.points for o in others])

            self.picker = PointPicker(self.app, hexToBgr(area.color), onDone=done,
                                      onCancel=lambda: self._endDrawing(index), style="polygon",
                                      constrain=constrain, validate=lambda pts: self._overlapError(pts, others))
        else:
            corrected = self.corrected.get()

            def done(clicks):
                self._setCircle(area, clicks[0], clicks[1], corrected)
                self._endDrawing(index)

            def validate(clicks):
                geometry = circleGeometry(clicks[0], clicks[1], corrected, self.app.state.calibration)
                return self._overlapError(geometry["points"], others)

            self.picker = PointPicker(self.app, hexToBgr(area.color), onDone=done,
                                      onCancel=lambda: self._endDrawing(index), style="circle",
                                      minPoints=2, maxPoints=2, validate=validate)
        self.app.areaBeingDrawn = area
        self.picker.start()
        image = "live image" if self.app.playing else "frozen image"
        self.drawingLabel.configure(text=f"Drawing '{area.name}' ({mode}) on the {image}. {HELP[mode]}")
        self.drawingBar.pack(fill=tk.X, padx=10, pady=(0, 8))

    def _endDrawing(self, index):
        self.picker = None
        self.app.areaBeingDrawn = None
        self.drawingBar.pack_forget()
        self._refreshTree(select=index)
        self._onSelect()

    def _overlapError(self, points, others) -> str | None:
        """Message si la zone recouvre une autre zone (et que ce n'est pas autorisé)."""
        if self.allowOverlap.get():
            return None
        size = self.app.state.frameSize()
        if size is None and self.app.currentFrame is not None:
            size = [self.app.currentFrame.shape[1], self.app.currentFrame.shape[0]]
        for other in others:
            if polygonsOverlap(points, other.points, size):
                return (f"This area overlaps '{other.name}' (the automatic detour takes the shortest "
                        "way around it). Undo clicks with right click and go around it, or tick "
                        "'Allow overlapping areas'.")
        return None

    # --- cercles ----------------------------------------------------------------
    def _calibration(self) -> dict | None:
        """Calibration utilisable pour corriger un cercle, sinon message et None."""
        calibration = self.app.state.calibration
        if not calibration or "K" not in calibration:
            messagebox.showinfo("Areas", "No calibration: compute or load one in Calibration first.", parent=self)
            return None
        size = self.app.state.frameSize()
        if size is not None and list(calibration["image_size"]) != list(size):
            messagebox.showinfo("Areas", f"The calibration was made at {calibration['image_size']}, "
                                         f"the camera is now {size}.", parent=self)
            return None
        return calibration

    def _setCircle(self, area, centerPx, edgePx, corrected):
        geometry = circleGeometry(centerPx, edgePx, corrected, self.app.state.calibration)
        area.shape, area.points = "circle", geometry.pop("points")
        area.circle = {"center_px": list(centerPx), "edge_px": list(edgePx), "corrected": corrected, **geometry}

    def applyCircle(self):
        """Applique le rayon et la correction au cercle sélectionné.

        Si on change la case "Correct", le cercle cliqué est reconstruit avec ou sans
        correction (son rayon change d'unité) ; sinon c'est le rayon tapé qui est appliqué.
        """
        indices = self._selectedIndices()
        if len(indices) != 1 or self.app.state.areas[indices[0]].shape != "circle":
            messagebox.showinfo("Areas", "Select one circle.", parent=self)
            return
        area = self.app.state.areas[indices[0]]
        circle, corrected = area.circle, self.corrected.get()
        if corrected and self._calibration() is None:
            return
        edge = circle["edge_px"]
        if corrected == circle["corrected"]:
            try:
                radius = float(self.radiusEntry.get())
                assert radius > 0
            except (ValueError, AssertionError):
                messagebox.showerror("Areas", "Enter a positive radius.", parent=self)
                return
            edge = edgeForRadius(circle["center_px"], edge, radius, corrected, self.app.state.calibration)
        geometry = circleGeometry(circle["center_px"], edge, corrected, self.app.state.calibration)
        others = [a for a in self.app.state.areas if a is not area and len(a.points) >= 3]
        error = self._overlapError(geometry["points"], others)
        if error:
            messagebox.showwarning("Areas", error, parent=self)
            return
        self._setCircle(area, circle["center_px"], edge, corrected)
        self._refreshTree(select=indices[0])
        self._onSelect()

    # --- autres actions ---------------------------------------------------------
    def rename(self):
        indices = self._selectedIndices()
        if len(indices) == 1 and self.nameEntry.get().strip():
            self.app.state.areas[indices[0]].name = self.nameEntry.get().strip()
            self._refreshTree(select=indices[0])

    def chooseColor(self):
        indices = self._selectedIndices()
        if len(indices) != 1:
            return
        area = self.app.state.areas[indices[0]]
        color = colorchooser.askcolor(area.color, parent=self)[1]
        if color:
            area.color = color
            self._refreshTree(select=indices[0])

    def toggleVisible(self):
        for area in self._selectedAreas():
            area.visible = not area.visible
        self._refreshTree()

    def deleteSelected(self):
        indices = set(self._selectedIndices())
        self.app.state.areas = [a for i, a in enumerate(self.app.state.areas) if i not in indices]
        self._refreshTree()

    # --- fichiers ---------------------------------------------------------------
    def save(self, areas):
        if not areas:
            messagebox.showinfo("Areas", "Nothing to save.", parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", initialfile="areas.json",
                                            filetypes=[("JSON", "*.json")])
        if path:
            saveJson(path, self.app.state.areasDict(areas))

    def load(self):
        """Ajoute les zones d'un fichier à la liste actuelle."""
        path = filedialog.askopenfilename(parent=self, filetypes=[("JSON", "*.json")])
        if not path:
            return
        data = loadJson(path)
        size, current = data.get("frame_size"), self.app.state.frameSize()
        if size and current and list(size) != list(current):
            messagebox.showwarning("Areas", f"These areas were drawn on {size[0]}x{size[1]} images, "
                                            f"the camera is now {current[0]}x{current[1]}.", parent=self)
        self.app.state.areas.extend(Area.fromDict(d) for d in data["areas"])
        self._refreshTree()

    def close(self):
        if self.picker is not None:
            self.picker.cancel()
        super().close()
