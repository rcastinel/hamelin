"""Bandeau de courbes sous les trois panneaux : défile en temps réel, même vidéo en pause.

Une ligne par courbe, chacune masquable par sa case à cocher. La case sert aussi de
légende : elle est de la couleur de sa courbe. Les valeurs sont dessinées en escalier
(un état reste vrai jusqu'au changement suivant).
"""
import time
import tkinter as tk
from collections import deque

from config import SIGNAL_WINDOW_S

COLORS = ["#534AB7", "#0F6E56", "#993C1D", "#185FA5", "#993556", "#3B6D11", "#854F0B", "#5E5E5E"]
LEGEND_WIDTH = 210


class SignalBand(tk.Frame):
    def __init__(self, parent, height: int):
        super().__init__(parent, height=height)
        self.legend = tk.Frame(self, width=LEGEND_WIDTH)
        self.legend.pack(side=tk.LEFT, fill=tk.Y)
        self.legend.pack_propagate(False)
        self.canvas = tk.Canvas(self, height=height, background="white", highlightthickness=0)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.signals = {}                     # nom -> dict(color, visible, data, low, high)

    def push(self, name: str, tNs: int, value: float, valueRange=(0, 1)) -> None:
        signal = self.signals.get(name)
        if signal is None:
            signal = self._addSignal(name, valueRange)
        data = signal["data"]
        if not data or data[-1][1] != value:          # en escalier : seuls les changements comptent
            data.append((tNs, value))

    def _addSignal(self, name, valueRange):
        color = COLORS[len(self.signals) % len(COLORS)]
        visible = tk.BooleanVar(value=True)
        tk.Checkbutton(self.legend, text=name, variable=visible, fg=color, activeforeground=color,
                       anchor="w", command=self.redraw).pack(fill=tk.X)
        low, high = valueRange
        signal = {"color": color, "visible": visible, "data": deque(), "low": low, "high": high if high > low else low + 1}
        self.signals[name] = signal
        return signal

    def redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        shown = [s for s in self.signals.values() if s["visible"].get()]
        now = time.perf_counter_ns()
        windowNs = SIGNAL_WINDOW_S * 1e9
        axisHeight = 14
        if shown:
            laneHeight = (height - axisHeight) / len(shown)
            for lane, signal in enumerate(shown):
                top = lane * laneHeight
                bottom = top + laneHeight - 4
                canvas.create_line(0, bottom, width, bottom, fill="#e5e5e5")
                self._drawSteps(signal, now, windowNs, width, top + 4, bottom)
        canvas.create_text(4, height - 2, text=f"-{SIGNAL_WINDOW_S} s", anchor="sw", fill="#777777")
        canvas.create_text(width - 4, height - 2, text="now", anchor="se", fill="#777777")
        for signal in self.signals.values():          # on oublie ce qui est sorti de la fenêtre
            data = signal["data"]
            while len(data) > 1 and data[1][0] < now - windowNs:
                data.popleft()

    def _drawSteps(self, signal, now, windowNs, width, top, bottom):
        data = signal["data"]
        if not data:
            return
        span = signal["high"] - signal["low"]

        def x(t):
            return max(0.0, width - (now - t) / windowNs * width)

        def y(v):
            return bottom - (min(max(v, signal["low"]), signal["high"]) - signal["low"]) / span * (bottom - top)

        points = []
        for i, (t, v) in enumerate(data):
            if i > 0:
                points += [x(t), y(data[i - 1][1])]
            points += [x(t), y(v)]
        points += [width, y(data[-1][1])]
        canvas_points = points if len(points) >= 4 else points + points
        self.canvas.create_line(*canvas_points, fill=signal["color"], width=2)
