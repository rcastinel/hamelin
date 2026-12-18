"""Réglages globaux de l'application (un seul endroit à modifier)."""

# --- Mémoire partagée -------------------------------------------------------
# Nombre d'images gardées dans le ring buffer. C'est la marge du recorder :
# à 30 fps, 32 slots = ~1 s de retard toléré avant de perdre des images.
# Mémoire utilisée : RING_SLOTS x largeur x hauteur x 3 octets (1080p -> ~200 Mo).
RING_SLOTS = 32

# --- Caméra -----------------------------------------------------------------
CAMERA_SCAN_MAX_INDEX = 6          # indices testés quand on ne peut pas lister les caméras
DEFAULT_FOURCC = "MJPG"            # nécessaire sur les ELP pour les hautes résolutions
STATS_PERIOD_S = 0.5               # fréquence des mesures (fps, taille, niveau moyen)
COMMON_RESOLUTIONS = ["640x480", "800x600", "1280x720", "1280x1024",
                      "1920x1080", "2048x1536", "2592x1944"]

# --- Enregistrement ---------------------------------------------------------
VIDEO_FOURCC = "MJPG"              # rapide à encoder ; "FFV1" pour du sans perte (fichiers énormes)
VIDEO_EXTENSION = ".avi"

# --- Interface --------------------------------------------------------------
DISPLAY_PERIOD_MS = 15             # rafraîchissement de l'affichage
VIDEO_VIEW_SIZE = (800, 600)       # taille maximale du panneau vidéo (4:3), réduite si l'écran est petit
BAND_HEIGHT = 170                  # bandeau de courbes sous les panneaux
WINDOW_MARGIN = 140                # barre de titre, barre des tâches... (pour calculer la place)
SIGNAL_WINDOW_S = 30               # durée affichée dans le bandeau
BAND_REDRAW_MS = 60

# Couleurs proposées pour les zones, dans l'ordre (hex RGB)
AREA_COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4",
               "#42d4f4", "#f032e6", "#bfef45", "#ffe119", "#469990"]

# --- Priorité des process (Windows : classes de priorité ; ailleurs : nice) ------------
# "high" | "normal" | "low". Sous Windows, un process lancé par un parent "low" hériterait
# de "low" : chaque process fixe donc sa priorité lui-même au démarrage.
PROCESS_PRIORITY = {
    "gui": "low",
    "acquisition": "high",
    "closed_loop": "high",
    "devices": "normal",
    "recorder": "normal",
    "latency_test": "normal",
}
