"""Stimulateur simulé : pour tester les rules et l'interface sans matériel.

L'action "pulse" passe l'état à 1 pendant duration_ms, ou jusqu'au stop si duration_ms = 0
(à utiliser pour une stimulation maintenue).
"""
import math
import time

from devices.driverApi import Action, DeviceDriver, Param


class Driver(DeviceDriver):
    name = "Fake stimulator"
    actions = {
        "pulse": Action("Pulse", params={"duration_ms": Param(100, min=0, max=10000, unit="ms, 0 = until stop")},
                        states={0: "off", 1: "on"}, holdable=True),
    }

    def __init__(self):
        self.durations = {}           # clé -> durée (s), inf = jusqu'au stop
        self.onUntil = {}             # clé -> fin de l'impulsion (perf_counter)

    def reset(self):
        self.stopAll()
        self.durations.clear()

    def prepare(self, key, action, params):
        self.durations[key] = params["duration_ms"] / 1000 or math.inf

    def fire(self, key):
        self.onUntil[key] = time.perf_counter() + self.durations[key]

    def stop(self, key):
        self.onUntil[key] = 0.0

    def stopAll(self):
        for key in self.onUntil:
            self.onUntil[key] = 0.0

    def readState(self, key):
        return 1.0 if time.perf_counter() < self.onUntil.get(key, 0.0) else 0.0

    def test_ping(self) -> dict:
        times = []
        for _ in range(100):
            t0 = time.perf_counter_ns()
            self.readState("ping")
            times.append((time.perf_counter_ns() - t0) / 1e6)
        ordered = sorted(times)
        return {"calls": len(times), "median_ms": round(ordered[len(times) // 2], 4),
                "max_ms": round(ordered[-1], 4), "times_ms": times}
