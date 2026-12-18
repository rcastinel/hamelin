"""Petit système d'abonnement : les pop-ups écoutent les événements qui les concernent
(ex. "camera_stats") sans que le reste du code ait besoin de les connaître."""
from collections import defaultdict


class EventBus:
    def __init__(self):
        self._listeners = defaultdict(list)

    def subscribe(self, kind: str, callback):
        """Abonne callback(payload). Renvoie une fonction de désabonnement."""
        self._listeners[kind].append(callback)
        return lambda: self._listeners[kind].remove(callback)

    def publish(self, kind: str, payload=None) -> None:
        for callback in list(self._listeners[kind]):
            callback(payload)
