from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap

COST_COLORS: dict[int, str] = {
    1: "#8D99AE",
    2: "#2EC4B6",
    3: "#3A86FF",
    4: "#C77DFF",
    5: "#FFB703",
    7: "#FF595E",
}


def cost_color(cost: int) -> str:
    return COST_COLORS.get(cost, "#C8AA6E")


class PixmapCache:
    """Simple in-memory scaled QPixmap cache to avoid repeated disk decodes."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, int, int], QPixmap] = {}

    def get(self, path: Path | None, width: int, height: int) -> QPixmap:
        if path is None or not path.exists():
            return self.placeholder(width, height)
        key = (str(path), width, height)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        pix = QPixmap(str(path))
        if pix.isNull():
            return self.placeholder(width, height)
        scaled = pix.scaled(
            width,
            height,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        # Center-crop to exact (width, height)
        if scaled.width() != width or scaled.height() != height:
            x = max(0, (scaled.width() - width) // 2)
            y = max(0, (scaled.height() - height) // 2)
            scaled = scaled.copy(x, y, width, height)
        self._cache[key] = scaled
        return scaled

    def get_icon(self, path: Path | None, size: int = 32) -> QIcon:
        return QIcon(self.get(path, size, size))

    def placeholder(self, width: int, height: int, label: str = "?") -> QPixmap:
        key = (f"__placeholder_{label}", width, height)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        pix = QPixmap(width, height)
        pix.fill(QColor("#162338"))
        painter = QPainter(pix)
        painter.setPen(QColor("#785A28"))
        painter.drawRect(0, 0, width - 1, height - 1)
        painter.setPen(QColor("#A09B8C"))
        painter.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, label)
        painter.end()
        self._cache[key] = pix
        return pix

    def clear(self) -> None:
        self._cache.clear()


HEXTECH_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #091428;
    color: #F0E6D2;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QTabWidget::pane {
    border: 1px solid #3C3222;
    background-color: #0B172B;
    border-radius: 6px;
}

QTabBar::tab {
    background-color: #101E36;
    color: #A09B8C;
    border: 1px solid #2A3548;
    border-bottom: none;
    padding: 8px 16px;
    margin-right: 3px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #162844;
    color: #F0E6D2;
    border-color: #C8AA6E;
}

QTabBar::tab:hover:!selected {
    background-color: #15243D;
    color: #E2D6BA;
}

QGroupBox {
    border: 1px solid #2A3A54;
    border-radius: 6px;
    margin-top: 12px;
    padding: 10px 10px 8px 10px;
    font-weight: 600;
    color: #C8AA6E;
    background-color: #0D1B30;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}

QPushButton {
    background-color: #16263F;
    color: #F0E6D2;
    border: 1px solid #463714;
    border-radius: 5px;
    padding: 6px 12px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #1E3354;
    border-color: #C8AA6E;
}

QPushButton:pressed {
    background-color: #101D33;
}

QPushButton:checked {
    background-color: #21435E;
    border: 1px solid #0AC8B9;
    color: #FFFFFF;
}

QPushButton#primaryBtn {
    background-color: #1C3D5A;
    border: 1px solid #0AC8B9;
    color: #E6FFFD;
}

QPushButton#primaryBtn:hover {
    background-color: #235075;
}

QPushButton#goldBtn {
    background-color: #3D2E14;
    border: 1px solid #C8AA6E;
    color: #FFF4DC;
}

QPushButton#goldBtn:hover {
    background-color: #543F1C;
}

QPushButton#dangerBtn {
    background-color: #4A1822;
    border: 1px solid #E63946;
    color: #FFE5E8;
}

QPushButton#dangerBtn:hover {
    background-color: #66202E;
}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #0F1E34;
    color: #F0E6D2;
    border: 1px solid #2E405E;
    border-radius: 4px;
    padding: 5px 8px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #C8AA6E;
}

QListWidget, QTableWidget, QTextEdit, QPlainTextEdit, QScrollArea {
    background-color: #0A1526;
    border: 1px solid #22334D;
    border-radius: 5px;
    color: #F0E6D2;
}

QListWidget::item {
    padding: 7px 10px;
    border-bottom: 1px solid #16243B;
}

QListWidget::item:selected {
    background-color: #1B3354;
    border-left: 3px solid #C8AA6E;
    color: #FFFFFF;
}

QHeaderView::section {
    background-color: #122138;
    color: #C8AA6E;
    padding: 6px;
    border: 1px solid #22334D;
    font-weight: 600;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #1B2C47;
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #C8AA6E;
    border: 1px solid #FFF2D0;
    width: 14px;
    margin: -4px 0;
    border-radius: 7px;
}

QCheckBox {
    spacing: 6px;
    color: #E2D8C4;
}

QScrollBar:vertical {
    background: #0A1526;
    width: 10px;
    border-radius: 5px;
}

QScrollBar::handle:vertical {
    background: #2C4163;
    border-radius: 5px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #C8AA6E;
}
"""


def make_rounded_pixmap(pix: QPixmap, radius: int = 8) -> QPixmap:
    out = QPixmap(pix.size())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, pix.width(), pix.height(), radius, radius)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, pix)
    painter.end()
    return out
