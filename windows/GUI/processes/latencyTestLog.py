"""Enregistrement des résultats bruts du test de latence caméra (case "Save test results").

    latency_test_DD-MM-YYYY_hh-mm-ss/
        test_settings.json, camera_settings.json   (écrits par la pop-up au lancement)
        pings.csv         un aller-retour série par ligne
        trials.csv        un essai par ligne : instants d'envoi, seuil, image détectée, latences
        led_samples.csv   CHAQUE image lue pendant le test : niveau de la zone LED et instant de l'image
        summary.json      statistiques et paramètres du test (écrit à la fin, même si arrêté)
        images/trial_003/frame_000123_t+012.3ms_detected.png   (case "Save images", voir ci-dessous)

Images : 3 par essai, l'image juste avant la détection (_before), celle de la détection
(_detected) et celle juste après (_after). Rien pour un essai où la LED n'est pas vue.
Images brutes, sans overlay, en PNG (sans perte). t = instant de l'image par rapport à l'envoi.
Elles sont écrites par un thread : le test continue de lire les images pendant l'écriture.
"""
import csv
import queue
import threading
from pathlib import Path

import cv2

from core.jsonStore import saveJson

PNG_COMPRESSION = 1                # rapide ; les PNG restent sans perte


class LatencyTestLog:
    def __init__(self, folder, saveImages: bool):
        self.folder = Path(folder)
        self.files = []
        self.pings = self._csv("pings.csv", ["index", "t_send_ns", "t_reply_ns", "rtt_ms"])
        self.trials = self._csv("trials.csv", [
            "trial", "t_off_ns", "t_send_ns", "t_ack_ns", "ack_rtt_ms", "baseline_n", "baseline_mean",
            "baseline_std", "threshold", "detected", "frame_id", "frame_ns", "send_to_frame_ms", "led_to_frame_ms"])
        self.samples = self._csv("led_samples.csv", ["trial", "phase", "frame_id", "frame_ns", "led_level"])
        self.images = _ImageWriter(self.folder / "images") if saveImages else None

    def _csv(self, name, header):
        f = open(self.folder / name, "w", newline="")
        self.files.append(f)
        writer = csv.writer(f)
        writer.writerow(header)
        return writer

    def ping(self, index, tSend, tReply):
        self.pings.writerow([index, tSend, tReply, f"{(tReply - tSend) / 1e6:.4f}"])

    def sample(self, trial, phase, s):
        self.samples.writerow([trial, phase, s.fid, s.ts, f"{s.value:.3f}"])

    def trial(self, row: dict):
        self.trials.writerow([row.get(k, "") for k in (
            "trial", "t_off_ns", "t_send_ns", "t_ack_ns", "ack_rtt_ms", "baseline_n", "baseline_mean",
            "baseline_std", "threshold", "detected", "frame_id", "frame_ns", "send_to_frame_ms", "led_to_frame_ms")])

    def trialImages(self, trial, images, tSend, detectedFid):
        if self.images is None:
            return
        for s in images:
            if s.frame is not None:
                tag = "detected" if s.fid == detectedFid else ("before" if s.fid < detectedFid else "after")
                self.images.put(trial, s, (s.ts - tSend) / 1e6, tag)

    def close(self, summary: dict):
        """Termine l'écriture des images, ferme les CSV et écrit summary.json."""
        if self.images is not None:
            self.images.close()
            summary["images_saved"] = self.images.count
        for f in self.files:
            f.close()
        saveJson(self.folder / "summary.json", summary)


class _ImageWriter:
    def __init__(self, folder: Path):
        self.folder, self.count = folder, 0
        self.queue = queue.Queue()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def put(self, trial, sample, tMs, tag):
        self.queue.put((trial, sample, tMs, tag))

    def _run(self):
        while (item := self.queue.get()) is not None:
            trial, s, tMs, tag = item
            folder = self.folder / f"trial_{trial:03d}"
            folder.mkdir(parents=True, exist_ok=True)
            name = f"frame_{s.fid:06d}_t{tMs:+07.1f}ms_{tag}.png"
            cv2.imwrite(str(folder / name), s.frame, [cv2.IMWRITE_PNG_COMPRESSION, PNG_COMPRESSION])
            self.count += 1

    def close(self):
        self.queue.put(None)
        self.thread.join()
