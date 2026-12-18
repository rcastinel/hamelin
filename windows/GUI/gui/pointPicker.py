"""Saisie de points en cliquant sur l'image (zones, points de l'arène, LED).

    clic gauche : ajouter un point          clic droit : retirer le dernier
    double clic / Entrée : terminer         Échap : annuler

style : "polygon" (zone libre), "circle" (centre puis un point du bord),
        "points" (points numérotés : arène, LED).
constrain(previous, point) -> points à ajouter : permet de modifier un clic
        (contournement des autres zones). Un clic droit retire tout ce qu'un clic a ajouté.
validate(points) -> message d'erreur ou None : vérifié avant de terminer.

Pendant la saisie, seuls "Live", les zones et le tracé en cours sont affichés.
"""
from tkinter import messagebox

import cv2

from gui.overlays import drawNumberedPoints, drawPolygon


class PointPicker:
    def __init__(self, app, color, onDone, onCancel=None, style="polygon", minPoints=3, maxPoints=None,
                 constrain=None, validate=None):
        self.app, self.color = app, color
        self.onDone, self.onCancel = onDone, onCancel
        self.style, self.minPoints, self.maxPoints = style, minPoints, maxPoints
        self.constrain, self.validate = constrain, validate
        self.points = []
        self.groups = []                 # nombre de points ajoutés par chaque clic

    def start(self) -> None:
        self.app.videoView.setMouseHandlers(left=self._add, right=self._undo, double=self._doubleClick)
        self.app.overlays.exclusiveLayer = self._draw
        self.app.root.bind("<Return>", lambda e: self.finish())
        self.app.root.bind("<Escape>", lambda e: self.cancel())
        self.app.requestRedraw()

    def finish(self) -> None:
        if len(self.points) < self.minPoints:
            return
        points = list(self.points)
        if self.constrain is not None and self.style == "polygon":
            points += self.constrain(points[-1], points[0])[:-1]      # trait de fermeture
        points = [[round(x, 1), round(y, 1)] for x, y in points]
        error = self.validate(points) if self.validate else None
        if error:
            messagebox.showwarning("Areas", error, parent=self.app.root)
            if self.maxPoints is not None and len(self.points) >= self.maxPoints:
                self._undo()             # sinon on ne pourrait plus cliquer
            return
        self._stop()
        self.onDone(points)

    def cancel(self) -> None:
        self._stop()
        if self.onCancel:
            self.onCancel()

    # --- interne --------------------------------------------------------------
    def _add(self, x, y):
        previous = self.points[-1] if self.points else None
        added = self.constrain(previous, (x, y)) if self.constrain else [(x, y)]
        self.points.extend(added)
        self.groups.append(len(added))
        self.app.requestRedraw()          # utile quand l'image est en pause
        if self.maxPoints is not None and len(self.points) >= self.maxPoints:
            self.finish()

    def _undo(self, *_):
        if self.groups:
            del self.points[-self.groups.pop():]
            self.app.requestRedraw()

    def _doubleClick(self, x, y):
        # Le double clic a déjà ajouté un point par son premier clic : on garde celui-là
        self.finish()

    def _stop(self):
        self.app.videoView.clearMouseHandlers()
        self.app.overlays.exclusiveLayer = None
        self.app.root.unbind("<Return>")
        self.app.root.unbind("<Escape>")
        self.app.requestRedraw()

    def _draw(self, img, scale, frame):
        if self.style == "polygon":
            drawPolygon(img, self.points, self.color, scale, closed=len(self.points) >= 3)
        elif self.style == "circle":
            for x, y in self.points:
                cv2.drawMarker(img, (int(x * scale), int(y * scale)), self.color, cv2.MARKER_CROSS, 16, 2)
        else:
            drawNumberedPoints(img, self.points, self.color, scale)
