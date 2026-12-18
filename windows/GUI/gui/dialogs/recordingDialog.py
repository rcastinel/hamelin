"""Pop-ups "Run baseline recording" et "Run closed-loop recording".

Demande où enregistrer, puis crée un dossier unique
<nom>_session_DD-MM-YYYY_hh-mm-ss contenant la vidéo brute, les timestamps
et tous les réglages. Durée fixe ou indéfinie ; "Stop recording" dans les deux cas.
L'enregistrement continue si on ferme cette fenêtre.

En closed-loop, les actions des rules sont préparées dans les devices au démarrage
(paramètres figés), et les stimulations restent en pause jusqu'à "Play/pause stimulations".
"""
import tkinter as tk
from tkinter import filedialog, messagebox

from gui.widgets import Popup


class RecordingDialog(Popup):
    lastFolder = ""                    # retenu d'une ouverture à l'autre
    closedLoop = False
    windowTitle = "Baseline recording"

    def __init__(self, app):
        super().__init__(app, self.windowTitle)

        where = tk.LabelFrame(self, text="Where")
        where.pack(fill=tk.X, padx=10, pady=6)
        self.folder = tk.StringVar(value=RecordingDialog.lastFolder)
        tk.Entry(where, textvariable=self.folder, width=45).grid(row=0, column=0, padx=4, pady=4)
        tk.Button(where, text="Choose…", command=self.chooseFolder).grid(row=0, column=1, padx=4)
        tk.Label(where, text="Name:").grid(row=1, column=0, sticky="w", padx=4)
        animal = app.state.currentAnimal()
        self.name = tk.StringVar(value=animal.id if animal else "rec")
        tk.Entry(where, textvariable=self.name, width=20).grid(row=1, column=0, padx=(50, 0), sticky="w")
        self.preview = tk.Label(where, text="", fg="gray")
        self.preview.grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(0, 4))
        self.name.trace_add("write", lambda *_: self._updatePreview())

        duration = tk.LabelFrame(self, text="Duration")
        duration.pack(fill=tk.X, padx=10, pady=6)
        self.indefinite = tk.BooleanVar(value=True)
        tk.Radiobutton(duration, text="Until I press Stop", variable=self.indefinite, value=True
                       ).grid(row=0, column=0, sticky="w")
        tk.Radiobutton(duration, text="Fixed (s):", variable=self.indefinite, value=False
                       ).grid(row=1, column=0, sticky="w")
        self.seconds = tk.Entry(duration, width=8)
        self.seconds.insert(0, "600")
        self.seconds.grid(row=1, column=1, sticky="w")

        self.status = tk.Label(self, text="", justify=tk.LEFT, font=("TkFixedFont", 10))
        self.status.pack(anchor="w", padx=10, pady=6)

        buttons = tk.Frame(self)
        buttons.pack(pady=8)
        self.startButton = tk.Button(buttons, text="Start recording", width=16, command=self.start)
        self.startButton.pack(side=tk.LEFT, padx=4)
        self.stopButton = tk.Button(buttons, text="Stop recording", width=16, command=app.recording.stop)
        self.stopButton.pack(side=tk.LEFT, padx=4)
        tk.Button(buttons, text="Close", command=self.close).pack(side=tk.LEFT, padx=4)

        self.listen("recording_started", lambda info: self._refreshButtons())
        self.listen("recording_stats", self._onStats)
        self.listen("recording_stopped", self._onStopped)
        self._updatePreview()
        self._refreshButtons()
        if app.recording.isRecording:
            self.status.configure(text=f"Recording in\n{app.recording.folder}")
        elif not self.folder.get():
            self.after(100, self.chooseFolder)          # première fois : demander le dossier

    def chooseFolder(self):
        folder = filedialog.askdirectory(parent=self, title="Where to save the recordings?")
        if folder:
            self.folder.set(folder)
            RecordingDialog.lastFolder = folder

    def start(self):
        if not self.folder.get():
            self.chooseFolder()
            if not self.folder.get():
                return
        durationS = None
        if not self.indefinite.get():
            try:
                durationS = float(self.seconds.get())
                assert durationS > 0
            except (ValueError, AssertionError):
                messagebox.showerror("Duration", "Enter a positive number of seconds.", parent=self)
                return
        if self.app.state.currentAnimal() is None and not messagebox.askyesno(
                "No animal", "No animal is selected. Record anyway?", parent=self):
            return
        if self.closedLoop and self.app.closedLoopEditorsOpen():
            messagebox.showinfo("Recording", "Close Select areas and Setup rules first: they are locked "
                                             "during a closed-loop recording.", parent=self)
            return
        try:
            folder = self.app.recording.start(self.folder.get(), self.name.get(), durationS, self.closedLoop)
        except Exception as error:
            messagebox.showerror("Recording", str(error), parent=self)
            return
        RecordingDialog.lastFolder = self.folder.get()
        self.status.configure(text=f"Starting…\n{folder}")
        self.startButton.configure(state=tk.DISABLED)

    def _onStats(self, stats):
        self.status.configure(text=(
            f"RECORDING   {_hms(stats['elapsed_s'])}\n"
            f"Frames written : {stats['frames_written']}\n"
            f"Frames dropped : {stats['frames_dropped']}\n"
            f"{self.app.recording.folder}"))

    def _onStopped(self, summary):
        self._refreshButtons()
        self.status.configure(text=(
            f"Stopped ({summary['stop_reason']})   {_hms(summary['duration_s'])}\n"
            f"Frames written : {summary['frames_written']}\n"
            f"Frames dropped : {summary['frames_dropped']}\n"
            f"{self.app.recording.folder}"))
        self._updatePreview()

    def _refreshButtons(self):
        recording = self.app.recording.isRecording
        self.startButton.configure(state=tk.DISABLED if recording else tk.NORMAL)
        self.stopButton.configure(state=tk.NORMAL if recording else tk.DISABLED)

    def _updatePreview(self):
        self.preview.configure(text=f"Folder created: {self.name.get() or 'rec'}_session_DD-MM-YYYY_hh-mm-ss")


def _hms(seconds: float) -> str:
    seconds = int(seconds or 0)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


class ClosedLoopRecordingDialog(RecordingDialog):
    closedLoop = True
    windowTitle = "Closed-loop recording (stimulations paused until Play)"
