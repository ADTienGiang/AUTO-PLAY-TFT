from __future__ import annotations

import math

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from ..vision import GoldReader, HexBoardGrid, MonitorGeometry


def bgr_to_qpixmap(bgr: np.ndarray) -> QPixmap:
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


class RegionSelectorOverlay(QWidget):
    """Full-screen frozen-screenshot region picker for F7 (Shop), F8 (Gold), and F6 (Template)."""

    region_selected = Signal(int, int, int, int, object)  # x, y, w, h, bgr_crop
    cancelled = Signal()

    def __init__(
        self,
        screenshot_bgr: np.ndarray,
        monitor: MonitorGeometry,
        mode: str = "shop",  # "shop" | "gold" | "template"
        gold_reader: GoldReader | None = None,
        gold_threshold: float = 0.70,
    ) -> None:
        super().__init__(None)
        self.screenshot_bgr = screenshot_bgr
        self.monitor = monitor
        self.mode = mode
        self.gold_reader = gold_reader
        self.gold_threshold = gold_threshold
        self._bg_pixmap = bgr_to_qpixmap(screenshot_bgr)

        self._dragging = False
        self._start = QPoint()
        self._end = QPoint()
        self._ocr_preview = ""

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(monitor.left, monitor.top, monitor.width, monitor.height)

    def _current_rect(self) -> QRect:
        return QRect(self._start, self._end).normalized()

    def _instructions(self) -> str:
        if self.mode == "shop":
            return "F7 - Kéo chuột bao quanh 5 ô CỬA HÀNG TFT (có vạch chia 5 ô)  |  ESC để hủy"
        if self.mode == "gold":
            return "F8 - Kéo chuột bao quanh SỐ VÀNG hiện tại (sẽ test OCR trực tiếp)  |  ESC để hủy"
        return "F6 - Kéo chuột cắt ảnh khuôn mặt 1 TƯỚNG TRONG CỬA HÀNG làm mẫu  |  ESC để hủy"

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.cancelled.emit()
            self.close()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            pt = event.position().toPoint()
            self._start = pt
            self._end = pt
            self._ocr_preview = ""
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._dragging:
            return
        self._end = event.position().toPoint()
        rect = self._current_rect()
        if self.mode == "gold" and self.gold_reader and rect.width() >= 14 and rect.height() >= 14:
            crop = self._crop_bgr(rect)
            if crop is not None:
                res = self.gold_reader.read_gold(crop, threshold=self.gold_threshold)
                if res.gold is not None:
                    self._ocr_preview = f"OCR đọc được: {res.gold}g (độ khớp {res.confidence:.2f})"
                else:
                    self._ocr_preview = "OCR: chưa nhận ra số..."
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if not self._dragging or event.button() != Qt.MouseButton.LeftButton:
            return
        self._dragging = False
        self._end = event.position().toPoint()
        rect = self._current_rect()
        if rect.width() < 12 or rect.height() < 12:
            self.cancelled.emit()
            self.close()
            return
        crop = self._crop_bgr(rect)
        abs_x = self.monitor.left + rect.x()
        abs_y = self.monitor.top + rect.y()
        self.region_selected.emit(abs_x, abs_y, rect.width(), rect.height(), crop)
        self.close()

    def _crop_bgr(self, rect: QRect) -> np.ndarray | None:
        h, w = self.screenshot_bgr.shape[:2]
        x0 = max(0, min(w - 1, rect.x()))
        y0 = max(0, min(h - 1, rect.y()))
        x1 = max(x0 + 1, min(w, rect.x() + rect.width()))
        y1 = max(y0 + 1, min(h, rect.y() + rect.height()))
        return self.screenshot_bgr[y0:y1, x0:x1].copy()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._bg_pixmap)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 125))

        # Top instruction banner
        banner = QRect(self.width() // 2 - 360, 22, 720, 42)
        painter.fillRect(banner, QColor(9, 20, 40, 230))
        painter.setPen(QPen(QColor("#C8AA6E"), 1.5))
        painter.drawRect(banner)
        painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        painter.setPen(QColor("#F0E6D2"))
        painter.drawText(banner, Qt.AlignmentFlag.AlignCenter, self._instructions())

        rect = self._current_rect()
        if rect.width() > 4 and rect.height() > 4:
            # Reveal crisp un-dimmed region inside the selection box
            painter.drawPixmap(rect, self._bg_pixmap, rect)

            border_color = QColor("#0AC8B9") if self.mode == "shop" else QColor("#FFB703")
            painter.setPen(QPen(border_color, 2.2))
            painter.drawRect(rect)

            # Draw 5-slot division guides for shop calibration
            if self.mode == "shop":
                painter.setPen(QPen(QColor(200, 170, 110, 210), 1.4, Qt.PenStyle.DashLine))
                slot_w = rect.width() / 5.0
                for i in range(1, 5):
                    lx = int(round(rect.x() + i * slot_w))
                    painter.drawLine(lx, rect.top(), lx, rect.bottom())
                painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                painter.setPen(QColor("#0AC8B9"))
                for i in range(5):
                    cx = int(round(rect.x() + (i + 0.5) * slot_w))
                    painter.drawText(cx - 20, rect.top() + 18, f"Ô {i + 1}")

            # Dimensions & OCR label above box
            info_text = f"[{self.monitor.left + rect.x()}, {self.monitor.top + rect.y()}, {rect.width()}x{rect.height()}]"
            if self._ocr_preview:
                info_text += f"  |  {self._ocr_preview}"
            lbl_rect = QRect(rect.x(), max(72, rect.y() - 30), max(280, len(info_text) * 8), 26)
            painter.fillRect(lbl_rect, QColor(9, 20, 40, 230))
            painter.setPen(QColor("#FFF3C4"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(lbl_rect.adjusted(6, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter, info_text)

        painter.end()


class BoardGridCalibratorOverlay(QWidget):
    """F11 interactive 4x7 hex grid calibrator over a frozen screenshot."""

    calibrated = Signal(int, int, int, int)  # start_x, start_y, hex_w, hex_h
    cancelled = Signal()

    def __init__(
        self,
        screenshot_bgr: np.ndarray,
        monitor: MonitorGeometry,
        start_x: int,
        start_y: int,
        hex_w: int,
        hex_h: int,
    ) -> None:
        super().__init__(None)
        self.monitor = monitor
        self._bg_pixmap = bgr_to_qpixmap(screenshot_bgr)
        self.start_x = int(start_x)
        self.start_y = int(start_y)
        self.hex_w = int(hex_w)
        self.hex_h = int(hex_h)
        self._dragging = False
        self._drag_offset = QPoint()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setGeometry(monitor.left, monitor.top, monitor.width, monitor.height)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        k = event.key()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        step = 5 if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier) else 1

        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.calibrated.emit(self.start_x, self.start_y, self.hex_w, self.hex_h)
            self.close()
        elif k == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()
        elif k == Qt.Key.Key_Left:
            if shift:
                self.hex_w = max(50, self.hex_w - step)
            else:
                self.start_x -= step
        elif k == Qt.Key.Key_Right:
            if shift:
                self.hex_w += step
            else:
                self.start_x += step
        elif k == Qt.Key.Key_Up:
            if shift:
                self.hex_h = max(45, self.hex_h - step)
            else:
                self.start_y -= step
        elif k == Qt.Key.Key_Down:
            if shift:
                self.hex_h += step
            else:
                self.start_y += step
        self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = 2 if event.angleDelta().y() > 0 else -2
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.hex_h = max(45, self.hex_h + delta)
        else:
            self.hex_w = max(50, self.hex_w + delta)
            self.hex_h = max(45, self.hex_h + round(delta * 0.82))
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.cancelled.emit()
            self.close()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            pt = event.position().toPoint()
            self._drag_offset = QPoint(
                pt.x() - (self.start_x - self.monitor.left),
                pt.y() - (self.start_y - self.monitor.top),
            )

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._dragging:
            return
        pt = event.position().toPoint()
        self.start_x = self.monitor.left + pt.x() - self._drag_offset.x()
        self.start_y = self.monitor.top + pt.y() - self._drag_offset.y()
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(0, 0, self._bg_pixmap)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 100))

        grid = HexBoardGrid(
            start_x=self.start_x - self.monitor.left,
            start_y=self.start_y - self.monitor.top,
            hex_w=self.hex_w,
            hex_h=self.hex_h,
        )

        painter.setPen(QPen(QColor("#0AC8B9"), 2.0))
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        for r, c, hx, hy in grid.all_hexes():
            poly = QPolygonF([QPointF(px, py) for px, py in grid.hex_polygon(r, c)])
            painter.setBrush(QColor(10, 200, 185, 38))
            painter.drawPolygon(poly)
            painter.drawEllipse(QPointF(hx, hy), 4, 4)
            painter.setPen(QColor("#FFF3C4"))
            painter.drawText(hx - 16, hy - 8, 32, 16, Qt.AlignmentFlag.AlignCenter, f"{r},{c}")
            painter.setPen(QPen(QColor("#0AC8B9"), 2.0))

        banner = QRect(self.width() // 2 - 420, 20, 840, 52)
        painter.fillRect(banner, QColor(9, 20, 40, 235))
        painter.setPen(QPen(QColor("#C8AA6E"), 1.6))
        painter.drawRect(banner)
        painter.setPen(QColor("#F0E6D2"))
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        txt = (
            f"F11 ĐỊNH VỊ BÀN CỜ  |  start=({self.start_x}, {self.start_y})  hex=({self.hex_w}x{self.hex_h})\n"
            "Kéo chuột / Phím mũi tên: di chuyển  |  Lăn chuột hoặc Shift+Mũi tên: chỉnh kích thước ô  |  ENTER: Lưu  |  ESC: Hủy"
        )
        painter.drawText(banner, Qt.AlignmentFlag.AlignCenter, txt)
        painter.end()


class SaveTemplateDialog(QDialog):
    """Mini dialog shown after F6 crop to assign cost and champion name."""

    def __init__(self, crop_bgr: np.ndarray, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Lưu mẫu tướng mới (F6)")
        self.setMinimumWidth(320)

        layout = QVBoxLayout(self)
        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setPixmap(bgr_to_qpixmap(crop_bgr).scaled(120, 160, Qt.AspectRatioMode.KeepAspectRatio))
        layout.addWidget(preview)

        form = QFormLayout()
        self.cost_combo = QComboBox()
        for c in (1, 2, 3, 4, 5, 7):
            self.cost_combo.addItem(f"{c} Vàng", c)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("VD: Jax, Kai'Sa, Ngộ Không...")
        form.addRow("Giá tướng:", self.cost_combo)
        form.addRow("Tên tướng:", self.name_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[int, str]:
        return int(self.cost_combo.currentData()), self.name_edit.text().strip()
