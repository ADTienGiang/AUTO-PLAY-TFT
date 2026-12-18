from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..assets import AssetRepository, CompInfo
from ..config import BoardFormationStore, BotConfig, canonical_champ_key
from ..vision import HexBoardGrid, MonitorGeometry, ShopSlotMatch
from .theme import PixmapCache, cost_color


class ShopHighlightOverlay(QWidget):
    """Transparent click-through overlay drawing real-time shop target boxes & optional hex grid."""

    def __init__(
        self,
        config: BotConfig,
        assets: AssetRepository,
        formation: BoardFormationStore,
        monitor: MonitorGeometry,
    ) -> None:
        super().__init__(None)
        self.config = config
        self.assets = assets
        self.formation = formation
        self.monitor = monitor
        self._matches: list[ShopSlotMatch] = []

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(monitor.left, monitor.top, monitor.width, monitor.height)

    def set_matches(self, matches: list[ShopSlotMatch]) -> None:
        self._matches = list(matches)
        if self.isVisible():
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        ox = self.monitor.left
        oy = self.monitor.top

        # 1) Optional 4x7 Hex Grid overlay with champion labels from vitri_tuong.json
        if self.config.overlay_show_hex_grid:
            grid = HexBoardGrid(
                start_x=self.config.start_x - ox,
                start_y=self.config.start_y - oy,
                hex_w=self.config.hex_w,
                hex_h=self.config.hex_h,
            )
            cell_map = {pos: ck for ck, pos in self.formation.positions.items()}
            for r, c, hx, hy in grid.all_hexes():
                poly = QPolygonF([QPointF(px, py) for px, py in grid.hex_polygon(r, c)])
                ck = cell_map.get((r, c))
                if ck:
                    champ = self.assets.get_champion(ck)
                    col = QColor(cost_color(champ.cost if champ else 1))
                    painter.setBrush(QColor(col.red(), col.green(), col.blue(), 48))
                    painter.setPen(QPen(col, 2.2))
                    painter.drawPolygon(poly)
                    painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                    painter.setPen(QColor("#FFFFFF"))
                    lbl = champ.display_name if champ else ck
                    painter.drawText(hx - 42, hy - 10, 84, 20, Qt.AlignmentFlag.AlignCenter, lbl)
                else:
                    painter.setBrush(QColor(10, 200, 185, 16))
                    painter.setPen(QPen(QColor(10, 200, 185, 95), 1.2))
                    painter.drawPolygon(poly)

        # 2) Highlight matched target champions inside the TFT shop
        if self.config.overlay_show_shop_boxes and self._matches:
            target_set = {canonical_champ_key(k) for k in self.config.selected_targets}
            for m in self._matches:
                is_target = m.champ_key in target_set
                if not is_target:
                    continue
                bx, by, bw, bh = m.bbox
                rect = QRect(bx - ox - 4, by - oy - 4, bw + 8, bh + 8)
                painter.setBrush(QColor(10, 200, 185, 32))
                painter.setPen(QPen(QColor("#0AC8B9"), 3.2))
                painter.drawRoundedRect(rect, 6, 6)

                tag_rect = QRect(rect.x(), max(0, rect.y() - 24), max(rect.width(), 110), 22)
                painter.fillRect(tag_rect, QColor(9, 20, 40, 225))
                painter.setPen(QColor("#0AC8B9"))
                painter.drawRect(tag_rect)
                painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(
                    tag_rect,
                    Qt.AlignmentFlag.AlignCenter,
                    f"{m.display_name} ({int(m.score * 100)}%)",
                )

        painter.end()


class FloatingHudOverlay(QWidget):
    """Draggable always-on-top compact HUD displaying active mode, gold, and target squad."""

    request_mode_toggle = Signal(str)  # "AUTO_BUY" | "ROLL_DOWN" | "SLOW_ROLL"
    request_hide = Signal()
    position_changed = Signal(int, int)

    def __init__(
        self,
        config: BotConfig,
        assets: AssetRepository,
        pix_cache: PixmapCache,
    ) -> None:
        super().__init__(None)
        self.config = config
        self.assets = assets
        self.pix_cache = pix_cache
        self._drag_pos: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowOpacity(self.config.overlay_opacity)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.card = QFrame()
        self.card.setObjectName("hudCard")
        self.card.setStyleSheet(
            """
            QFrame#hudCard {
                background-color: rgba(9, 20, 40, 228);
                border: 1.5px solid #C8AA6E;
                border-radius: 9px;
            }
            QLabel { background: transparent; color: #F0E6D2; }
            QPushButton {
                background-color: #162844;
                color: #F0E6D2;
                border: 1px solid #4F3E1E;
                border-radius: 4px;
                padding: 3px 7px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover { border-color: #C8AA6E; background-color: #1F385E; }
            """
        )
        root.addWidget(self.card)

        box = QVBoxLayout(self.card)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(6)

        # Header row
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = QLabel("TFT-TOOL V2")
        self.lbl_title.setStyleSheet("color: #C8AA6E; font-weight: 800; font-size: 12px;")
        self.lbl_mode = QLabel("IDLE")
        self.lbl_mode.setStyleSheet(
            "background-color: #1E2E4A; color: #A0B4D0; border-radius: 4px; padding: 2px 7px; font-weight: 700; font-size: 11px;"
        )
        self.lbl_gold = QLabel("Vàng: --")
        self.lbl_gold.setStyleSheet("color: #FFB703; font-weight: 800; font-size: 12px;")
        btn_x = QPushButton("×")
        btn_x.setFixedSize(20, 20)
        btn_x.setToolTip("Ẩn Overlay (F9)")
        btn_x.clicked.connect(self.request_hide.emit)

        hdr.addWidget(self.lbl_title)
        hdr.addWidget(self.lbl_mode)
        hdr.addStretch()
        hdr.addWidget(self.lbl_gold)
        hdr.addWidget(btn_x)
        box.addLayout(hdr)

        # Active comp label
        self.lbl_comp = QLabel("Đội hình: Tự chọn")
        self.lbl_comp.setStyleSheet("color: #0AC8B9; font-size: 11px; font-weight: 600;")
        box.addWidget(self.lbl_comp)

        # Target champion icon strip
        self.champs_row = QHBoxLayout()
        self.champs_row.setSpacing(4)
        box.addLayout(self.champs_row)

        # Quick action buttons + stats
        foot = QHBoxLayout()
        foot.setSpacing(4)
        self.btn_f2 = QPushButton("Mua F2")
        self.btn_f3 = QPushButton("Xả F3")
        self.btn_f4 = QPushButton("Roll F4")
        self.btn_f2.clicked.connect(lambda: self.request_mode_toggle.emit("AUTO_BUY"))
        self.btn_f3.clicked.connect(lambda: self.request_mode_toggle.emit("ROLL_DOWN"))
        self.btn_f4.clicked.connect(lambda: self.request_mode_toggle.emit("SLOW_ROLL"))
        self.lbl_stats = QLabel("Mua: 0 | Roll: 0")
        self.lbl_stats.setStyleSheet("color: #93A8C8; font-size: 11px;")

        foot.addWidget(self.btn_f2)
        foot.addWidget(self.btn_f3)
        foot.addWidget(self.btn_f4)
        foot.addStretch()
        foot.addWidget(self.lbl_stats)
        box.addLayout(foot)

        self.move(self.config.overlay_pos[0], self.config.overlay_pos[1])
        self.setMinimumWidth(330)
        self.refresh_targets(None)

    def update_mode(self, mode_val: str) -> None:
        styles = {
            "IDLE": ("IDLE", "background-color: #1E2E4A; color: #A0B4D0;"),
            "AUTO_BUY": ("AUTO MUA", "background-color: #0D4B47; color: #5CF2E6;"),
            "ROLL_DOWN": ("XẢ TIỀN", "background-color: #5C1B26; color: #FF9EA8;"),
            "SLOW_ROLL": ("SLOW ROLL", "background-color: #4D3812; color: #FFD166;"),
        }
        text, css = styles.get(mode_val, ("IDLE", "background-color: #1E2E4A; color: #A0B4D0;"))
        self.lbl_mode.setText(text)
        self.lbl_mode.setStyleSheet(
            css + " border-radius: 4px; padding: 2px 7px; font-weight: 700; font-size: 11px;"
        )

    def update_gold(self, gold: int | None, conf: float) -> None:
        if gold is None:
            self.lbl_gold.setText("Vàng: --")
        else:
            self.lbl_gold.setText(f"Vàng: {gold}g")

    def update_stats(self, bought: int, rolls: int) -> None:
        self.lbl_stats.setText(f"Mua: {bought} | Roll: {rolls}")

    def refresh_targets(self, active_comp: CompInfo | None) -> None:
        while self.champs_row.count():
            item = self.champs_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if active_comp:
            self.lbl_comp.setText(f"Bài: {active_comp.title} ({active_comp.avg_place} | {active_comp.play_style})")
        else:
            self.lbl_comp.setText(f"Mục tiêu ({len(self.config.selected_targets)} tướng)")

        targets = self.config.selected_targets[:10]
        if not targets:
            empty = QLabel("Chưa chọn tướng mục tiêu...")
            empty.setStyleSheet("color: #7D90AD; font-style: italic; font-size: 11px;")
            self.champs_row.addWidget(empty)
        else:
            for key in targets:
                champ = self.assets.get_champion(key)
                cell = QWidget()
                v = QVBoxLayout(cell)
                v.setContentsMargins(0, 0, 0, 0)
                v.setSpacing(2)

                ico = QLabel()
                ico.setFixedSize(36, 36)
                c_col = cost_color(champ.cost if champ else 1)
                ico.setStyleSheet(f"border: 2px solid {c_col}; border-radius: 5px;")
                ico.setPixmap(self.pix_cache.get(champ.icon_path if champ else None, 32, 32))
                ico.setToolTip(champ.display_name if champ else key)
                v.addWidget(ico, alignment=Qt.AlignmentFlag.AlignCenter)

                # Mini BIS items if comp has them
                comp_items = active_comp.items.get(key, []) if active_comp else []
                if comp_items:
                    ir = QHBoxLayout()
                    ir.setSpacing(1)
                    ir.setContentsMargins(0, 0, 0, 0)
                    for it_name in comp_items[:3]:
                        ip = self.assets.resolve_item_icon(it_name)
                        il = QLabel()
                        il.setFixedSize(12, 12)
                        il.setPixmap(self.pix_cache.get(ip, 12, 12))
                        il.setToolTip(it_name)
                        ir.addWidget(il)
                    v.addLayout(ir)

                self.champs_row.addWidget(cell)
            self.champs_row.addStretch()

        self.adjustSize()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            new_pos = event.globalPosition().toPoint() - self._drag_pos
            self.move(new_pos)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_pos is not None:
            self._drag_pos = None
            pos = self.pos()
            self.position_changed.emit(pos.x(), pos.y())
