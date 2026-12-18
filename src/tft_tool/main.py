from __future__ import annotations

import ctypes
import sys

from PySide6.QtWidgets import QApplication

from .assets import AssetRepository
from .automation import BotEngine, GlobalHotkeyManager
from .config import BoardFormationStore, BotConfig
from .ui.main_window import MainWindow
from .ui.overlay import FloatingHudOverlay, ShopHighlightOverlay
from .ui.theme import HEXTECH_QSS, PixmapCache


def enable_dpi_awareness() -> None:
    """Ensure 1:1 physical pixel alignment between mss, Win32 SendInput, and Qt overlays."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


def main() -> int:
    enable_dpi_awareness()

    app = QApplication(sys.argv)
    app.setApplicationName("TFT-TOOL-V2")
    app.setStyleSheet(HEXTECH_QSS)

    config = BotConfig.load()
    formation = BoardFormationStore()
    assets = AssetRepository(season=config.season, resolution=config.resolution)
    pix_cache = PixmapCache()

    engine = BotEngine(config=config, assets=assets, formation=formation)
    hotkeys = GlobalHotkeyManager()

    primary_mon = engine.capture.primary_monitor()
    hud_overlay = FloatingHudOverlay(config=config, assets=assets, pix_cache=pix_cache)
    shop_overlay = ShopHighlightOverlay(
        config=config,
        assets=assets,
        formation=formation,
        monitor=primary_mon,
    )

    window = MainWindow(
        config=config,
        assets=assets,
        formation=formation,
        engine=engine,
        hotkeys=hotkeys,
        hud_overlay=hud_overlay,
        shop_overlay=shop_overlay,
        pix_cache=pix_cache,
    )

    engine.start()
    hotkeys.start()
    window.show()

    def _cleanup() -> None:
        hotkeys.stop()
        engine.stop()

    app.aboutToQuit.connect(_cleanup)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
