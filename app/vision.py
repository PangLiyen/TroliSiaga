"""AI-1: deep-learning OCR (RapidOCR, on this server), plus the ArUco location marker.

Photos are handled in memory and never written to disk.
"""
import threading
from functools import lru_cache

import cv2
import numpy as np

from .config import Config
from .matching import Line

_lock = threading.Lock()
MAX_SIDE = 2000


@lru_cache
def _engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def decode(data: bytes) -> np.ndarray:
    try:
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        image = None
    if image is None:
        raise ValueError("not a readable photo (use JPEG or PNG)")
    # The OCR works at this size anyway; shrinking first saves much memory.
    scale = MAX_SIDE / max(image.shape[:2])
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return image


def read_lines(image: np.ndarray) -> list[Line]:
    with _lock:
        result, _ = _engine()(image)
    lines = []
    for box, text, _score in result or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        lines.append(Line(text, min(xs), min(ys), max(xs), max(ys)))
    return lines


def _detect(image: np.ndarray):
    detector = cv2.aruco.ArucoDetector(
        cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50))
    corners, ids, _ = detector.detectMarkers(image)
    return corners, ids


def upright(image: np.ndarray) -> np.ndarray:
    """Turn a sideways or upside-down photo, using the marker as "up"."""
    corners, _ = _detect(image)
    if not len(corners):  # "no ids" may be None or empty, depending on the OpenCV version
        return image
    top_left, top_right = corners[0][0][0], corners[0][0][1]
    dx, dy = top_right - top_left
    quarter = round(float(np.degrees(np.arctan2(dy, dx))) / 90) % 4
    if not quarter:
        return image
    return cv2.rotate(image, {1: cv2.ROTATE_90_COUNTERCLOCKWISE, 2: cv2.ROTATE_180,
                              3: cv2.ROTATE_90_CLOCKWISE}[quarter])


def marker_places(image: np.ndarray, cfg: Config) -> list[tuple[str, str]]:
    _, ids = _detect(image)
    found = set() if ids is None else {int(i) for i in ids.flatten()}
    return [(location, drawer)
            for location, place in cfg.locations.items()
            for drawer, info in place["drawers"].items() if info["marker"] in found]
