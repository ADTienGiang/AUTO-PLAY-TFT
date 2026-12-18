from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from ..assets import AssetRepository, imread_unicode

BASELINE_GOLD_H = 34.0


@dataclass(frozen=True)
class DigitDetection:
    digit: int
    score: float
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class GoldReadResult:
    gold: int | None
    confidence: float
    detections: list[DigitDetection] = field(default_factory=list)


class GoldReader:
    """Template-based digit OCR using data/digit_templates/0..9.png."""

    def __init__(self, assets: AssetRepository) -> None:
        self.assets = assets
        self._templates_gray: dict[int, np.ndarray] = {}
        self._templates_bgr: dict[int, np.ndarray] = {}
        self.reload_templates()

    def reload_templates(self) -> int:
        self._templates_gray.clear()
        self._templates_bgr.clear()
        for digit, path in self.assets.digit_templates.items():
            img = imread_unicode(path, cv2.IMREAD_COLOR)
            if img is None or img.size == 0:
                continue
            self._templates_bgr[digit] = img
            self._templates_gray[digit] = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return len(self._templates_gray)

    def read_gold(self, roi_bgr: np.ndarray, threshold: float = 0.70) -> GoldReadResult:
        """Read an integer gold value (0..999) from a cropped gold ROI image."""
        if roi_bgr is None or roi_bgr.size == 0 or not self._templates_gray:
            return GoldReadResult(gold=None, confidence=0.0)

        rh, rw = roi_bgr.shape[:2]
        if rh < 10 or rw < 10:
            return GoldReadResult(gold=None, confidence=0.0)

        roi_gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
        base_scale = rh / BASELINE_GOLD_H
        scales = [base_scale] if abs(base_scale - 1.0) < 0.08 else [base_scale * 0.92, base_scale, base_scale * 1.08]
        # Also include 1.0 if ROI height was slightly padded by user during F8 drag
        if all(abs(s - 1.0) > 0.06 for s in scales):
            scales.append(1.0)

        best_result = GoldReadResult(gold=None, confidence=0.0)
        for scale in scales:
            cand = self._match_at_scale(roi_gray, scale, threshold)
            if cand.gold is not None and (
                best_result.gold is None or cand.confidence > best_result.confidence
            ):
                best_result = cand
        return best_result

    def _match_at_scale(
        self, roi_gray: np.ndarray, scale: float, threshold: float
    ) -> GoldReadResult:
        rh, rw = roi_gray.shape[:2]
        raw_hits: list[DigitDetection] = []

        for digit, tpl in self._templates_gray.items():
            th, tw = tpl.shape[:2]
            if abs(scale - 1.0) > 0.03:
                nw = max(6, round(tw * scale))
                nh = max(8, round(th * scale))
                interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
                scaled = cv2.resize(tpl, (nw, nh), interpolation=interp)
            else:
                scaled = tpl
                nh, nw = th, tw

            if nh > rh or nw > rw:
                continue

            res = cv2.matchTemplate(roi_gray, scaled, cv2.TM_CCOEFF_NORMED)
            ys, xs = np.where(res >= threshold)
            for y, x in zip(ys.tolist(), xs.tolist()):
                raw_hits.append(
                    DigitDetection(
                        digit=digit,
                        score=float(res[y, x]),
                        x=int(x),
                        y=int(y),
                        w=nw,
                        h=nh,
                    )
                )

        if not raw_hits:
            return GoldReadResult(gold=None, confidence=0.0)

        # Greedy 1D horizontal NMS sorted by confidence descending
        raw_hits.sort(key=lambda d: d.score, reverse=True)
        kept: list[DigitDetection] = []
        for det in raw_hits:
            cx = det.x + det.w * 0.5
            overlap = False
            for k in kept:
                kcx = k.x + k.w * 0.5
                min_dist = 0.52 * min(det.w, k.w)
                if abs(cx - kcx) < min_dist:
                    overlap = True
                    break
            if not overlap:
                kept.append(det)
            if len(kept) >= 3:
                # TFT gold is 0..999 (at most 3 digits)
                pass

        kept.sort(key=lambda d: d.x)
        # Filter extreme vertical outliers if any
        if len(kept) > 1:
            med_y = float(np.median([d.y for d in kept]))
            kept = [d for d in kept if abs(d.y - med_y) <= max(8.0, d.h * 0.55)]

        if not kept or len(kept) > 3:
            if len(kept) > 3:
                kept = sorted(kept, key=lambda d: d.score, reverse=True)[:3]
                kept.sort(key=lambda d: d.x)
            else:
                return GoldReadResult(gold=None, confidence=0.0)

        digits_str = "".join(str(d.digit) for d in kept)
        try:
            gold_val = int(digits_str)
        except ValueError:
            return GoldReadResult(gold=None, confidence=0.0)

        avg_conf = sum(d.score for d in kept) / len(kept)
        return GoldReadResult(gold=gold_val, confidence=avg_conf, detections=kept)
