"""Géométrie des zones : contournement automatique (zones sans chevauchement) et cercles.

Toutes les coordonnées sont en pixels de l'image brute, sauf mention contraire.

Contournement : quand un nouveau trait A->B traverse une zone existante, les morceaux
du trait qui sont DANS la zone sont remplacés par le chemin le plus court le long de
son bord. Les deux zones partagent alors une frontière (points mitoyens).
"""
import cv2
import numpy as np

from calibration.arena import distortPoints, undistortPoints

INSIDE_TOLERANCE_PX = 0.5      # un point sur le bord (à 0.5 px près) n'est pas "dedans"
CIRCLE_SEGMENTS = 72           # nombre de côtés du polygone qui représente un cercle


# ============================================================ contournement

def constrainPoint(previous, point, polygons) -> list:
    """Points à ajouter quand on clique `point` après `previous`, sans entrer dans `polygons`.

    - Un clic à l'intérieur d'une zone est ramené sur son bord.
    - Si le trait previous -> point traverse une zone, on ajoute les points du contour.
    Renvoie la liste des points à ajouter (le dernier est le point cliqué, éventuellement déplacé).
    """
    point = np.asarray(point, float)
    for polygon in polygons:
        if _isInside(point, polygon):
            point = _nearestOnBoundary(point, polygon)[0]
    if previous is None:
        return [(float(point[0]), float(point[1]))]
    path = [np.asarray(previous, float), point]
    for polygon in polygons:
        rerouted = [path[0]]
        for a, b in zip(path[:-1], path[1:]):
            rerouted += _routeSegment(a, b, polygon)
        path = rerouted
    points = [path[0]]
    for p in path[1:]:                       # retire les doublons (trait qui passe par un sommet)
        if np.linalg.norm(p - points[-1]) > 0.01:
            points.append(p)
    return [(float(x), float(y)) for x, y in points[1:]]


def _routeSegment(a, b, polygon) -> list:
    """Points qui suivent a (exclu) jusqu'à b (inclus) en contournant `polygon`."""
    polygon = np.asarray(polygon, float)
    # Paramètres t (0 = a, 1 = b) où le trait croise le bord, avec l'endroit du bord touché
    crossings = {0.0: _boundaryLocation(a, polygon), 1.0: _boundaryLocation(b, polygon)}
    for t, location in _segmentCrossings(a, b, polygon):
        crossings[t] = location
    ts = sorted(crossings)
    out = []
    for t0, t1 in zip(ts[:-1], ts[1:]):
        middle = a + (t0 + t1) / 2 * (b - a)
        if t1 - t0 > 1e-9 and _isInside(middle, polygon):
            out += _walkBoundary(polygon, crossings[t0], crossings[t1], a + t0 * (b - a), a + t1 * (b - a))
        if t1 > 0:
            out.append(a + t1 * (b - a))
    return out


def _segmentCrossings(a, b, polygon):
    r = b - a
    n = len(polygon)
    for i in range(n):
        p, s = polygon[i], polygon[(i + 1) % n] - polygon[i]
        denominator = r[0] * s[1] - r[1] * s[0]
        if abs(denominator) < 1e-12:                      # parallèles
            continue
        q = p - a
        t = (q[0] * s[1] - q[1] * s[0]) / denominator
        u = (q[0] * r[1] - q[1] * r[0]) / denominator
        if 1e-9 < t < 1 - 1e-9 and -1e-9 <= u <= 1 + 1e-9:
            yield float(t), (i, min(max(u, 0.0), 1.0))


def _boundaryLocation(point, polygon):
    """(index du côté, position 0-1 sur ce côté) du point du bord le plus proche."""
    return _nearestOnBoundary(point, polygon)[1]


def _nearestOnBoundary(point, polygon):
    polygon = np.asarray(polygon, float)
    best = None
    for i in range(len(polygon)):
        p, q = polygon[i], polygon[(i + 1) % len(polygon)]
        edge = q - p
        u = float(np.clip(np.dot(point - p, edge) / max(np.dot(edge, edge), 1e-12), 0, 1))
        candidate = p + u * edge
        distance = np.linalg.norm(point - candidate)
        if best is None or distance < best[0]:
            best = (distance, candidate, (i, u))
    return best[1], best[2]


def _walkBoundary(polygon, start, end, startPoint, endPoint) -> list:
    """Sommets du bord entre deux points du bord, par le plus court des deux sens."""
    n = len(polygon)
    (i, ui), (j, uj) = start, end
    forward = []                                   # sens des index croissants
    if not (i == j and uj >= ui):
        k = i + 1
        while True:
            forward.append(polygon[k % n])
            if k % n == j:
                break
            k += 1
    backward = []                                  # sens des index décroissants
    if not (i == j and uj <= ui):
        k = i
        while True:
            backward.append(polygon[k % n])
            if k % n == (j + 1) % n:
                break
            k -= 1
    return min((forward, backward), key=lambda v: _pathLength([startPoint, *v, endPoint]))


def _pathLength(points) -> float:
    points = np.asarray(points, float)
    return float(np.sum(np.linalg.norm(np.diff(points, axis=0), axis=1)))


def _isInside(point, polygon) -> bool:
    if len(polygon) < 3:
        return False
    contour = np.asarray(polygon, np.float32).reshape(-1, 1, 2)
    return cv2.pointPolygonTest(contour, (float(point[0]), float(point[1])), True) > INSIDE_TOLERANCE_PX


def polygonsOverlap(a, b, imageSize) -> bool:
    """Vrai si deux zones se recouvrent (une frontière commune ne compte pas)."""
    if len(a) < 3 or len(b) < 3:
        return False
    width, height = imageSize
    masks = []
    for polygon in (a, b):
        mask = np.zeros((height, width), np.uint8)
        cv2.fillPoly(mask, [np.round(np.asarray(polygon)).astype(np.int32)], 255)
        masks.append(cv2.erode(mask, np.ones((3, 3), np.uint8), iterations=2))
    return cv2.countNonZero(cv2.bitwise_and(*masks)) > 0


# ============================================================ cercles
#
# Un cercle est défini par deux clics sur l'image brute : le centre et un point du bord.
# Sans correction, c'est un cercle dans l'image. Avec correction (calibration), on le
# construit là où il est vraiment rond, puis on le "redéforme" comme le fait l'objectif :
#   - au sol en cm si l'homographie de l'arène existe (vrai cercle au sol),
#   - sinon dans l'image corrigée de la distorsion (en px).

def circleSpace(corrected: bool, calibration: dict | None) -> str:
    if not corrected:
        return "raw_px"
    return "floor_cm" if "H" in calibration else "undistorted_px"


def circleGeometry(centerRaw, edgeRaw, corrected: bool, calibration: dict | None) -> dict:
    """Polygone (pixels bruts) + centre et rayon dans l'espace où le cercle est rond."""
    space = circleSpace(corrected, calibration)
    center, edge = _toSpace([centerRaw, edgeRaw], space, calibration)
    radius = float(np.linalg.norm(edge - center))
    angles = np.linspace(0, 2 * np.pi, CIRCLE_SEGMENTS, endpoint=False)
    ring = center + radius * np.column_stack([np.cos(angles), np.sin(angles)])
    points = _fromSpace(ring, space, calibration)
    return {"points": np.round(points, 1).tolist(), "center": center.tolist(), "radius": radius,
            "unit": "cm" if space == "floor_cm" else "px", "space": space}


def edgeForRadius(centerRaw, edgeRaw, radius: float, corrected: bool, calibration: dict | None) -> list:
    """Nouveau point du bord (pixels bruts) pour obtenir `radius` (dans l'unité du cercle)."""
    space = circleSpace(corrected, calibration)
    center, edge = _toSpace([centerRaw, edgeRaw], space, calibration)
    direction = edge - center
    length = np.linalg.norm(direction)
    direction = direction / length if length > 0 else np.array([1.0, 0.0])
    return _fromSpace([center + radius * direction], space, calibration)[0].tolist()


def _toSpace(rawPoints, space, calibration) -> np.ndarray:
    points = np.asarray(rawPoints, float).reshape(-1, 2)
    if space == "raw_px":
        return points
    points = undistortPoints(points, calibration)
    if space == "floor_cm":
        H = np.array(calibration["H"])
        points = cv2.perspectiveTransform(points.reshape(-1, 1, 2), H).reshape(-1, 2)
    return points


def _fromSpace(points, space, calibration) -> np.ndarray:
    points = np.asarray(points, float).reshape(-1, 2)
    if space == "raw_px":
        return points
    if space == "floor_cm":
        Hinv = np.linalg.inv(np.array(calibration["H"]))
        points = cv2.perspectiveTransform(points.reshape(-1, 1, 2), Hinv).reshape(-1, 2)
    return distortPoints(points, calibration)
