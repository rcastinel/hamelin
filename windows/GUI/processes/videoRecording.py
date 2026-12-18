"""Une session d'enregistrement : vidéo brute + timestamps de chaque image.

Lit le ring buffer image par image, dans l'ordre (pas de saut à la plus récente
comme l'affichage) : chaque image acquise est écrite, sans overlay. Si le disque
ne suit pas et qu'une image est écrasée avant d'être lue, elle est comptée
comme perdue et son numéro est noté.
"""
import csv
import json
import time
from pathlib import Path

import cv2

VIDEO_NAME = "video"
TIMESTAMPS_NAME = "timestamps.csv"
SUMMARY_NAME = "recording_summary.json"


class VideoRecording:
    def __init__(self, folder: Path, fps: float, durationS: float | None, fourcc: str, extension: str):
        self.folder = Path(folder)
        self.fps, self.durationS = fps, durationS
        self.fourcc, self.videoPath = fourcc, self.folder / f"{VIDEO_NAME}{extension}"
        self.writer = None
        self.csvFile = open(self.folder / TIMESTAMPS_NAME, "w", newline="")
        self.csv = csv.writer(self.csvFile)
        self.csv.writerow(["video_frame", "acquisition_frame_id", "frame_perf_counter_ns",
                           "time_from_start_s", "wall_clock_unix_ns", "request_ns", "published_ns"])
        # Référence pour convertir perf_counter (précis) en heure réelle
        self.clockRef = {"unix_ns": time.time_ns(), "perf_counter_ns": time.perf_counter_ns()}
        self.nextFid = None
        self.framesWritten, self.droppedIds = 0, []
        self.firstTs = self.lastTs = None
        self.finished, self.stopReason = False, None

    def startAt(self, fid: int) -> None:
        self.nextFid = fid

    def writeAvailableFrames(self, ring, buffer) -> bool:
        """Écrit toutes les images arrivées depuis le dernier appel. Renvoie True si au moins une."""
        progressed = False
        latest = ring.latestFid()
        while not self.finished and self.nextFid <= latest:
            # Images déjà écrasées dans le ring : perdues
            oldestAvailable = latest - ring.nSlots + 2
            if self.nextFid < oldestAvailable:
                self.droppedIds.extend(range(self.nextFid, oldestAvailable))
                self.nextFid = oldestAvailable
            result = ring.read(buffer, self.nextFid)
            if result is None:
                self.droppedIds.append(self.nextFid)
            else:
                self._write(buffer, result)
            self.nextFid += 1
            progressed = True
        return progressed

    def _write(self, frame, info):
        fid, timestampNs = info.fid, info.frame_ns
        if self.firstTs is None:
            self.firstTs = timestampNs
            self._openWriter(frame)
        if self.durationS is not None and (timestampNs - self.firstTs) / 1e9 >= self.durationS:
            self.finish("duration reached")
            return
        self.writer.write(frame)
        wallNs = self.clockRef["unix_ns"] + (timestampNs - self.clockRef["perf_counter_ns"])
        self.csv.writerow([self.framesWritten, fid, timestampNs,
                           f"{(timestampNs - self.firstTs) / 1e9:.6f}", wallNs, info.request_ns, info.published_ns])
        self.framesWritten += 1
        self.lastTs = timestampNs

    def _openWriter(self, frame):
        height, width = frame.shape[:2]
        isColor = frame.ndim == 3
        self.writer = cv2.VideoWriter(str(self.videoPath), cv2.VideoWriter_fourcc(*self.fourcc),
                                      self.fps, (width, height), isColor)
        if not self.writer.isOpened():
            raise OSError(f"Cannot open video writer ({self.fourcc}) for {self.videoPath}")

    def elapsedS(self) -> float:
        return 0.0 if self.lastTs is None else (self.lastTs - self.firstTs) / 1e9

    def finish(self, reason: str) -> None:
        if self.finished:
            return
        self.finished, self.stopReason = True, reason
        if self.writer is not None:
            self.writer.release()
        self.csvFile.close()
        with open(self.folder / SUMMARY_NAME, "w") as f:
            json.dump(self.summary(), f, indent=2)

    def summary(self) -> dict:
        elapsed = self.elapsedS()
        return {
            "video_file": self.videoPath.name,
            "timestamps_file": TIMESTAMPS_NAME,
            "stop_reason": self.stopReason,
            "frames_written": self.framesWritten,
            "frames_dropped": len(self.droppedIds),
            "dropped_acquisition_ids": self.droppedIds[:10000],
            "duration_s": elapsed,
            "requested_duration_s": self.durationS,
            "mean_fps_from_timestamps": (self.framesWritten - 1) / elapsed if elapsed > 0 else None,
            "video_container_fps": self.fps,
            "video_fourcc": self.fourcc,
            "clock_reference": self.clockRef,
        }
