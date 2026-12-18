"""Computer-vision modules: screen capture, shop template detection, gold OCR, hex grid."""

from .board_grid import HexBoardGrid
from .capture import MonitorGeometry, ScreenCapture
from .gold_reader import DigitDetection, GoldReadResult, GoldReader
from .shop_detector import ShopDetector, ShopSlotMatch

__all__ = [
    "MonitorGeometry",
    "ScreenCapture",
    "ShopDetector",
    "ShopSlotMatch",
    "GoldReader",
    "GoldReadResult",
    "DigitDetection",
    "HexBoardGrid",
]
