from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def get_data_dir() -> Path:
    return get_project_root() / "data"


def normalize_key(text: str) -> str:
    """Normalize champion/item identifiers into lowercase ASCII-friendly keys."""
    s = text.strip().lower()
    # Handle Vietnamese diacritics for known champion names (e.g., Ngộ Không)
    replacements = {
        "à": "a", "á": "a", "ả": "a", "ã": "a", "ạ": "a",
        "ă": "a", "ằ": "a", "ắ": "a", "ẳ": "a", "ẵ": "a", "ặ": "a",
        "â": "a", "ầ": "a", "ấ": "a", "ẩ": "a", "ẫ": "a", "ậ": "a",
        "è": "e", "é": "e", "ẻ": "e", "ẽ": "e", "ẹ": "e",
        "ê": "e", "ề": "e", "ế": "e", "ể": "e", "ễ": "e", "ệ": "e",
        "ì": "i", "í": "i", "ỉ": "i", "ĩ": "i", "ị": "i",
        "ò": "o", "ó": "o", "ỏ": "o", "õ": "o", "ọ": "o",
        "ô": "o", "ồ": "o", "ố": "o", "ổ": "o", "ỗ": "o", "ộ": "o",
        "ơ": "o", "ờ": "o", "ớ": "o", "ở": "o", "ỡ": "o", "ợ": "o",
        "ù": "u", "ú": "u", "ủ": "u", "ũ": "u", "ụ": "u",
        "ư": "u", "ừ": "u", "ứ": "u", "ử": "u", "ữ": "u", "ự": "u",
        "ỳ": "y", "ý": "y", "ỷ": "y", "ỹ": "y", "ỵ": "y",
        "đ": "d",
    }
    for src, dst in replacements.items():
        s = s.replace(src, dst)
    return re.sub(r"[^a-z0-9]", "", s)


CHAMPION_ALIASES: dict[str, str] = {
    "wukong": "ngokhong",
    "nunu": "nunuwillump",
    "renata": "renataglasc",
    "mundo": "drmundo",
    "tf": "twistedfate",
    "mf": "missfortune",
    "baron": "baronnashor",
    "cho": "chogath",
}


def canonical_champ_key(name: str) -> str:
    k = normalize_key(name)
    return CHAMPION_ALIASES.get(k, k)


@dataclass
class BotConfig:
    language: str = "vi"
    hotkey_auto: str = "f2"
    hotkey_xa: str = "f3"
    hotkey_roll: str = "f4"
    hotkey_scout: str = "f5"
    hotkey_ai: str = "f5"
    hotkey_cat: str = "f6"
    hotkey_dinh_vi: str = "f7"
    hotkey_dinh_vi_vang: str = "f8"
    hotkey_overlay: str = "f9"
    hotkey_dao: str = "f10"
    hotkey_dinh_vi_bc: str = "f11"

    # [x, y, w, h] at active screen resolution
    vung_cua_hang: list[int] = field(default_factory=lambda: [540, 876, 1038, 203])
    vung_vang: list[int] = field(default_factory=lambda: [908, 878, 64, 34])
    auto_roi_standalone: bool = True

    # 4x7 Hex board anchor & pitch
    start_x: int = 500
    start_y: int = 450
    hex_w: int = 135
    hex_h: int = 110

    resolution: str = "1920x1080"
    season: str = "19"

    # Automation tuning
    roll_key: str = "d"
    xp_key: str = "f"
    sell_key: str = "e"
    match_threshold: float = 0.78
    gold_match_threshold: float = 0.70
    slow_roll_min_gold: int = 50
    roll_down_min_gold: int = 2
    scan_interval_ms: int = 85
    buy_click_delay_ms: int = 75
    roll_delay_ms: int = 280
    slot_lockout_ms: int = 420
    require_game_focus: bool = True
    game_window_keywords: list[str] = field(
        default_factory=lambda: ["League of Legends (TM) Client", "League of Legends"]
    )
    play_sounds: bool = True

    # Overlay state
    overlay_visible: bool = True
    overlay_show_shop_boxes: bool = True
    overlay_show_hex_grid: bool = False
    overlay_opacity: float = 0.92
    overlay_pos: list[int] = field(default_factory=lambda: [18, 120])

    # Persistent user selections
    selected_targets: list[str] = field(default_factory=list)
    active_comp_key: str = ""

    # Runtime-only metadata (excluded from JSON)
    _source_path: Path | None = field(default=None, repr=False, compare=False)

    @classmethod
    def load(cls, path: Path | None = None) -> BotConfig:
        cfg_path = path or (get_data_dir() / "bot_config.json")
        if not cfg_path.exists():
            cfg = cls(_source_path=cfg_path)
            cfg.save(cfg_path)
            return cfg
        try:
            raw: dict[str, Any] = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls(_source_path=cfg_path)

        valid_fields = {
            f.name for f in cls.__dataclass_fields__.values() if not f.name.startswith("_")
        }
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        cfg = cls(**filtered, _source_path=cfg_path)
        cfg._sanitize()
        return cfg

    def _sanitize(self) -> None:
        if len(self.vung_cua_hang) != 4:
            self.vung_cua_hang = [540, 876, 1038, 203]
        self.vung_cua_hang = [int(x) for x in self.vung_cua_hang]
        if len(self.vung_vang) != 4:
            self.vung_vang = [908, 878, 64, 34]
        self.vung_vang = [int(x) for x in self.vung_vang]
        if len(self.overlay_pos) != 2:
            self.overlay_pos = [18, 120]
        self.overlay_pos = [int(x) for x in self.overlay_pos]
        self.match_threshold = float(min(0.98, max(0.40, self.match_threshold)))
        self.gold_match_threshold = float(min(0.98, max(0.35, self.gold_match_threshold)))
        self.slow_roll_min_gold = max(0, int(self.slow_roll_min_gold))
        self.roll_down_min_gold = max(0, int(self.roll_down_min_gold))
        self.scan_interval_ms = max(25, int(self.scan_interval_ms))
        self.buy_click_delay_ms = max(20, int(self.buy_click_delay_ms))
        self.roll_delay_ms = max(80, int(self.roll_delay_ms))
        self.slot_lockout_ms = max(100, int(self.slot_lockout_ms))
        self.hex_w = max(40, int(self.hex_w))
        self.hex_h = max(40, int(self.hex_h))

    def save(self, path: Path | None = None) -> None:
        self._sanitize()
        cfg_path = path or self._source_path or (get_data_dir() / "bot_config.json")
        self._source_path = cfg_path
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        cfg_path.write_text(
            json.dumps(payload, indent=4, ensure_ascii=False),
            encoding="utf-8",
        )

    def resolution_size(self) -> tuple[int, int]:
        try:
            w_s, h_s = self.resolution.lower().split("x")
            return max(800, int(w_s)), max(600, int(h_s))
        except Exception:
            return 1920, 1080

    def apply_resolution_preset(self, width: int, height: int) -> None:
        """Scale baseline 1920x1080 coordinates proportionally to another resolution."""
        sx = width / 1920.0
        sy = height / 1080.0
        self.resolution = f"{width}x{height}"
        self.vung_cua_hang = [
            round(540 * sx),
            round(876 * sy),
            round(1038 * sx),
            round(203 * sy),
        ]
        self.vung_vang = [
            round(908 * sx),
            round(878 * sy),
            round(64 * sx),
            round(34 * sy),
        ]
        self.start_x = round(500 * sx)
        self.start_y = round(450 * sy)
        self.hex_w = round(135 * sx)
        self.hex_h = round(110 * sy)


class BoardFormationStore:
    """Loads/saves champion -> (row, col) hex positions in vitri_tuong.json."""

    ROWS = 4
    COLS = 7

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (get_data_dir() / "vitri_tuong.json")
        self.positions: dict[str, tuple[int, int]] = {}
        self.load()

    def load(self) -> dict[str, tuple[int, int]]:
        self.positions = {}
        if not self.path.exists():
            return self.positions
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self.positions
        if isinstance(raw, dict):
            for k, v in raw.items():
                if isinstance(v, (list, tuple)) and len(v) == 2:
                    r, c = int(v[0]), int(v[1])
                    if 0 <= r < self.ROWS and 0 <= c < self.COLS:
                        self.positions[canonical_champ_key(str(k))] = (r, c)
        return self.positions

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = {k: [r, c] for k, (r, c) in sorted(self.positions.items())}
        self.path.write_text(
            json.dumps(serialized, indent=4, ensure_ascii=False),
            encoding="utf-8",
        )

    def set_position(self, champ_key: str, row: int, col: int) -> None:
        ck = canonical_champ_key(champ_key)
        if not (0 <= row < self.ROWS and 0 <= col < self.COLS):
            raise ValueError(f"Hex out of bounds: ({row}, {col})")
        # Evict any other champion currently at (row, col)
        for existing_k, pos in list(self.positions.items()):
            if pos == (row, col) and existing_k != ck:
                del self.positions[existing_k]
        self.positions[ck] = (row, col)

    def remove(self, champ_key: str) -> None:
        self.positions.pop(canonical_champ_key(champ_key), None)

    def mirror_horizontal(self) -> dict[str, tuple[int, int]]:
        """Mirror all placements left <-> right across the 7 columns."""
        self.positions = {
            k: (r, (self.COLS - 1) - c) for k, (r, c) in self.positions.items()
        }
        return self.positions
