from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..assets import AssetRepository, ChampionInfo, CompInfo
from ..automation import BotEngine, BotMode, GlobalHotkeyManager
from ..config import BoardFormationStore, BotConfig, canonical_champ_key
from ..vision import ShopSlotMatch
from .hex_board_widget import HexBoardWidget
from .overlay import FloatingHudOverlay, ShopHighlightOverlay
from .roi_selector import (
    BoardGridCalibratorOverlay,
    RegionSelectorOverlay,
    SaveTemplateDialog,
)
from .theme import PixmapCache, cost_color


class ChampionCardButton(QToolButton):
    """Clickable champion portrait tile with cost border and active glow."""

    def __init__(self, champ: ChampionInfo, pix_cache: PixmapCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.champ = champ
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIcon(QIcon(pix_cache.get(champ.icon_path, 60, 60)))
        self.setIconSize(self.iconSize().expandedTo(self.sizeHint()))
        from PySide6.QtCore import QSize
        self.setIconSize(QSize(58, 58))
        self.setText(f"{champ.display_name[:12]}\n{champ.cost}g")
        self.setFixedSize(84, 98)
        self._apply_style(False)
        self.toggled.connect(self._apply_style)

    def _apply_style(self, checked: bool) -> None:
        c_hex = cost_color(self.champ.cost)
        if checked:
            self.setStyleSheet(
                f"""
                QToolButton {{
                    background-color: #1A3A4A;
                    border: 2.5px solid #0AC8B9;
                    border-radius: 7px;
                    color: #FFFFFF;
                    font-size: 11px;
                    font-weight: 700;
                    padding: 3px;
                }}
                """
            )
        else:
            self.setStyleSheet(
                f"""
                QToolButton {{
                    background-color: #101E34;
                    border: 1.5px solid {c_hex};
                    border-radius: 7px;
                    color: #D8CEBA;
                    font-size: 11px;
                    font-weight: 600;
                    padding: 3px;
                }}
                QToolButton:hover {{
                    background-color: #1A2F4D;
                    border-color: #F0E6D2;
                }}
                """
            )


class MainWindow(QMainWindow):
    """Primary desktop window for TFT-TOOL-V2."""

    board_mirror_finished = Signal()

    def __init__(
        self,
        config: BotConfig,
        assets: AssetRepository,
        formation: BoardFormationStore,
        engine: BotEngine,
        hotkeys: GlobalHotkeyManager,
        hud_overlay: FloatingHudOverlay,
        shop_overlay: ShopHighlightOverlay,
        pix_cache: PixmapCache,
    ) -> None:
        super().__init__()
        self.config = config
        self.assets = assets
        self.formation = formation
        self.engine = engine
        self.hotkeys = hotkeys
        self.hud_overlay = hud_overlay
        self.shop_overlay = shop_overlay
        self.pix_cache = pix_cache

        self._active_selector: QWidget | None = None
        self._champ_buttons: dict[str, ChampionCardButton] = {}
        self._cost_filter: int = 0
        self._filtered_comps: list[CompInfo] = []
        self._last_shop_matches: list[ShopSlotMatch] = []
        self._hotkey_edits: dict[str, QLineEdit] = {}

        self.setWindowTitle(f"TFT-TOOL V2 — Mùa {self.config.season}")
        logo_path = self.assets.data_dir / "logo.ico"
        if logo_path.exists():
            self.setWindowIcon(QIcon(str(logo_path)))
        self.resize(1160, 790)

        self._build_ui()
        self._connect_signals()
        self._sync_hotkey_bindings()
        self._refresh_champion_grid()
        self._refresh_selected_chips()
        self._refresh_comp_list()
        self._refresh_augments_table()
        self._refresh_board_champ_picker()
        self._refresh_overlay_state()
        self._log(
            f"Sẵn sàng | {len(self.assets.champions)} tướng, "
            f"{len(self.assets.comps)} đội hình meta, {len(self.assets.augments)} lõi nâng cấp."
        )

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(10, 10, 10, 10)
        main_lay.setSpacing(8)

        main_lay.addWidget(self._build_top_bar())

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_tab_shop(), "1. Auto Shop & Tướng")
        self.tabs.addTab(self._build_tab_meta(), "2. Đội Hình Meta")
        self.tabs.addTab(self._build_tab_augments(), "3. Lõi Nâng Cấp")
        self.tabs.addTab(self._build_tab_board(), "4. Xếp Bài (4x7)")
        self.tabs.addTab(self._build_tab_settings(), "5. Cài Đặt & Định Vị")
        main_lay.addWidget(self.tabs, stretch=1)

        # Bottom live activity log
        log_box = QGroupBox("Nhật ký hoạt động")
        log_lay = QVBoxLayout(log_box)
        log_lay.setContentsMargins(6, 4, 6, 6)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(110)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        log_lay.addWidget(self.log_view)
        main_lay.addWidget(log_box)

    def _build_top_bar(self) -> QWidget:
        bar = QFrame()
        bar.setStyleSheet(
            "QFrame { background-color: #0E1D34; border: 1px solid #47391E; border-radius: 7px; }"
            "QLabel { background: transparent; border: none; }"
        )
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(10)

        logo_lbl = QLabel()
        logo_png = self.assets.data_dir / "logo.png"
        if logo_png.exists():
            logo_lbl.setPixmap(self.pix_cache.get(logo_png, 34, 34))
            lay.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        t1 = QLabel("TFT-TOOL V2")
        t1.setStyleSheet("color: #C8AA6E; font-size: 15px; font-weight: 800;")
        self.lbl_status_mode = QLabel("TẠM DỪNG (IDLE)")
        self.lbl_status_mode.setStyleSheet("color: #8BA4C7; font-size: 11px; font-weight: 700;")
        title_col.addWidget(t1)
        title_col.addWidget(self.lbl_status_mode)
        lay.addLayout(title_col)

        lay.addSpacing(8)

        self.btn_auto = QPushButton(f"Auto Mua ({self.config.hotkey_auto.upper()})")
        self.btn_auto.setObjectName("primaryBtn")
        self.btn_auto.setCheckable(True)
        self.btn_xa = QPushButton(f"Xả Tiền ({self.config.hotkey_xa.upper()})")
        self.btn_xa.setObjectName("dangerBtn")
        self.btn_xa.setCheckable(True)
        self.btn_roll = QPushButton(f"Slow Roll ({self.config.hotkey_roll.upper()})")
        self.btn_roll.setObjectName("goldBtn")
        self.btn_roll.setCheckable(True)
        self.btn_scout = QPushButton(f"Quét / Gợi ý ({self.config.hotkey_scout.upper()})")
        self.btn_overlay = QPushButton(f"Overlay ({self.config.hotkey_overlay.upper()})")
        self.btn_overlay.setCheckable(True)
        self.btn_overlay.setChecked(self.config.overlay_visible)

        lay.addWidget(self.btn_auto)
        lay.addWidget(self.btn_xa)
        lay.addWidget(self.btn_roll)
        lay.addWidget(self.btn_scout)
        lay.addWidget(self.btn_overlay)

        lay.addStretch()

        self.chk_live_preview = QCheckBox("Quét Shop trực tiếp")
        self.chk_live_preview.setToolTip("Liên tục đọc 5 ô shop + vàng ngay cả khi IDLE để kiểm tra độ chuẩn CV")
        lay.addWidget(self.chk_live_preview)

        self.lbl_gold_top = QLabel("Vàng: --")
        self.lbl_gold_top.setStyleSheet("color: #FFB703; font-size: 14px; font-weight: 800;")
        self.lbl_stats_top = QLabel("Mua: 0 | Roll: 0")
        self.lbl_stats_top.setStyleSheet("color: #A0B4D0; font-size: 12px;")
        lay.addWidget(self.lbl_gold_top)
        lay.addWidget(self.lbl_stats_top)
        return bar

    # ------------------------------------------------------------------ Tab 1: Shop
    def _build_tab_shop(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)

        # Filter row
        filt = QHBoxLayout()
        self.shop_search = QLineEdit()
        self.shop_search.setPlaceholderText("Tìm tướng theo tên (vd: Jax, Kai'Sa, Ngộ Không)...")
        self.shop_search.setMaximumWidth(290)
        filt.addWidget(self.shop_search)

        self._cost_filter_btns: dict[int, QPushButton] = {}
        for cost, label in [(0, "Tất cả"), (1, "1g"), (2, "2g"), (3, "3g"), (4, "4g"), (5, "5g"), (7, "7g")]:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(cost == 0)
            b.setFixedWidth(56 if cost else 66)
            b.clicked.connect(lambda _=False, c=cost: self._set_cost_filter(c))
            self._cost_filter_btns[cost] = b
            filt.addWidget(b)

        filt.addStretch()
        self.btn_clear_targets = QPushButton("Bỏ chọn hết")
        filt.addWidget(self.btn_clear_targets)
        lay.addLayout(filt)

        # Selected target strip
        sel_group = QGroupBox("Tướng mục tiêu đang chọn (click để gỡ)")
        self.selected_chips_lay = QHBoxLayout(sel_group)
        self.selected_chips_lay.setSpacing(6)
        lay.addWidget(sel_group)

        # Scrollable champion portrait grid
        self.champ_scroll = QScrollArea()
        self.champ_scroll.setWidgetResizable(True)
        self.champ_grid_host = QWidget()
        self.champ_grid_lay = QGridLayout(self.champ_grid_host)
        self.champ_grid_lay.setSpacing(8)
        self.champ_grid_lay.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.champ_scroll.setWidget(self.champ_grid_host)
        lay.addWidget(self.champ_scroll, stretch=1)

        # Bottom tuning + live 5-slot telemetry strip
        bottom = QHBoxLayout()
        tune = QGroupBox("Thông số nhanh Auto Roll / Mua")
        t_lay = QHBoxLayout(tune)

        t_lay.addWidget(QLabel("Ngưỡng khớp CV:"))
        self.spin_thresh = QDoubleSpinBox()
        self.spin_thresh.setRange(0.45, 0.98)
        self.spin_thresh.setSingleStep(0.02)
        self.spin_thresh.setValue(self.config.match_threshold)
        t_lay.addWidget(self.spin_thresh)

        t_lay.addWidget(QLabel("Slow Roll giữ vàng:"))
        self.spin_slow_gold = QSpinBox()
        self.spin_slow_gold.setRange(0, 100)
        self.spin_slow_gold.setValue(self.config.slow_roll_min_gold)
        t_lay.addWidget(self.spin_slow_gold)

        t_lay.addWidget(QLabel("Xả dừng ở vàng:"))
        self.spin_xa_gold = QSpinBox()
        self.spin_xa_gold.setRange(0, 100)
        self.spin_xa_gold.setValue(self.config.roll_down_min_gold)
        t_lay.addWidget(self.spin_xa_gold)

        bottom.addWidget(tune)

        slots_box = QGroupBox("Nhận diện 5 ô cửa hàng hiện tại")
        s_lay = QHBoxLayout(slots_box)
        self._slot_labels: list[QLabel] = []
        for i in range(5):
            lbl = QLabel(f"Ô {i + 1}: --")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setMinimumWidth(110)
            lbl.setStyleSheet(
                "background-color: #101E34; border: 1px solid #2A3C58; border-radius: 5px; padding: 5px; font-size: 11px;"
            )
            self._slot_labels.append(lbl)
            s_lay.addWidget(lbl)
        bottom.addWidget(slots_box, stretch=1)
        lay.addLayout(bottom)
        return w

    # ------------------------------------------------------------------ Tab 2: Meta Comps
    def _build_tab_meta(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        top = QHBoxLayout()
        self.comp_search = QLineEdit()
        self.comp_search.setPlaceholderText("Tìm đội hình hoặc tên tướng (vd: Jax, Ashe, Seraphine)...")
        self.comp_style_combo = QComboBox()
        self.comp_style_combo.addItems(["Tất cả", "Trending", "lvl 6", "lvl 7", "lvl 8", "lvl 9"])
        self.btn_advise_comps = QPushButton("Gợi ý theo tướng đã chọn / shop (F5)")
        self.btn_advise_comps.setObjectName("goldBtn")
        top.addWidget(self.comp_search, stretch=1)
        top.addWidget(self.comp_style_combo)
        top.addWidget(self.btn_advise_comps)
        lay.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.comp_list = QListWidget()
        self.comp_list.setMinimumWidth(340)
        splitter.addWidget(self.comp_list)

        detail_wrap = QWidget()
        d_lay = QVBoxLayout(detail_wrap)
        self.lbl_comp_title = QLabel("Chọn 1 đội hình để xem chi tiết")
        self.lbl_comp_title.setStyleSheet("color: #C8AA6E; font-size: 16px; font-weight: 800;")
        self.lbl_comp_meta = QLabel("")
        self.lbl_comp_meta.setStyleSheet("color: #0AC8B9; font-weight: 600;")

        btn_row = QHBoxLayout()
        self.btn_apply_comp = QPushButton("Áp dụng đội hình này làm mục tiêu Auto Mua")
        self.btn_apply_comp.setObjectName("primaryBtn")
        self.btn_apply_comp.setEnabled(False)
        btn_row.addWidget(self.btn_apply_comp)
        btn_row.addStretch()

        self.comp_detail_scroll = QScrollArea()
        self.comp_detail_scroll.setWidgetResizable(True)
        self.comp_detail_host = QWidget()
        self.comp_detail_lay = QVBoxLayout(self.comp_detail_host)
        self.comp_detail_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.comp_detail_scroll.setWidget(self.comp_detail_host)

        d_lay.addWidget(self.lbl_comp_title)
        d_lay.addWidget(self.lbl_comp_meta)
        d_lay.addLayout(btn_row)
        d_lay.addWidget(self.comp_detail_scroll, stretch=1)
        splitter.addWidget(detail_wrap)
        splitter.setSizes([380, 720])
        lay.addWidget(splitter, stretch=1)
        return w

    # ------------------------------------------------------------------ Tab 3: Augments
    def _build_tab_augments(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        top = QHBoxLayout()
        self.aug_search = QLineEdit()
        self.aug_search.setPlaceholderText("Tra cứu Lõi Nâng Cấp theo tên Việt / Anh hoặc mô tả...")
        self.lbl_aug_count = QLabel("")
        self.lbl_aug_count.setStyleSheet("color: #C8AA6E; font-weight: 700;")
        top.addWidget(self.aug_search, stretch=1)
        top.addWidget(self.lbl_aug_count)
        lay.addLayout(top)

        self.aug_table = QTableWidget(0, 3)
        self.aug_table.setHorizontalHeaderLabels(["Tên (VI)", "Tên (EN)", "Mô tả hiệu ứng"])
        self.aug_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.aug_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.aug_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.aug_table.setWordWrap(True)
        self.aug_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.aug_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        lay.addWidget(self.aug_table, stretch=1)
        return w

    # ------------------------------------------------------------------ Tab 4: Board 4x7
    def _build_tab_board(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Tướng đang chọn để đặt:"))
        self.board_champ_combo = QComboBox()
        self.board_champ_combo.setMinimumWidth(210)
        ctrl.addWidget(self.board_champ_combo)

        self.btn_mirror_preview = QPushButton("Đảo Trái ↔ Phải (Sơ đồ)")
        self.btn_mirror_exec = QPushButton(f"Thực thi Đảo Bài In-Game ({self.config.hotkey_dao.upper()})")
        self.btn_mirror_exec.setObjectName("goldBtn")
        self.btn_cal_board = QPushButton(f"Định vị Bàn Cờ ({self.config.hotkey_dinh_vi_bc.upper()})")
        self.btn_save_board = QPushButton("Lưu vitri_tuong.json")
        self.btn_clear_board = QPushButton("Xóa bàn")

        ctrl.addWidget(self.btn_mirror_preview)
        ctrl.addWidget(self.btn_mirror_exec)
        ctrl.addWidget(self.btn_cal_board)
        ctrl.addWidget(self.btn_save_board)
        ctrl.addWidget(self.btn_clear_board)
        ctrl.addStretch()
        lay.addLayout(ctrl)

        self.hex_board = HexBoardWidget(self.assets, self.formation, self.pix_cache)
        lay.addWidget(self.hex_board, stretch=1)

        opt = QHBoxLayout()
        self.chk_overlay_hex = QCheckBox("Hiển thị lưới 4x7 + tên tướng lên Overlay trong game")
        self.chk_overlay_hex.setChecked(self.config.overlay_show_hex_grid)
        self.lbl_board_coords = QLabel()
        self._update_board_coords_label()
        opt.addWidget(self.chk_overlay_hex)
        opt.addStretch()
        opt.addWidget(self.lbl_board_coords)
        lay.addLayout(opt)
        return w

    # ------------------------------------------------------------------ Tab 5: Settings
    def _build_tab_settings(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setSpacing(10)

        # Calibration group
        cal_grp = QGroupBox("Định vị màn hình & Cắt mẫu tướng")
        cal_lay = QVBoxLayout(cal_grp)

        cal_btns = QHBoxLayout()
        self.btn_f7 = QPushButton(f"Định vị Cửa Hàng ({self.config.hotkey_dinh_vi.upper()})")
        self.btn_f7.setObjectName("primaryBtn")
        self.btn_f8 = QPushButton(f"Định vị Vàng ({self.config.hotkey_dinh_vi_vang.upper()})")
        self.btn_f8.setObjectName("primaryBtn")
        self.btn_f11 = QPushButton(f"Định vị Bàn Cờ ({self.config.hotkey_dinh_vi_bc.upper()})")
        self.btn_f6 = QPushButton(f"Cắt Mẫu Tướng Mới ({self.config.hotkey_cat.upper()})")
        self.btn_f6.setObjectName("goldBtn")
        cal_btns.addWidget(self.btn_f7)
        cal_btns.addWidget(self.btn_f8)
        cal_btns.addWidget(self.btn_f11)
        cal_btns.addWidget(self.btn_f6)
        cal_lay.addLayout(cal_btns)

        res_row = QHBoxLayout()
        res_row.addWidget(QLabel("Preset độ phân giải:"))
        self.res_combo = QComboBox()
        self.res_combo.addItems(["1920x1080", "2560x1440", "1600x900", "1366x768"])
        idx = self.res_combo.findText(self.config.resolution)
        if idx >= 0:
            self.res_combo.setCurrentIndex(idx)
        self.btn_apply_res = QPushButton("Áp dụng tọa độ theo độ phân giải")
        self.lbl_roi_summary = QLabel()
        self._update_roi_summary_label()
        res_row.addWidget(self.res_combo)
        res_row.addWidget(self.btn_apply_res)
        res_row.addSpacing(12)
        res_row.addWidget(self.lbl_roi_summary, stretch=1)
        cal_lay.addLayout(res_row)
        lay.addWidget(cal_grp)

        # Hotkeys & Timing side-by-side
        mid = QHBoxLayout()

        hk_grp = QGroupBox("Phím tắt toàn cục (Hotkeys)")
        hk_form = QFormLayout(hk_grp)
        hk_fields = [
            ("hotkey_auto", "Bật/Tắt Auto Mua:"),
            ("hotkey_xa", "Bật/Tắt Xả Tiền (Roll-Down):"),
            ("hotkey_roll", "Bật/Tắt Slow Roll:"),
            ("hotkey_scout", "Quét Shop & Gợi ý Bài:"),
            ("hotkey_cat", "Cắt mẫu tướng mới:"),
            ("hotkey_dinh_vi", "Định vị Cửa Hàng:"),
            ("hotkey_dinh_vi_vang", "Định vị Vàng:"),
            ("hotkey_overlay", "Ẩn/Hiện Overlay:"),
            ("hotkey_dao", "Đảo Bài 4x7:"),
            ("hotkey_dinh_vi_bc", "Định vị Bàn Cờ:"),
            ("roll_key", "Phím Roll trong game:"),
        ]
        for field_name, label in hk_fields:
            ed = QLineEdit(str(getattr(self.config, field_name)))
            ed.setMaximumWidth(120)
            self._hotkey_edits[field_name] = ed
            hk_form.addRow(label, ed)
        self.btn_save_hotkeys = QPushButton("Lưu & Áp dụng Phím Tắt")
        self.btn_save_hotkeys.setObjectName("primaryBtn")
        hk_form.addRow("", self.btn_save_hotkeys)
        mid.addWidget(hk_grp)

        timing_grp = QGroupBox("Tốc độ, An toàn & Overlay")
        tf = QFormLayout(timing_grp)
        self.spin_scan_ms = QSpinBox()
        self.spin_scan_ms.setRange(25, 1000)
        self.spin_scan_ms.setValue(self.config.scan_interval_ms)
        self.spin_buy_ms = QSpinBox()
        self.spin_buy_ms.setRange(20, 500)
        self.spin_buy_ms.setValue(self.config.buy_click_delay_ms)
        self.spin_roll_ms = QSpinBox()
        self.spin_roll_ms.setRange(80, 1500)
        self.spin_roll_ms.setValue(self.config.roll_delay_ms)
        self.spin_gold_thresh = QDoubleSpinBox()
        self.spin_gold_thresh.setRange(0.40, 0.98)
        self.spin_gold_thresh.setSingleStep(0.02)
        self.spin_gold_thresh.setValue(self.config.gold_match_threshold)
        self.spin_opacity = QDoubleSpinBox()
        self.spin_opacity.setRange(0.35, 1.0)
        self.spin_opacity.setSingleStep(0.05)
        self.spin_opacity.setValue(self.config.overlay_opacity)

        self.chk_focus = QCheckBox("Chỉ gửi click/phím khi đang focus cửa sổ League of Legends")
        self.chk_focus.setChecked(self.config.require_game_focus)
        self.chk_sound = QCheckBox("Phát âm thanh phản hồi (select/deselect)")
        self.chk_sound.setChecked(self.config.play_sounds)
        self.chk_shop_boxes = QCheckBox("Vẽ khung highlight quanh tướng mục tiêu trong Shop")
        self.chk_shop_boxes.setChecked(self.config.overlay_show_shop_boxes)

        tf.addRow("Chu kỳ quét Shop (ms):", self.spin_scan_ms)
        tf.addRow("Độ trễ sau mỗi lần mua (ms):", self.spin_buy_ms)
        tf.addRow("Độ trễ giữa các lần Roll (ms):", self.spin_roll_ms)
        tf.addRow("Ngưỡng OCR chữ số vàng:", self.spin_gold_thresh)
        tf.addRow("Độ trong suốt Overlay:", self.spin_opacity)
        tf.addRow(self.chk_focus)
        tf.addRow(self.chk_sound)
        tf.addRow(self.chk_shop_boxes)

        self.btn_save_settings = QPushButton("Lưu toàn bộ cài đặt")
        self.btn_save_settings.setObjectName("goldBtn")
        tf.addRow("", self.btn_save_settings)
        mid.addWidget(timing_grp)
        lay.addLayout(mid)

        # Assets management
        asset_grp = QGroupBox("Dữ liệu & Assets")
        a_lay = QHBoxLayout(asset_grp)
        self.btn_import_pak = QPushButton("Import / Giải nén data.pak...")
        self.btn_reload_assets = QPushButton("Nạp lại Templates & Meta JSON")
        self.btn_open_data_dir = QPushButton("Mở thư mục data/")
        a_lay.addWidget(self.btn_import_pak)
        a_lay.addWidget(self.btn_reload_assets)
        a_lay.addWidget(self.btn_open_data_dir)
        a_lay.addStretch()
        lay.addWidget(asset_grp)
        lay.addStretch()

        scroll.setWidget(host)
        return scroll

    # ------------------------------------------------------------------ Signals
    def _connect_signals(self) -> None:
        # Engine signals
        self.engine.mode_changed.connect(self._on_mode_changed)
        self.engine.shop_updated.connect(self._on_shop_updated)
        self.engine.gold_updated.connect(self._on_gold_updated)
        self.engine.stats_updated.connect(self._on_stats_updated)
        self.engine.log_message.connect(self._log)

        # Global hotkeys
        self.hotkeys.triggered.connect(self._on_hotkey_triggered)

        # Overlay HUD signals
        self.hud_overlay.request_mode_toggle.connect(self._toggle_mode_by_name)
        self.hud_overlay.request_hide.connect(self._toggle_overlay)
        self.hud_overlay.position_changed.connect(self._on_hud_moved)

        # Top bar buttons
        self.btn_auto.clicked.connect(lambda: self.engine.toggle_mode(BotMode.AUTO_BUY))
        self.btn_xa.clicked.connect(lambda: self.engine.toggle_mode(BotMode.ROLL_DOWN))
        self.btn_roll.clicked.connect(lambda: self.engine.toggle_mode(BotMode.SLOW_ROLL))
        self.btn_scout.clicked.connect(self._run_scout_and_advise)
        self.btn_overlay.clicked.connect(self._toggle_overlay)
        self.chk_live_preview.toggled.connect(self.engine.set_live_preview)

        # Tab 1
        self.shop_search.textChanged.connect(lambda _: self._refresh_champion_grid())
        self.btn_clear_targets.clicked.connect(self._clear_targets)
        self.spin_thresh.valueChanged.connect(self._on_quick_tuning_changed)
        self.spin_slow_gold.valueChanged.connect(self._on_quick_tuning_changed)
        self.spin_xa_gold.valueChanged.connect(self._on_quick_tuning_changed)

        # Tab 2
        self.comp_search.textChanged.connect(lambda _: self._refresh_comp_list())
        self.comp_style_combo.currentTextChanged.connect(lambda _: self._refresh_comp_list())
        self.comp_list.currentRowChanged.connect(self._on_comp_selected)
        self.btn_apply_comp.clicked.connect(self._apply_selected_comp)
        self.btn_advise_comps.clicked.connect(self._run_scout_and_advise)

        # Tab 3
        self.aug_search.textChanged.connect(lambda _: self._refresh_augments_table())

        # Tab 4
        self.board_champ_combo.currentIndexChanged.connect(self._on_board_champ_picked)
        self.hex_board.formation_changed.connect(self._on_formation_changed)
        self.btn_mirror_preview.clicked.connect(self._mirror_board_preview)
        self.btn_mirror_exec.clicked.connect(self._run_board_mirror_async)
        self.btn_cal_board.clicked.connect(self._start_board_calibration)
        self.btn_save_board.clicked.connect(self._save_board)
        self.btn_clear_board.clicked.connect(self._clear_board)
        self.chk_overlay_hex.toggled.connect(self._on_overlay_hex_toggled)
        self.board_mirror_finished.connect(self.hex_board.update)

        # Tab 5
        self.btn_f7.clicked.connect(lambda: self._start_roi_selection("shop"))
        self.btn_f8.clicked.connect(lambda: self._start_roi_selection("gold"))
        self.btn_f11.clicked.connect(self._start_board_calibration)
        self.btn_f6.clicked.connect(lambda: self._start_roi_selection("template"))
        self.btn_apply_res.clicked.connect(self._apply_resolution_preset)
        self.btn_save_hotkeys.clicked.connect(self._save_hotkeys)
        self.btn_save_settings.clicked.connect(self._save_settings)
        self.btn_import_pak.clicked.connect(self._import_pak_dialog)
        self.btn_reload_assets.clicked.connect(self._reload_all_assets)
        self.btn_open_data_dir.clicked.connect(lambda: os.startfile(str(self.assets.data_dir)))

    # ------------------------------------------------------------------ Hotkeys
    def _sync_hotkey_bindings(self) -> None:
        self.hotkeys.set_bindings(
            {
                "hotkey_auto": self.config.hotkey_auto,
                "hotkey_xa": self.config.hotkey_xa,
                "hotkey_roll": self.config.hotkey_roll,
                "hotkey_scout": self.config.hotkey_scout,
                "hotkey_cat": self.config.hotkey_cat,
                "hotkey_dinh_vi": self.config.hotkey_dinh_vi,
                "hotkey_dinh_vi_vang": self.config.hotkey_dinh_vi_vang,
                "hotkey_overlay": self.config.hotkey_overlay,
                "hotkey_dao": self.config.hotkey_dao,
                "hotkey_dinh_vi_bc": self.config.hotkey_dinh_vi_bc,
            }
        )

    def _on_hotkey_triggered(self, action: str) -> None:
        if action == "hotkey_auto":
            self.engine.toggle_mode(BotMode.AUTO_BUY)
        elif action == "hotkey_xa":
            self.engine.toggle_mode(BotMode.ROLL_DOWN)
        elif action == "hotkey_roll":
            self.engine.toggle_mode(BotMode.SLOW_ROLL)
        elif action == "hotkey_scout":
            self._run_scout_and_advise()
        elif action == "hotkey_cat":
            self._start_roi_selection("template")
        elif action == "hotkey_dinh_vi":
            self._start_roi_selection("shop")
        elif action == "hotkey_dinh_vi_vang":
            self._start_roi_selection("gold")
        elif action == "hotkey_overlay":
            self._toggle_overlay()
        elif action == "hotkey_dao":
            self._run_board_mirror_async()
        elif action == "hotkey_dinh_vi_bc":
            self._start_board_calibration()

    # ------------------------------------------------------------------ Engine Updates
    def _toggle_mode_by_name(self, name: str) -> None:
        try:
            self.engine.toggle_mode(BotMode(name))
        except ValueError:
            pass

    def _on_mode_changed(self, mode_val: str) -> None:
        mode = BotMode(mode_val)
        self.lbl_status_mode.setText(self.engine.mode_label(mode))
        self.btn_auto.setChecked(mode == BotMode.AUTO_BUY)
        self.btn_xa.setChecked(mode == BotMode.ROLL_DOWN)
        self.btn_roll.setChecked(mode == BotMode.SLOW_ROLL)
        self.hud_overlay.update_mode(mode_val)

    def _on_shop_updated(self, matches: list[ShopSlotMatch]) -> None:
        self._last_shop_matches = list(matches)
        self.shop_overlay.set_matches(matches)
        slot_map = {m.slot_idx: m for m in matches}
        target_set = {canonical_champ_key(k) for k in self.config.selected_targets}

        for i in range(5):
            lbl = self._slot_labels[i]
            m = slot_map.get(i)
            if m is None:
                lbl.setText(f"Ô {i + 1}: --")
                lbl.setStyleSheet(
                    "background-color: #101E34; border: 1px solid #2A3C58; border-radius: 5px; padding: 5px; font-size: 11px; color: #7C92B0;"
                )
            else:
                is_t = m.champ_key in target_set
                border = "#0AC8B9" if is_t else cost_color(m.cost)
                bg = "#133A42" if is_t else "#15253E"
                lbl.setText(f"Ô {i + 1}: {m.display_name}\n{int(m.score * 100)}%")
                lbl.setStyleSheet(
                    f"background-color: {bg}; border: 1.5px solid {border}; border-radius: 5px; padding: 4px; font-size: 11px; font-weight: 700; color: #FFFFFF;"
                )

    def _on_gold_updated(self, gold: int | None, conf: float) -> None:
        if gold is None:
            self.lbl_gold_top.setText("Vàng: --")
        else:
            self.lbl_gold_top.setText(f"Vàng: {gold}g")
        self.hud_overlay.update_gold(gold, conf)

    def _on_stats_updated(self, bought: int, rolls: int) -> None:
        self.lbl_stats_top.setText(f"Mua: {bought} | Roll: {rolls}")
        self.hud_overlay.update_stats(bought, rolls)

    # ------------------------------------------------------------------ Tab 1 Logic
    def _set_cost_filter(self, cost: int) -> None:
        self._cost_filter = cost
        for c, btn in self._cost_filter_btns.items():
            btn.setChecked(c == cost)
        self._refresh_champion_grid()

    def _refresh_champion_grid(self) -> None:
        while self.champ_grid_lay.count():
            item = self.champ_grid_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._champ_buttons.clear()

        query = self.shop_search.text().strip().lower()
        selected_set = {canonical_champ_key(k) for k in self.config.selected_targets}

        champs = [
            c
            for c in self.assets.sorted_champions()
            if (self._cost_filter == 0 or c.cost == self._cost_filter)
            and (not query or query in c.display_name.lower() or query in c.key)
        ]

        cols = 11
        for idx, champ in enumerate(champs):
            btn = ChampionCardButton(champ, self.pix_cache)
            btn.blockSignals(True)
            btn.setChecked(champ.key in selected_set)
            btn.blockSignals(False)
            btn._apply_style(btn.isChecked())
            btn.toggled.connect(lambda checked, k=champ.key: self._on_champ_toggled(k, checked))
            self._champ_buttons[champ.key] = btn
            self.champ_grid_lay.addWidget(btn, idx // cols, idx % cols)

    def _on_champ_toggled(self, key: str, checked: bool) -> None:
        cur = [canonical_champ_key(k) for k in self.config.selected_targets]
        if checked and key not in cur:
            cur.append(key)
            self.assets.play_sound("select", self.config.play_sounds)
        elif not checked and key in cur:
            cur.remove(key)
            self.assets.play_sound("deselect", self.config.play_sounds)
        self.config.selected_targets = cur
        self.config.active_comp_key = ""
        self.config.save()
        self._refresh_selected_chips()
        self._refresh_overlay_targets()

    def _clear_targets(self) -> None:
        self.config.selected_targets = []
        self.config.active_comp_key = ""
        self.config.save()
        for btn in self._champ_buttons.values():
            btn.blockSignals(True)
            btn.setChecked(False)
            btn.blockSignals(False)
            btn._apply_style(False)
        self._refresh_selected_chips()
        self._refresh_overlay_targets()

    def _refresh_selected_chips(self) -> None:
        while self.selected_chips_lay.count():
            item = self.selected_chips_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not self.config.selected_targets:
            lbl = QLabel("Chưa có tướng mục tiêu. Click vào tướng bên dưới hoặc chọn 1 đội hình ở Tab 2.")
            lbl.setStyleSheet("color: #7D90AD; font-style: italic;")
            self.selected_chips_lay.addWidget(lbl)
            self.selected_chips_lay.addStretch()
            return

        for key in self.config.selected_targets:
            champ = self.assets.get_champion(key)
            name = champ.display_name if champ else key
            c_col = cost_color(champ.cost if champ else 1)
            chip = QPushButton(f"{name} ×")
            chip.setStyleSheet(
                f"background-color: #162B45; border: 1.5px solid {c_col}; border-radius: 12px; padding: 3px 10px; font-size: 12px;"
            )
            chip.clicked.connect(lambda _=False, k=key: self._remove_target(k))
            self.selected_chips_lay.addWidget(chip)
        self.selected_chips_lay.addStretch()

    def _remove_target(self, key: str) -> None:
        if key in self._champ_buttons:
            self._champ_buttons[key].setChecked(False)
        else:
            self._on_champ_toggled(key, False)

    def _on_quick_tuning_changed(self) -> None:
        self.config.match_threshold = float(self.spin_thresh.value())
        self.config.slow_roll_min_gold = int(self.spin_slow_gold.value())
        self.config.roll_down_min_gold = int(self.spin_xa_gold.value())
        self.config.save()

    # ------------------------------------------------------------------ Tab 2 Meta Comps
    def _refresh_comp_list(self, custom_ranked: list[tuple[CompInfo, float, int]] | None = None) -> None:
        self.comp_list.clear()
        self._filtered_comps = []

        if custom_ranked is not None:
            for comp, _score, overlap in custom_ranked:
                self._filtered_comps.append(comp)
                tag = f"[Khớp {overlap}] " if overlap else ""
                trend = "🔥 " if comp.is_trending else ""
                self.comp_list.addItem(
                    QListWidgetItem(f"{tag}{trend}{comp.title}  |  {comp.avg_place}  ({comp.play_style})")
                )
        else:
            q = self.comp_search.text().strip().lower()
            style = self.comp_style_combo.currentText()
            for comp in self.assets.comps:
                if style == "Trending" and not comp.is_trending:
                    continue
                elif style not in ("Tất cả", "Trending") and style.lower() not in comp.play_style.lower():
                    continue
                if q:
                    hay = (comp.title + " " + " ".join(comp.champs)).lower()
                    if q not in hay:
                        continue
                self._filtered_comps.append(comp)
                trend = "🔥 " if comp.is_trending else ""
                self.comp_list.addItem(
                    QListWidgetItem(f"{trend}{comp.title}  |  {comp.avg_place}  ({comp.play_style}, {comp.count:,} trận)")
                )

        if self._filtered_comps:
            self.comp_list.setCurrentRow(0)
        else:
            self.btn_apply_comp.setEnabled(False)

    def _on_comp_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._filtered_comps):
            self.btn_apply_comp.setEnabled(False)
            return
        comp = self._filtered_comps[row]
        self.btn_apply_comp.setEnabled(True)
        self.lbl_comp_title.setText(comp.title)
        self.lbl_comp_meta.setText(
            f"Top trung bình: {comp.avg_place}  |  Lối chơi: {comp.play_style or 'Flex'}  |  Mẫu: {comp.count:,} trận"
        )

        while self.comp_detail_lay.count():
            item = self.comp_detail_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        for raw_key in comp.champs:
            ck = canonical_champ_key(raw_key)
            champ = self.assets.get_champion(ck)
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background-color: #101F36; border: 1px solid #263B59; border-radius: 6px; }"
                "QLabel { border: none; background: transparent; }"
            )
            r_lay = QHBoxLayout(card)
            r_lay.setContentsMargins(8, 6, 8, 6)

            ico = QLabel()
            ico.setFixedSize(46, 46)
            c_col = cost_color(champ.cost if champ else 1)
            ico.setStyleSheet(f"border: 2px solid {c_col}; border-radius: 6px;")
            ico.setPixmap(self.pix_cache.get(champ.icon_path if champ else None, 42, 42))
            r_lay.addWidget(ico)

            name_lbl = QLabel(
                f"<b>{champ.display_name if champ else raw_key}</b><br>"
                f"<span style='color:{c_col};'>{champ.cost if champ else '?'} Vàng</span>"
            )
            name_lbl.setMinimumWidth(140)
            r_lay.addWidget(name_lbl)

            # BIS items from comp override or fallback item_builds.json
            bis_items = comp.items.get(ck) or (champ.recommended_items if champ else [])
            if bis_items:
                for it_name in bis_items[:3]:
                    ip = self.assets.resolve_item_icon(it_name)
                    it_lbl = QLabel()
                    it_lbl.setFixedSize(34, 34)
                    it_lbl.setStyleSheet("border: 1px solid #785A28; border-radius: 4px;")
                    it_lbl.setPixmap(self.pix_cache.get(ip, 32, 32))
                    it_lbl.setToolTip(it_name)
                    r_lay.addWidget(it_lbl)
                r_lay.addWidget(QLabel("  " + " + ".join(bis_items[:3])))
            r_lay.addStretch()
            self.comp_detail_lay.addWidget(card)

    def _apply_selected_comp(self) -> None:
        row = self.comp_list.currentRow()
        if row < 0 or row >= len(self._filtered_comps):
            return
        comp = self._filtered_comps[row]
        keys = [canonical_champ_key(c) for c in comp.champs]
        self.config.selected_targets = list(dict.fromkeys(keys))
        self.config.active_comp_key = comp.cluster_key or comp.title
        self.config.save()

        self._refresh_champion_grid()
        self._refresh_selected_chips()
        self._refresh_overlay_targets()
        self._refresh_board_champ_picker()
        self.assets.play_sound("select", self.config.play_sounds)
        self._log(f"Đã áp dụng đội hình '{comp.title}' ({len(self.config.selected_targets)} tướng mục tiêu).")

    def _run_scout_and_advise(self) -> None:
        matches, gold, _ = self.engine.scan_once_full()
        shop_keys = [m.champ_key for m in matches]
        seed_keys = list(dict.fromkeys(self.config.selected_targets + shop_keys))
        ranked = self.assets.recommend_comps(seed_keys, top_n=12)
        self._refresh_comp_list(custom_ranked=ranked)
        self.tabs.setCurrentIndex(1)
        shop_txt = ", ".join(m.display_name for m in matches) if matches else "trống/không khớp"
        self._log(f"Scout (F5) | Shop: [{shop_txt}] | Vàng: {gold if gold is not None else '--'} | Đã xếp hạng đội hình gợi ý.")

    # ------------------------------------------------------------------ Tab 3 Augments
    def _refresh_augments_table(self) -> None:
        q = self.aug_search.text().strip().lower()
        rows = [
            a
            for a in self.assets.augments
            if not q or q in a.name.lower() or q in a.en_name.lower() or q in a.desc.lower()
        ]
        self.lbl_aug_count.setText(f"{len(rows)} / {len(self.assets.augments)} lõi")
        self.aug_table.setRowCount(len(rows))
        for i, aug in enumerate(rows):
            self.aug_table.setItem(i, 0, QTableWidgetItem(aug.name))
            self.aug_table.setItem(i, 1, QTableWidgetItem(aug.en_name))
            self.aug_table.setItem(i, 2, QTableWidgetItem(aug.desc))
        self.aug_table.resizeRowsToContents()

    # ------------------------------------------------------------------ Tab 4 Board 4x7
    def _refresh_board_champ_picker(self) -> None:
        self.board_champ_combo.clear()
        priority = [self.assets.get_champion(k) for k in self.config.selected_targets]
        seen: set[str] = set()
        for c in priority:
            if c and c.key not in seen:
                seen.add(c.key)
                self.board_champ_combo.addItem(f"★ {c.display_name} ({c.cost}g)", c.key)
        for c in self.assets.sorted_champions():
            if c.key not in seen:
                self.board_champ_combo.addItem(f"{c.display_name} ({c.cost}g)", c.key)
        self._on_board_champ_picked()

    def _on_board_champ_picked(self) -> None:
        self.hex_board.set_active_champion(self.board_champ_combo.currentData())

    def _on_formation_changed(self) -> None:
        self.shop_overlay.update()

    def _mirror_board_preview(self) -> None:
        self.formation.mirror_horizontal()
        self.formation.save()
        self.hex_board.update()
        self.shop_overlay.update()
        self._log("Đã đảo sơ đồ bàn cờ Trái ↔ Phải và lưu vitri_tuong.json.")

    def _run_board_mirror_async(self) -> None:
        def _worker() -> None:
            self.engine.execute_board_mirror()
            self.board_mirror_finished.emit()

        threading.Thread(target=_worker, name="BoardMirrorThread", daemon=True).start()

    def _save_board(self) -> None:
        self.formation.save()
        self._log(f"Đã lưu {len(self.formation.positions)} vị trí tướng vào vitri_tuong.json.")

    def _clear_board(self) -> None:
        self.formation.positions.clear()
        self.formation.save()
        self.hex_board.update()
        self.shop_overlay.update()
        self._log("Đã xóa sơ đồ bàn cờ.")

    def _on_overlay_hex_toggled(self, checked: bool) -> None:
        self.config.overlay_show_hex_grid = bool(checked)
        self.config.save()
        self.shop_overlay.update()

    def _update_board_coords_label(self) -> None:
        self.lbl_board_coords.setText(
            f"Tọa độ bàn: start=({self.config.start_x}, {self.config.start_y}), hex=({self.config.hex_w}x{self.config.hex_h})"
        )

    # ------------------------------------------------------------------ Calibration & F6
    def _start_roi_selection(self, mode: str) -> None:
        # Pause active bot while calibrating
        if self.engine.mode != BotMode.IDLE:
            self.engine.set_mode(BotMode.IDLE)
        img, mon = self.engine.capture.grab_primary()
        if img is None:
            self._log("Không thể chụp màn hình để định vị.")
            return
        sel = RegionSelectorOverlay(
            screenshot_bgr=img,
            monitor=mon,
            mode=mode,
            gold_reader=self.engine.gold_reader,
            gold_threshold=self.config.gold_match_threshold,
        )
        sel.region_selected.connect(lambda x, y, w, h, crop: self._on_roi_picked(mode, x, y, w, h, crop))
        sel.cancelled.connect(lambda: self._log("Đã hủy định vị."))
        self._active_selector = sel
        sel.show()
        sel.raise_()
        sel.activateWindow()

    def _on_roi_picked(self, mode: str, x: int, y: int, w: int, h: int, crop) -> None:
        self._active_selector = None
        if mode == "shop":
            self.config.vung_cua_hang = [x, y, w, h]
            self.config.save()
            self._update_roi_summary_label()
            self._log(f"Đã lưu vùng Cửa Hàng (F7): [{x}, {y}, {w}, {h}]")
        elif mode == "gold":
            self.config.vung_vang = [x, y, w, h]
            self.config.save()
            self._update_roi_summary_label()
            self._log(f"Đã lưu vùng Vàng (F8): [{x}, {y}, {w}, {h}]")
        elif mode == "template" and crop is not None:
            dlg = SaveTemplateDialog(crop, self)
            if dlg.exec() == SaveTemplateDialog.DialogCode.Accepted:
                cost, name = dlg.values()
                if not name:
                    QMessageBox.warning(self, "Thiếu tên", "Hãy nhập tên tướng để lưu mẫu.")
                    return
                try:
                    out = self.assets.save_new_shop_template(crop, cost, name)
                    self.engine.reload_templates()
                    self._refresh_champion_grid()
                    self._refresh_board_champ_picker()
                    self._log(f"Đã lưu mẫu tướng mới (F6): {out.name}")
                except Exception as exc:
                    QMessageBox.critical(self, "Lỗi lưu mẫu", str(exc))

    def _start_board_calibration(self) -> None:
        if self.engine.mode != BotMode.IDLE:
            self.engine.set_mode(BotMode.IDLE)
        img, mon = self.engine.capture.grab_primary()
        if img is None:
            self._log("Không thể chụp màn hình để định vị bàn cờ.")
            return
        cal = BoardGridCalibratorOverlay(
            screenshot_bgr=img,
            monitor=mon,
            start_x=self.config.start_x,
            start_y=self.config.start_y,
            hex_w=self.config.hex_w,
            hex_h=self.config.hex_h,
        )
        cal.calibrated.connect(self._on_board_calibrated)
        cal.cancelled.connect(lambda: self._log("Đã hủy định vị bàn cờ."))
        self._active_selector = cal
        cal.show()
        cal.raise_()
        cal.activateWindow()

    def _on_board_calibrated(self, sx: int, sy: int, hw: int, hh: int) -> None:
        self._active_selector = None
        self.config.start_x = sx
        self.config.start_y = sy
        self.config.hex_w = hw
        self.config.hex_h = hh
        self.config.save()
        self._update_board_coords_label()
        self._update_roi_summary_label()
        self.shop_overlay.update()
        self._log(f"Đã lưu tọa độ Bàn Cờ (F11): start=({sx}, {sy}), hex=({hw}x{hh})")

    # ------------------------------------------------------------------ Overlay & Settings
    def _toggle_overlay(self) -> None:
        self.config.overlay_visible = not self.config.overlay_visible
        self.config.save()
        self._refresh_overlay_state()

    def _refresh_overlay_state(self) -> None:
        vis = self.config.overlay_visible
        self.btn_overlay.setChecked(vis)
        if vis:
            self.hud_overlay.show()
            self.shop_overlay.show()
        else:
            self.hud_overlay.hide()
            self.shop_overlay.hide()
        self._refresh_overlay_targets()

    def _refresh_overlay_targets(self) -> None:
        active_comp: CompInfo | None = None
        if self.config.active_comp_key:
            for c in self.assets.comps:
                if c.cluster_key == self.config.active_comp_key or c.title == self.config.active_comp_key:
                    active_comp = c
                    break
        self.hud_overlay.refresh_targets(active_comp)
        self.shop_overlay.update()

    def _on_hud_moved(self, x: int, y: int) -> None:
        self.config.overlay_pos = [x, y]
        self.config.save()

    def _update_roi_summary_label(self) -> None:
        self.lbl_roi_summary.setText(
            f"Shop: {self.config.vung_cua_hang}  |  Vàng: {self.config.vung_vang}"
        )

    def _apply_resolution_preset(self) -> None:
        res_text = self.res_combo.currentText()
        w_s, h_s = res_text.split("x")
        self.config.apply_resolution_preset(int(w_s), int(h_s))
        self.config.save()
        self._update_roi_summary_label()
        self._update_board_coords_label()
        self.shop_overlay.update()
        self._log(f"Đã quy đổi tọa độ ROI & bàn cờ theo độ phân giải {res_text}.")

    def _save_hotkeys(self) -> None:
        for field_name, ed in self._hotkey_edits.items():
            val = ed.text().strip().lower()
            if val:
                setattr(self.config, field_name, val)
        self.config.hotkey_ai = self.config.hotkey_scout
        self.config.save()
        self._sync_hotkey_bindings()
        self.btn_auto.setText(f"Auto Mua ({self.config.hotkey_auto.upper()})")
        self.btn_xa.setText(f"Xả Tiền ({self.config.hotkey_xa.upper()})")
        self.btn_roll.setText(f"Slow Roll ({self.config.hotkey_roll.upper()})")
        self.btn_scout.setText(f"Quét / Gợi ý ({self.config.hotkey_scout.upper()})")
        self.btn_overlay.setText(f"Overlay ({self.config.hotkey_overlay.upper()})")
        self._log("Đã lưu và áp dụng bảng phím tắt mới.")

    def _save_settings(self) -> None:
        self.config.scan_interval_ms = int(self.spin_scan_ms.value())
        self.config.buy_click_delay_ms = int(self.spin_buy_ms.value())
        self.config.roll_delay_ms = int(self.spin_roll_ms.value())
        self.config.gold_match_threshold = float(self.spin_gold_thresh.value())
        self.config.overlay_opacity = float(self.spin_opacity.value())
        self.config.require_game_focus = bool(self.chk_focus.isChecked())
        self.config.play_sounds = bool(self.chk_sound.isChecked())
        self.config.overlay_show_shop_boxes = bool(self.chk_shop_boxes.isChecked())
        self.config.save()
        self.hud_overlay.setWindowOpacity(self.config.overlay_opacity)
        self.shop_overlay.update()
        self._log("Đã lưu toàn bộ cấu hình vào bot_config.json.")

    def _import_pak_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Chọn file data.pak", str(self.assets.data_dir), "PAK Archive (*.pak *.zip)"
        )
        if not path_str:
            return
        try:
            ok, skipped = self.assets.import_from_pak(Path(path_str))
            self.pix_cache.clear()
            self.engine.reload_templates()
            self._refresh_champion_grid()
            self._refresh_board_champ_picker()
            self._log(f"Đã import data.pak: {ok} file hợp lệ, bỏ qua {skipped} file.")
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi Import", str(exc))

    def _reload_all_assets(self) -> None:
        self.assets.reload()
        self.pix_cache.clear()
        self.engine.reload_templates()
        self._refresh_champion_grid()
        self._refresh_comp_list()
        self._refresh_augments_table()
        self._refresh_board_champ_picker()
        self._log("Đã nạp lại toàn bộ assets & dữ liệu meta.")

    # ------------------------------------------------------------------ Logging & Shutdown
    def _log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{ts}] {msg}")

    def closeEvent(self, event) -> None:
        self.hotkeys.stop()
        self.engine.stop()
        self.hud_overlay.close()
        self.shop_overlay.close()
        if self._active_selector is not None:
            self._active_selector.close()
        self.config.save()
        super().closeEvent(event)
