"""Ring buffer d'images en mémoire partagée (un écrivain, plusieurs lecteurs).

Les images ne passent jamais par une Queue (pickle + copie de plusieurs Mo) :
elles vivent ici, et seuls des numéros d'image (fid) circulent entre process.

Layout du bloc : [latest | seq | frame | request | published] (n valeurs int64 chacun, sauf latest),
puis les n images. Les trois instants de chaque image (perf_counter_ns) :
  frame      l'image est disponible dans le process caméra (après retrieve) : l'instant de référence
  request    le process caméra a commencé à attendre cette image ; si frame - request est
             presque nul, l'image attendait déjà (la boucle caméra était en retard)
  published  image copiée dans le ring, juste avant de la rendre visible aux lecteurs
- seq[s] == -1  : slot en cours d'écriture
- seq[s] == fid : slot valide, contient l'image numéro fid
Un lecteur vérifie seq avant ET après sa copie : si l'image a été réécrite
pendant la lecture, il le voit et la lecture renvoie None (jamais d'image déchirée).
"""
import sys
import time
from multiprocessing import shared_memory
from typing import NamedTuple

import numpy as np

N_TIMES = 3          # frame, request, published


class FrameInfo(NamedTuple):
    fid: int
    frame_ns: int
    request_ns: int
    published_ns: int


class FrameRing:
    def __init__(self, shm: shared_memory.SharedMemory, shape: tuple, nSlots: int):
        self.shm, self.shape, self.nSlots = shm, tuple(shape), nSlots
        self._meta = np.ndarray((1 + (1 + N_TIMES) * nSlots,), np.int64, shm.buf, 0)
        self._latest = self._meta[0:1]
        self._seq = self._meta[1:1 + nSlots]
        self._times = self._meta[1 + nSlots:].reshape(nSlots, N_TIMES)
        self._images = np.ndarray((nSlots, *self.shape), np.uint8, shm.buf, _imagesOffset(nSlots))

    # --- création / ouverture -------------------------------------------------
    @classmethod
    def create(cls, shape: tuple, nSlots: int) -> "FrameRing":
        size = _imagesOffset(nSlots) + nSlots * int(np.prod(shape))
        ring = cls(shared_memory.SharedMemory(create=True, size=size), shape, nSlots)
        ring._meta[:] = -1
        return ring

    @classmethod
    def attach(cls, spec: dict) -> "FrameRing":
        """Ouvre un ring créé par un autre process, à partir de spec() (lève FileNotFoundError)."""
        return cls(_openExisting(spec["name"]), spec["shape"], spec["nSlots"])

    def spec(self) -> dict:
        """Description picklable, à envoyer aux autres process."""
        return {"name": self.shm.name, "shape": self.shape, "nSlots": self.nSlots}

    # --- écriture (process d'acquisition uniquement) --------------------------
    def write(self, frame: np.ndarray, fid: int, frameNs: int, requestNs: int | None = None) -> int:
        """Écrit l'image et renvoie l'instant de publication (perf_counter_ns)."""
        s = fid % self.nSlots
        self._seq[s] = -1                    # 1. slot invalidé
        np.copyto(self._images[s], frame)    # 2. image
        publishedNs = time.perf_counter_ns()
        self._times[s] = (frameNs, frameNs if requestNs is None else requestNs, publishedNs)   # 3. instants
        self._seq[s] = fid                   # 4. slot validé
        self._latest[0] = fid                # 5. publication
        return publishedNs

    # --- lecture ---------------------------------------------------------------
    def latestFid(self) -> int:
        return int(self._latest[0])

    def read(self, out: np.ndarray, fid: int | None = None) -> FrameInfo | None:
        """Copie l'image `fid` (par défaut la plus récente) dans `out`.
        Renvoie FrameInfo (fid, frame_ns, request_ns, published_ns), ou None si absente ou écrasée."""
        if fid is None:
            fid = self.latestFid()
        if fid < 0:
            return None
        s = fid % self.nSlots
        if self._seq[s] != fid:
            return None
        frameNs, requestNs, publishedNs = (int(t) for t in self._times[s])
        np.copyto(out, self._images[s])
        if self._seq[s] != fid:              # réécrite pendant la copie
            return None
        return FrameInfo(fid, frameNs, requestNs, publishedNs)

    def newFrameBuffer(self) -> np.ndarray:
        return np.empty(self.shape, np.uint8)

    def close(self, unlink: bool = False) -> None:
        del self._latest, self._seq, self._times, self._meta, self._images
        self.shm.close()
        if unlink:
            self.shm.unlink()


def _imagesOffset(nSlots: int) -> int:
    headerBytes = 8 * (1 + (1 + N_TIMES) * nSlots)
    return (headerBytes + 63) // 64 * 64     # images alignées sur 64 octets


def _openExisting(name: str) -> shared_memory.SharedMemory:
    # Seul le créateur doit libérer la mémoire (track=False, Python >= 3.13).
    # En 3.12, tous nos process partagent le même resource tracker : rien à faire.
    if sys.version_info >= (3, 13):
        return shared_memory.SharedMemory(name=name, track=False)
    return shared_memory.SharedMemory(name=name)
