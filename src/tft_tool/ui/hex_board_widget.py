from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..assets import AssetRepository
from ..config import BoardFormationStore
from .theme import PixmapCache, cost_color


class HexBoardWidget(QWidget):
    """Interactive 4x7 staggered TFT hex board widget for vitri_tuong.json editing."""

    hex_clicked = Signal(int, int, int)  # row, col, button (1=left, 2=right)
    formation_changed = Signal()

    ROWS = 4
    COLS = 7

    def __init__(
        self,
        assets: AssetRepository,
        formation: BoardFormationStore,
        pix_cache: PixmapCache,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.assets = assets
        self.formation = formation
        self.pix_cache = pix_cache
        self.active_champ_key: str | None = None
        self._hover_hex: tuple[int, int] | None = None
        self.setMouseTracking(True)
        self.setMinimumSize(620, 340)

    def set_active_champion(self, champ_key: str | None) -> None:
        self.active_champ_key = champ_key
        self.update()

    def _compute_layout(self) -> tuple[float, float, float, float]:
        w = max(200.0, float(self.width()) - 40.0)
        h = max(140.0, float(self.height()) - 40.0)
        # 7.5 hex widths across, ~3.8 hex heights vertically
        radius_w = w / (7.5 * math.sqrt(3.0))
        radius_h = h / (1.5 * self.ROWS + 0.8)
        r = max(18.0, min(radius_w, radius_h))
        hex_w = math.sqrt(3.0) * r
        hex_h = 1.5 * r
        total_w = 7.5 * hex_w
        total_h = (self.ROWS - 1) * hex_h + 2.0 * r
        origin_x = (self.width() - total_w) / 2.0 + hex_w * 0.5
        origin_y = (self.height() - total_h) / 2.0 + r
        return origin_x, origin_y, r, hex_w

    def _hex_center(self, row: int, col: int) -> tuple[float, float, float]:
        ox, oy, r, hex_w = self._compute_layout()
        hex_h = 1.5 * r
        stagger = (hex_w * 0.5) if (row % 2 == 1) else 0.0
        cx = ox + col * hex_w + stagger
        cy = oy + row * hex_h
        return cx, cy, r

    @staticmethod
    def _hex_polygon(cx: float, cy: float, r: float) -> QPolygonF:
        pts: list[QPointF] = []
        for i in range(6):
            ang = math.radians(60 * i - 30)
            pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))
        return QPolygonF(pts)

    def _hit_test(self, px: float, py: float) -> tuple[int, int] | None:
        best: tuple[int, int] | None = None
        best_dist = float("inf")
        for row in range(self.ROWS):
            for col in range(self.COLS):
                cx, cy, r = self._hex_center(row, col)
                d = math.hypot(px - cx, py - cy)
                if d < r * 0.92 and d < best_dist:
                    best_dist = d
                    best = (row, col)
        return best

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        hit = self._hit_test(pos.x(), pos.y())
        if hit != self._hover_hex:
            self._hover_hex = hit
            self.update()

    def leaveEvent(self, event) -> None:
        self._hover_hex = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        hit = self._hit_test(pos.x(), pos.y())
        if hit is None:
            return
        row, col = hit
        if event.button() == Qt.MouseButton.RightButton:
            # Remove any champion on this hex
            for ck, p in list(self.formation.positions.items()):
                if p == (row, col):
                    self.formation.remove(ck)
                    self.formation_changed.emit()
                    self.update()
                    break
            self.hex_clicked.emit(row, col, 2)
        elif event.button() == Qt.MouseButton.LeftButton:
            if self.active_champ_key:
                self.formation.set_position(self.active_champ_key, row, col)
                self.formation_changed.emit()
                self.update()
            self.hex_clicked.emit(row, col, 1)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#0A1526"))

        # Invert lookup: (row, col) -> champ_key
        cell_map: dict[tuple[int, int], str] = {
            pos: ck for ck, pos in self.formation.positions.items()
        }

        for row in range(self.ROWS):
            for col in range(self.COLS):
                cx, cy, r = self._hex_center(row, col)
                poly = self._hex_polygon(cx, cy, r * 0.94)
                ck = cell_map.get((row, col))
                is_hover = self._hover_hex == (row, col)

                fill = QColor("#182B47") if is_hover else QColor("#111F36")
                border_col = QColor("#0AC8B9") if is_hover else QColor("#2D4263")
                border_w = 2.2 if is_hover else 1.4

                if ck:
                    champ = self.assets.get_champion(ck)
                    if champ:
                        border_col = QColor(cost_color(champ.cost))
                        border_w = 2.6

                painter.setBrush(QBrush(fill))
                painter.setPen(QPen(border_col, border_w))
                painter.drawPolygon(poly)

                if ck:
                    champ = self.assets.get_champion(ck)
                    icon_size = max(24, int(r * 1.55))
                    pix = self.pix_cache.get(champ.icon_path if champ else None, icon_size, icon_size)
                    clip = QPainterPath()
                    clip.addPolygon(self._hex_polygon(cx, cy, r * 0.86))
                    painter.save()
                    painter.setClipPath(clip)
                    painter.drawPixmap(int(cx - icon_size / 2), int(cy - icon_size / 2), pix)
                    painter.restore()

                    # Re-draw crisp border on top of clipped image
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(border_col, border_w))
                    painter.drawPolygon(poly)

                    # Name pill at bottom of hex
                    label = champ.display_name if champ else ck
                    painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                    painter.setPen(QColor("#FFFFFF"))
                    painter.fillRect(
                        int(cx - r * 0.78),
                        int(cy + r * 0.30),
                        int(r * 1.56),
                        16,
                        QColor(8, 16, 30, 205),
                    )
                    painter.drawText(
                        int(cx - r * 0.78),
                        int(cy + r * 0.30),
                        int(r * 1.56),
                        16,
                        Qt.AlignmentFlag.AlignCenter,
                        label[:11],
                    )
                else:
                    painter.setFont(QFont("Segoe UI", 8))
                    painter.setPen(QColor("#4F6587"))
                    painter.drawText(
                        int(cx - r * 0.5),
                        int(cy - 8),
                        int(r),
                        16,
                        Qt.AlignmentFlag.AlignCenter,
                        f"{row},{col}",
                    )

        # Row legend
        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(QColor("#8FA3C2"))
        painter.drawText(10, 18, "Hàng 0: Tiền tuyến  |  Hàng 3: Hậu tuyến  |  Chuột trái: Đặt tướng  |  Chuột phải: Xóa ô")
        painter.end()
