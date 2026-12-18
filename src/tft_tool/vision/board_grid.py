from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class HexBoardGrid:
    """TFT 4-row x 7-column staggered hex board coordinate model.

    Row 0 is front-line (closest to opponent), Row 3 is back-line.
    Odd rows (1, 3) are offset horizontally by +0.5 * hex_w (standard TFT hex layout).
    """

    start_x: int = 500
    start_y: int = 450
    hex_w: int = 135
    hex_h: int = 110
    rows: int = 4
    cols: int = 7

    def hex_center(self, row: int, col: int) -> tuple[int, int]:
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise ValueError(f"Hex ({row}, {col}) outside {self.rows}x{self.cols} grid")
        stagger = (self.hex_w * 0.5) if (row % 2 == 1) else 0.0
        x = round(self.start_x + col * self.hex_w + stagger)
        y = round(self.start_y + row * self.hex_h)
        return x, y

    def all_hexes(self) -> list[tuple[int, int, int, int]]:
        """Return [(row, col, screen_x, screen_y), ...] for all 28 board hexes."""
        out: list[tuple[int, int, int, int]] = []
        for r in range(self.rows):
            for c in range(self.cols):
                x, y = self.hex_center(r, c)
                out.append((r, c, x, y))
        return out

    def nearest_hex(self, screen_x: int, screen_y: int) -> tuple[int, int, float]:
        best_r, best_c = 0, 0
        best_dist = float("inf")
        for r, c, hx, hy in self.all_hexes():
            d = math.hypot(screen_x - hx, screen_y - hy)
            if d < best_dist:
                best_dist = d
                best_r, best_c = r, c
        return best_r, best_c, best_dist

    def hex_polygon(self, row: int, col: int, radius_scale: float = 0.44) -> list[tuple[float, float]]:
        """Return 6 pointy-top hexagon vertices around hex_center(row, col)."""
        cx, cy = self.hex_center(row, col)
        rx = self.hex_w * radius_scale
        ry = self.hex_h * radius_scale * 1.15
        pts: list[tuple[float, float]] = []
        for i in range(6):
            angle = math.radians(60 * i - 30)
            pts.append((cx + rx * math.cos(angle), cy + ry * math.sin(angle)))
        return pts

    def mirror_col(self, col: int) -> int:
        return (self.cols - 1) - col
