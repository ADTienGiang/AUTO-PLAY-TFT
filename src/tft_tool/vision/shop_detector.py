from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import cv2
import numpy as np

from ..assets import AssetRepository, ChampionInfo, imread_unicode
from ..config import canonical_champ_key

# Baseline 1920x1080 shop ROI dimensions from bot_config.json
BASELINE_SHOP_W = 1038.0
BASELINE_SHOP_H = 203.0
NUM_SHOP_SLOTS = 5


@dataclass(frozen=True)
class ShopSlotMatch:
    slot_idx: int          # 0..4
    champ_key: str
    display_name: str
    cost: int
    score: float
    click_x: int           # Absolute screen X
    click_y: int           # Absolute screen Y
    bbox: tuple[int, int, int, int]  # Absolute (x, y, w, h)


class ShopDetector:
    """Fast OpenCV normalized cross-correlation shop detector for the 5 TFT shop cards."""

    def __init__(self, assets: AssetRepository) -> None:
        self.assets = assets
        self._base_templates: dict[str, tuple[ChampionInfo, np.ndarray]] = {}
        self._scaled_cache: dict[tuple[str, int, int], np.ndarray] = {}
        self.reload_templates()

    def reload_templates(self) -> int:
        self._base_templates.clear()
        self._scaled_cache.clear()
        for key, champ in self.assets.champions.items():
            if not champ.template_path or not champ.template_path.exists():
                continue
            img = imread_unicode(champ.template_path, cv2.IMREAD_COLOR)
            if img is None or img.size == 0:
                continue
            self._base_templates[key] = (champ, img)
        return len(self._base_templates)

    def _get_template(self, key: str, scale_x: float, scale_y: float) -> np.ndarray | None:
        entry = self._base_templates.get(key)
        if entry is None:
            return None
        _, base_img = entry
        if abs(scale_x - 1.0) < 0.03 and abs(scale_y - 1.0) < 0.03:
            return base_img
        th, tw = base_img.shape[:2]
        nw = max(12, round(tw * scale_x))
        nh = max(12, round(th * scale_y))
        cache_key = (key, nw, nh)
        cached = self._scaled_cache.get(cache_key)
        if cached is not None:
            return cached
        interp = cv2.INTER_AREA if (nw < tw or nh < th) else cv2.INTER_LINEAR
        resized = cv2.resize(base_img, (nw, nh), interpolation=interp)
        if len(self._scaled_cache) > 600:
            self._scaled_cache.clear()
        self._scaled_cache[cache_key] = resized
        return resized

    def detect_shop(
        self,
        shop_bgr: np.ndarray,
        roi_origin: tuple[int, int],
        threshold: float = 0.78,
        target_keys: Iterable[str] | None = None,
    ) -> list[ShopSlotMatch]:
        """Detect champions inside the 5 TFT shop slots.

        If ``target_keys`` is provided, only those templates are evaluated (much faster for Auto-Buy).
        Otherwise all loaded champion templates are evaluated (for full shop preview / scouting).
        """
        if shop_bgr is None or shop_bgr.size == 0 or shop_bgr.ndim != 3:
            return []

        roi_h, roi_w = shop_bgr.shape[:2]
        if roi_w < 100 or roi_h < 40:
            return []

        ox, oy = int(roi_origin[0]), int(roi_origin[1])
        scale_x = roi_w / BASELINE_SHOP_W
        scale_y = roi_h / BASELINE_SHOP_H

        if target_keys is not None:
            candidate_keys = [
                k for k in (canonical_champ_key(x) for x in target_keys)
                if k in self._base_templates
            ]
        else:
            candidate_keys = list(self._base_templates.keys())

        if not candidate_keys:
            return []

        slot_w = roi_w / float(NUM_SHOP_SLOTS)
        margin = int(slot_w * 0.08)
        results: list[ShopSlotMatch] = []

        for slot_idx in range(NUM_SHOP_SLOTS):
            sx0 = max(0, int(round(slot_idx * slot_w)) - margin)
            sx1 = min(roi_w, int(round((slot_idx + 1) * slot_w)) + margin)
            slot_img = shop_bgr[:, sx0:sx1]
            sh, sw = slot_img.shape[:2]

            best_score = -1.0
            best_match: ShopSlotMatch | None = None

            for key in candidate_keys:
                tpl = self._get_template(key, scale_x, scale_y)
                if tpl is None:
                    continue
                th, tw = tpl.shape[:2]
                if th > sh or tw > sw:
                    continue
                res = cv2.matchTemplate(slot_img, tpl, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                if max_val >= threshold and max_val > best_score:
                    champ = self._base_templates[key][0]
                    mx, my = int(max_loc[0]), int(max_loc[1])
                    abs_x = ox + sx0 + mx
                    abs_y = oy + my
                    # Check that match center belongs primarily to this slot
                    center_rel_x = sx0 + mx + tw * 0.5
                    assigned_slot = min(NUM_SHOP_SLOTS - 1, max(0, int(center_rel_x / slot_w)))
                    if assigned_slot != slot_idx:
                        continue
                    best_score = float(max_val)
                    best_match = ShopSlotMatch(
                        slot_idx=slot_idx,
                        champ_key=champ.key,
                        display_name=champ.display_name,
                        cost=champ.cost,
                        score=best_score,
                        click_x=int(abs_x + tw // 2),
                        click_y=int(abs_y + th // 2),
                        bbox=(abs_x, abs_y, tw, th),
                    )

            if best_match is not None:
                results.append(best_match)

        return results
