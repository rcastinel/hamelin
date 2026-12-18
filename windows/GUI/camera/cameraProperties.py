"""Réglages UVC exposés par OpenCV.

Toutes les caméras ne les supportent pas. Une propriété dont get() renvoie -1
est considérée comme non supportée : sur l'ELP, écrire dans ces propriétés-là
a déjà fait planter le flux (WHITE_BALANCE_RED_V) ou bloqué le driver (FOCUS).
"""
import cv2

IMAGE_PROPERTIES = {
    "AUTO_EXPOSURE": cv2.CAP_PROP_AUTO_EXPOSURE,
    "EXPOSURE": cv2.CAP_PROP_EXPOSURE,
    "GAIN": cv2.CAP_PROP_GAIN,
    "BRIGHTNESS": cv2.CAP_PROP_BRIGHTNESS,
    "CONTRAST": cv2.CAP_PROP_CONTRAST,
    "SATURATION": cv2.CAP_PROP_SATURATION,
    "HUE": cv2.CAP_PROP_HUE,
    "SHARPNESS": cv2.CAP_PROP_SHARPNESS,
    "GAMMA": cv2.CAP_PROP_GAMMA,
    "AUTO_WB": cv2.CAP_PROP_AUTO_WB,
    "WB_TEMPERATURE": cv2.CAP_PROP_WB_TEMPERATURE,
    "BACKLIGHT": cv2.CAP_PROP_BACKLIGHT,
    "AUTOFOCUS": cv2.CAP_PROP_AUTOFOCUS,
    "FOCUS": cv2.CAP_PROP_FOCUS,
    "ZOOM": cv2.CAP_PROP_ZOOM,
    "PAN": cv2.CAP_PROP_PAN,
    "TILT": cv2.CAP_PROP_TILT,
    "IRIS": cv2.CAP_PROP_IRIS,
}

# Toujours affichées, même si get() ne les relit pas : indispensables, et sans risque
# connu sur l'ELP. On vérifie leur effet avec les mesures (fps, niveau moyen).
ALWAYS_SHOWN = {"AUTO_EXPOSURE", "EXPOSURE"}

# Aide affichée à côté du réglage
HINTS = {
    "AUTO_EXPOSURE": "DirectShow : 0.25 = manuel, 0.75 = auto",
    "EXPOSURE": "DirectShow : log2(s), ex. -6 = 1/64 s. Limite le fps !",
    "GAIN": "plus de gain = plus clair mais plus de bruit",
}


def fourccToString(value: float) -> str:
    code = int(value)
    return "".join(chr((code >> (8 * i)) & 0xFF) for i in range(4)).strip("\x00")
