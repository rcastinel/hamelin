"""Distorsion de l'objectif (K, D) à partir d'images de la mire."""
import cv2
import numpy as np

from calibration.targets import SUBPIX_CRITERIA

MIN_IMAGES = 8


def calibrateIntrinsics(detections: list, imageSize: tuple, fisheye: bool = False) -> dict:
    """detections = [(points 3D, points 2D), ...] ; imageSize = (largeur, hauteur).

    Renvoie un dict JSON-compatible : K, D, rms (px) et l'erreur de chaque image.
    """
    if len(detections) < MIN_IMAGES:
        raise ValueError(f"Only {len(detections)} usable images, at least {MIN_IMAGES} needed (~20-40 is better).")
    objectPoints = [d[0] for d in detections]
    imagePoints = [d[1] for d in detections]

    if fisheye:
        o = [p.reshape(-1, 1, 3).astype(np.float64) for p in objectPoints]
        i = [p.reshape(-1, 1, 2).astype(np.float64) for p in imagePoints]
        flags = cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC | cv2.fisheye.CALIB_FIX_SKEW
        rms, K, D, rvecs, tvecs = cv2.fisheye.calibrate(o, i, imageSize, np.zeros((3, 3)), np.zeros((4, 1)),
                                                        flags=flags, criteria=SUBPIX_CRITERIA)
    else:
        rms, K, D, rvecs, tvecs = cv2.calibrateCamera(objectPoints, imagePoints, imageSize, None, None)

    # Erreur par image : permet de repérer les images floues ou mal détectées
    errors = []
    for k in range(len(detections)):
        if fisheye:
            projected, _ = cv2.fisheye.projectPoints(objectPoints[k].reshape(-1, 1, 3).astype(np.float64),
                                                     rvecs[k], tvecs[k], K, D)
        else:
            projected, _ = cv2.projectPoints(objectPoints[k], rvecs[k], tvecs[k], K, D)
        diff = projected.reshape(-1, 2) - imagePoints[k].reshape(-1, 2)
        errors.append(float(np.sqrt(np.mean(np.sum(diff ** 2, axis=1)))))

    return {"image_size": list(imageSize), "fisheye": fisheye, "K": K.tolist(), "D": D.ravel().tolist(),
            "rms_px": float(rms), "per_image_error_px": errors, "n_images": len(detections)}


def undistortImage(image, calibration: dict):
    K, D = np.array(calibration["K"]), np.array(calibration["D"])
    if calibration["fisheye"]:
        return cv2.fisheye.undistortImage(image, K, D, Knew=K)
    return cv2.undistort(image, K, D, None, K)
