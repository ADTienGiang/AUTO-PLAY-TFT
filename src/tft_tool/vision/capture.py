from __future__ import annotations

import threading
from dataclasses import dataclass

import cv2
import mss
import numpy as np


@dataclass(frozen=True)
class MonitorGeometry:
    left: int
    top: int
    width: int
    height: int


class ScreenCapture:
    """Thread-safe fast screen grabber backed by mss (returns OpenCV BGR arrays)."""

    def __init__(self) -> None:
        self._local = threading.local()

    def _get_sct(self) -> mss.mss:
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._local.sct = sct
        return sct

    def primary_monitor(self) -> MonitorGeometry:
        sct = self._get_sct()
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        return MonitorGeometry(
            left=int(mon["left"]),
            top=int(mon["top"]),
            width=int(mon["width"]),
            height=int(mon["height"]),
        )

    def virtual_screen(self) -> MonitorGeometry:
        sct = self._get_sct()
        mon = sct.monitors[0]
        return MonitorGeometry(
            left=int(mon["left"]),
            top=int(mon["top"]),
            width=int(mon["width"]),
            height=int(mon["height"]),
        )

    def grab_roi(self, x: int, y: int, w: int, h: int) -> np.ndarray | None:
        """Capture a screen rectangle and return a contiguous BGR numpy array."""
        if w <= 0 or h <= 0:
            return None
        sct = self._get_sct()
        region = {"left": int(x), "top": int(y), "width": int(w), "height": int(h)}
        try:
            raw = sct.grab(region)
        except Exception:
            return None
        bgra = np.asarray(raw, dtype=np.uint8)
        if bgra.size == 0 or bgra.ndim != 3:
            return None
        return cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)

    def grab_primary(self) -> tuple[np.ndarray | None, MonitorGeometry]:
        mon = self.primary_monitor()
        img = self.grab_roi(mon.left, mon.top, mon.width, mon.height)
        return img, mon

    def close(self) -> None:
        sct = getattr(self._local, "sct", None)
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass
            self._local.sct = None
