from __future__ import annotations

import threading
import time
from enum import Enum

from PySide6.QtCore import QObject, Signal

from ..assets import AssetRepository
from ..config import BoardFormationStore, BotConfig, canonical_champ_key
from ..vision import GoldReader, HexBoardGrid, ScreenCapture, ShopDetector, ShopSlotMatch
from .win32_input import Win32Input


class BotMode(str, Enum):
    IDLE = "IDLE"
    AUTO_BUY = "AUTO_BUY"      # F2: watch shop & auto-buy targets
    ROLL_DOWN = "ROLL_DOWN"    # F3: buy targets + roll until roll_down_min_gold
    SLOW_ROLL = "SLOW_ROLL"    # F4: buy targets + roll only while gold > slow_roll_min_gold


class BotEngine(QObject):
    """Background CV + Win32 automation loop driving Auto-Buy, Roll-Down, Slow-Roll, and Board Flip."""

    mode_changed = Signal(str)
    shop_updated = Signal(list)          # list[ShopSlotMatch]
    gold_updated = Signal(object, float) # int | None, confidence
    stats_updated = Signal(int, int)     # bought_count, roll_count
    log_message = Signal(str)

    def __init__(
        self,
        config: BotConfig,
        assets: AssetRepository,
        formation: BoardFormationStore,
    ) -> None:
        super().__init__()
        self.config = config
        self.assets = assets
        self.formation = formation

        self.capture = ScreenCapture()
        self.shop_detector = ShopDetector(assets)
        self.gold_reader = GoldReader(assets)
        self.win32 = Win32Input(jitter_px=2)

        self._lock = threading.Lock()
        self._mode: BotMode = BotMode.IDLE
        self._running = False
        self._thread: threading.Thread | None = None
        self._slot_lockout_until: dict[int, float] = {}
        self._last_roll_at: float = 0.0
        self._last_gold: int | None = None
        self._last_gold_conf: float = 0.0
        self._bought_count: int = 0
        self._roll_count: int = 0
        self._live_preview_enabled: bool = False

    @property
    def mode(self) -> BotMode:
        with self._lock:
            return self._mode

    def set_live_preview(self, enabled: bool) -> None:
        with self._lock:
            self._live_preview_enabled = bool(enabled)

    def reload_templates(self) -> None:
        n_shop = self.shop_detector.reload_templates()
        n_dig = self.gold_reader.reload_templates()
        self.log_message.emit(f"Đã nạp lại {n_shop} mẫu tướng & {n_dig} mẫu chữ số vàng.")

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="TFTBotEngine", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.set_mode(BotMode.IDLE)
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        self.win32.release_all()
        self.capture.close()

    def set_mode(self, new_mode: BotMode) -> None:
        with self._lock:
            if self._mode == new_mode:
                return
            self._mode = new_mode
            self._slot_lockout_until.clear()
        if new_mode == BotMode.IDLE:
            self.win32.release_all()
            self.assets.play_sound("deselect", self.config.play_sounds)
        else:
            self.assets.play_sound("select", self.config.play_sounds)
        self.mode_changed.emit(new_mode.value)
        self.log_message.emit(f"Chế độ -> {self.mode_label(new_mode)}")

    def toggle_mode(self, target_mode: BotMode) -> BotMode:
        if self.mode == target_mode:
            self.set_mode(BotMode.IDLE)
            return BotMode.IDLE
        if target_mode != BotMode.IDLE and not self.config.selected_targets:
            self.log_message.emit("Chưa chọn tướng mục tiêu nào! Hãy tick chọn tướng hoặc áp dụng 1 đội hình.")
            return self.mode
        self.set_mode(target_mode)
        return target_mode

    def reset_stats(self) -> None:
        self._bought_count = 0
        self._roll_count = 0
        self.stats_updated.emit(0, 0)

    @staticmethod
    def mode_label(mode: BotMode) -> str:
        return {
            BotMode.IDLE: "TẠM DỪNG (IDLE)",
            BotMode.AUTO_BUY: "AUTO MUA TƯỚNG (F2)",
            BotMode.ROLL_DOWN: "XẢ TIỀN ROLL-DOWN (F3)",
            BotMode.SLOW_ROLL: "SLOW ROLL GIỮ TIỀN (F4)",
        }[mode]

    def scan_once_full(self) -> tuple[list[ShopSlotMatch], int | None, float]:
        """Single full-catalog shop + gold scan (used by Scout F5 and test button)."""
        sx, sy, sw, sh = self.config.vung_cua_hang
        gx, gy, gw, gh = self.config.vung_vang
        shop_img = self.capture.grab_roi(sx, sy, sw, sh)
        gold_img = self.capture.grab_roi(gx, gy, gw, gh)

        matches: list[ShopSlotMatch] = []
        if shop_img is not None:
            matches = self.shop_detector.detect_shop(
                shop_img,
                (sx, sy),
                threshold=self.config.match_threshold,
                target_keys=None,
            )
            self.shop_updated.emit(matches)

        gold_val: int | None = None
        gold_conf = 0.0
        if gold_img is not None:
            g_res = self.gold_reader.read_gold(gold_img, threshold=self.config.gold_match_threshold)
            gold_val, gold_conf = g_res.gold, g_res.confidence
            self._last_gold, self._last_gold_conf = gold_val, gold_conf
            self.gold_updated.emit(gold_val, gold_conf)

        return matches, gold_val, gold_conf

    def execute_board_mirror(self) -> None:
        """F10: Mirror board left <-> right across the 4x7 hex grid using saved vitri_tuong.json."""
        if self.config.require_game_focus and not self.win32.is_game_focused(
            self.config.game_window_keywords
        ):
            self.log_message.emit("Đảo bài (F10) bỏ qua: cửa sổ game chưa được focus.")
            return

        positions = dict(self.formation.positions)
        if not positions:
            self.log_message.emit("Chưa có vị trí tướng nào trong vitri_tuong.json để đảo bài.")
            return

        grid = HexBoardGrid(
            start_x=self.config.start_x,
            start_y=self.config.start_y,
            hex_w=self.config.hex_w,
            hex_h=self.config.hex_h,
        )

        # Build pairwise horizontal swaps (col <-> 6 - col), skipping center column 3
        visited: set[tuple[int, int]] = set()
        swaps: list[tuple[tuple[int, int], tuple[int, int]]] = []
        for _champ, (r, c) in positions.items():
            mc = grid.mirror_col(c)
            if c == mc:
                continue
            pair_key = (r, min(c, mc))
            if pair_key in visited:
                continue
            visited.add(pair_key)
            swaps.append(((r, c), (r, mc)))

        if not swaps:
            self.log_message.emit("Tất cả tướng đang ở cột giữa, không cần đảo.")
            return

        self.log_message.emit(f"Đang đảo {len(swaps)} cặp vị trí trên bàn cờ...")
        for (r1, c1), (r2, c2) in swaps:
            if self.config.require_game_focus and not self.win32.is_game_focused(
                self.config.game_window_keywords
            ):
                self.log_message.emit("Dừng đảo bài vì mất focus cửa sổ game.")
                break
            x1, y1 = grid.hex_center(r1, c1)
            x2, y2 = grid.hex_center(r2, c2)
            # In TFT, dragging unit A onto unit B swaps them cleanly in one drag
            self.win32.drag(x1, y1, x2, y2, steps=8, duration_ms=120)
            time.sleep(0.06)

        self.formation.mirror_horizontal()
        self.formation.save()
        self.assets.play_sound("select", self.config.play_sounds)
        self.log_message.emit("Đảo bài xong và đã cập nhật vitri_tuong.json.")

    def _run_loop(self) -> None:
        while self._running:
            mode = self.mode
            with self._lock:
                preview = self._live_preview_enabled

            if mode == BotMode.IDLE and not preview:
                time.sleep(0.08)
                continue

            loop_start = time.perf_counter()
            try:
                self._tick(mode, preview)
            except Exception as exc:
                self.log_message.emit(f"Lỗi vòng lặp bot: {exc}")
                time.sleep(0.25)

            elapsed_ms = (time.perf_counter() - loop_start) * 1000.0
            sleep_ms = max(15.0, self.config.scan_interval_ms - elapsed_ms)
            time.sleep(sleep_ms / 1000.0)

    def _tick(self, mode: BotMode, preview: bool) -> None:
        sx, sy, sw, sh = self.config.vung_cua_hang
        gx, gy, gw, gh = self.config.vung_vang

        shop_img = self.capture.grab_roi(sx, sy, sw, sh)
        if shop_img is None:
            return

        targets = [canonical_champ_key(k) for k in self.config.selected_targets]
        target_set = set(targets)

        # In active bot modes without preview, restrict matching to target templates for max speed
        scan_keys = None if preview else targets
        matches = self.shop_detector.detect_shop(
            shop_img,
            (sx, sy),
            threshold=self.config.match_threshold,
            target_keys=scan_keys,
        )
        self.shop_updated.emit(matches)

        # Read gold when rolling or previewing
        gold_val: int | None = self._last_gold
        if mode in (BotMode.ROLL_DOWN, BotMode.SLOW_ROLL) or preview:
            gold_img = self.capture.grab_roi(gx, gy, gw, gh)
            if gold_img is not None:
                g_res = self.gold_reader.read_gold(
                    gold_img, threshold=self.config.gold_match_threshold
                )
                gold_val = g_res.gold
                self._last_gold = gold_val
                self._last_gold_conf = g_res.confidence
                self.gold_updated.emit(gold_val, g_res.confidence)

        if mode == BotMode.IDLE:
            return

        # Focus guard before sending any Win32 input
        if self.config.require_game_focus and not self.win32.is_game_focused(
            self.config.game_window_keywords
        ):
            return

        # 1) Buy any matched target champions
        now = time.perf_counter()
        bought_any = False
        for m in matches:
            if m.champ_key not in target_set:
                continue
            if now < self._slot_lockout_until.get(m.slot_idx, 0.0):
                continue
            self.win32.left_click(m.click_x, m.click_y, hold_ms=22)
            self._slot_lockout_until[m.slot_idx] = (
                time.perf_counter() + self.config.slot_lockout_ms / 1000.0
            )
            self._bought_count += 1
            bought_any = True
            self.stats_updated.emit(self._bought_count, self._roll_count)
            self.log_message.emit(
                f"Mua [{m.slot_idx + 1}] {m.display_name} ({m.cost}g) | khớp {m.score:.2f}"
            )
            time.sleep(self.config.buy_click_delay_ms / 1000.0)

        if bought_any:
            # Give shop a brief moment to update after purchases before deciding to roll
            return

        # 2) Rolling logic (F3 Roll-Down / F4 Slow-Roll)
        if mode not in (BotMode.ROLL_DOWN, BotMode.SLOW_ROLL):
            return

        if (time.perf_counter() - self._last_roll_at) * 1000.0 < self.config.roll_delay_ms:
            return

        if gold_val is None:
            # Safety: do not blindly burn gold if gold OCR couldn't read a digit
            return

        if mode == BotMode.ROLL_DOWN:
            if gold_val < max(2, self.config.roll_down_min_gold):
                self.log_message.emit(
                    f"Vàng ({gold_val}) đã chạm ngưỡng xả ({self.config.roll_down_min_gold}) -> tự dừng."
                )
                self.set_mode(BotMode.IDLE)
                return
        elif mode == BotMode.SLOW_ROLL:
            # Need at least slow_roll_min_gold + 2 so rolling (2g) keeps interest breakpoint
            if gold_val < self.config.slow_roll_min_gold + 2:
                return

        if self.win32.press_key(self.config.roll_key):
            self._last_roll_at = time.perf_counter()
            self._slot_lockout_until.clear()
            self._roll_count += 1
            self.stats_updated.emit(self._bought_count, self._roll_count)
