from __future__ import annotations

import ctypes
import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from tft_tool.assets import AssetRepository, imread_unicode
from tft_tool.automation.hotkeys import parse_hotkey
from tft_tool.automation.win32_input import INPUT, vk_from_name
from tft_tool.config import BoardFormationStore, BotConfig, canonical_champ_key
from tft_tool.vision import GoldReader, HexBoardGrid, ShopDetector


def test_config_roundtrip_and_resolution_scaling(tmp_path: Path) -> None:
    cfg_path = tmp_path / "bot_config.json"
    cfg = BotConfig()
    cfg.selected_targets = ["jax", "nasus"]
    cfg.apply_resolution_preset(2560, 1440)
    cfg.save(cfg_path)

    loaded = BotConfig.load(cfg_path)
    assert loaded.resolution == "2560x1440"
    assert loaded.vung_cua_hang == [720, 1168, 1384, 271]
    assert loaded.vung_vang == [1211, 1171, 85, 45]
    assert loaded.selected_targets == ["jax", "nasus"]


def test_board_formation_store_mirror_and_evict(tmp_path: Path) -> None:
    path = tmp_path / "vitri_tuong.json"
    store = BoardFormationStore(path)
    store.set_position("Jax", 0, 1)
    store.set_position("Nasus", 0, 1)  # evicts Jax
    assert "jax" not in store.positions
    assert store.positions["nasus"] == (0, 1)

    store.set_position("Seraphine", 3, 6)
    store.mirror_horizontal()
    assert store.positions["nasus"] == (0, 5)
    assert store.positions["seraphine"] == (3, 0)

    store.save()
    reloaded = BoardFormationStore(path)
    assert reloaded.positions == {"nasus": (0, 5), "seraphine": (3, 0)}


def test_assets_real_data_loaded() -> None:
    assets = AssetRepository()
    assert len(assets.champions) >= 90
    assert len(assets.comps) > 10
    assert len(assets.augments) > 50
    assert len(assets.digit_templates) == 10

    # Aliases and punctuation normalization
    assert assets.get_champion("K'Sante") is not None
    assert assets.get_champion("Kai'Sa") is not None
    assert assets.get_champion("wukong") is not None
    assert assets.get_champion("nunu") is not None
    assert canonical_champ_key("Ngộ Không") == "ngokhong"

    # Item icon resolution
    assert assets.resolve_item_icon("Bloodthirster") is not None
    assert assets.resolve_item_icon("SpearOfShojin") is not None

    # Comp recommendation ranking
    ranked = assets.recommend_comps(["jax", "nasus", "seraphine", "leona"], top_n=5)
    assert len(ranked) == 5
    assert ranked[0][2] >= 3


def test_shop_detector_synthetic_1080p_and_1440p() -> None:
    assets = AssetRepository()
    detector = ShopDetector(assets)

    chosen = ["elise", "jax", "ksante", "ahri", "akali"]
    canvas = np.full((203, 1038, 3), 24, dtype=np.uint8)
    slot_w = 1038 / 5.0

    for idx, key in enumerate(chosen):
        champ = assets.get_champion(key)
        assert champ is not None and champ.template_path is not None
        tpl = imread_unicode(champ.template_path, cv2.IMREAD_COLOR)
        assert tpl is not None
        th, tw = tpl.shape[:2]
        x0 = int(round(idx * slot_w + (slot_w - tw) / 2))
        y0 = 35
        canvas[y0 : y0 + th, x0 : x0 + tw] = tpl

    # 1) Exact 1080p scale
    matches = detector.detect_shop(canvas, roi_origin=(540, 876), threshold=0.80, target_keys=chosen)
    assert [m.champ_key for m in matches] == chosen
    assert [m.slot_idx for m in matches] == [0, 1, 2, 3, 4]
    assert all(m.score > 0.95 for m in matches)

    # 2) Scaled 1440p canvas (auto template scaling)
    canvas_1440 = cv2.resize(canvas, (1384, 271), interpolation=cv2.INTER_LINEAR)
    matches_1440 = detector.detect_shop(
        canvas_1440, roi_origin=(720, 1168), threshold=0.75, target_keys=chosen
    )
    assert [m.champ_key for m in matches_1440] == chosen


def test_gold_reader_synthetic_digits() -> None:
    assets = AssetRepository()
    reader = GoldReader(assets)

    def make_gold_canvas(digits: list[int]) -> np.ndarray:
        canvas = np.full((34, 86, 3), 22, dtype=np.uint8)
        cursor_x = 8
        for d in digits:
            img = imread_unicode(assets.digit_templates[d], cv2.IMREAD_COLOR)
            assert img is not None
            h, w = img.shape[:2]
            canvas[4 : 4 + h, cursor_x : cursor_x + w] = img
            cursor_x += w + 2
        return canvas

    res54 = reader.read_gold(make_gold_canvas([5, 4]), threshold=0.75)
    assert res54.gold == 54
    assert res54.confidence > 0.90

    res108 = reader.read_gold(make_gold_canvas([1, 0, 8]), threshold=0.75)
    assert res108.gold == 108

    res0 = reader.read_gold(make_gold_canvas([0]), threshold=0.75)
    assert res0.gold == 0

    blank = np.full((34, 64, 3), 20, dtype=np.uint8)
    assert reader.read_gold(blank, threshold=0.75).gold is None


def test_hex_board_grid_geometry() -> None:
    grid = HexBoardGrid(start_x=500, start_y=450, hex_w=135, hex_h=110)
    x00, y00 = grid.hex_center(0, 0)
    x10, y10 = grid.hex_center(1, 0)
    assert (x00, y00) == (500, 450)
    assert x10 == round(500 + 135 * 0.5)
    assert y10 == 560

    r, c, dist = grid.nearest_hex(x10 + 4, y10 - 3)
    assert (r, c) == (1, 0)
    assert dist <= 6.0
    assert grid.mirror_col(0) == 6
    assert grid.mirror_col(3) == 3


def test_win32_input_struct_and_hotkey_parser() -> None:
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(INPUT) == 40
    assert vk_from_name("d") == 0x44
    assert vk_from_name("f2") == 0x71

    hk = parse_hotkey("ctrl+shift+f5")
    assert hk is not None
    assert hk.ctrl and hk.shift and not hk.alt
    assert hk.main_vk == 0x74


def test_qt_ui_headless_smoke(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication

    from tft_tool.automation import BotEngine, GlobalHotkeyManager
    from tft_tool.ui.main_window import MainWindow
    from tft_tool.ui.overlay import FloatingHudOverlay, ShopHighlightOverlay
    from tft_tool.ui.theme import HEXTECH_QSS, PixmapCache
    from tft_tool.vision.capture import MonitorGeometry

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(HEXTECH_QSS)

    cfg = BotConfig(_source_path=tmp_path / "bot_config.json")
    cfg.overlay_visible = False
    formation = BoardFormationStore(tmp_path / "vitri_tuong.json")
    assets = AssetRepository()
    pix_cache = PixmapCache()
    engine = BotEngine(cfg, assets, formation)
    hotkeys = GlobalHotkeyManager()

    mon = MonitorGeometry(0, 0, 1920, 1080)
    hud = FloatingHudOverlay(cfg, assets, pix_cache)
    shop_ov = ShopHighlightOverlay(cfg, assets, formation, mon)
    win = MainWindow(cfg, assets, formation, engine, hotkeys, hud, shop_ov, pix_cache)

    # Exercise UI flows without touching disk config or live game input
    win.comp_list.setCurrentRow(0)
    assert win.btn_apply_comp.isEnabled()
    win.aug_search.setText("Vàng")
    assert win.aug_table.rowCount() > 0

    win.close()
    hud.close()
    shop_ov.close()
