from __future__ import annotations

import json
import winsound
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .config import canonical_champ_key, get_data_dir, normalize_key

PAK_XOR_KEY = b"TFT_AUTO_SECRET_123"


@dataclass
class ChampionInfo:
    key: str
    display_name: str
    cost: int
    template_path: Path | None = None
    icon_path: Path | None = None
    recommended_items: list[str] = field(default_factory=list)


@dataclass
class CompInfo:
    title: str
    champs: list[str]
    play_style: str
    avg_place: str
    avg_num: float
    count: int
    is_trending: bool
    pick_change: float
    items: dict[str, list[str]]
    cluster_id: str
    cluster_key: str
    tft_set: str

    @property
    def canonical_champs(self) -> list[str]:
        return [canonical_champ_key(c) for c in self.champs]


@dataclass
class AugmentInfo:
    api_name: str
    name: str
    en_name: str
    traits: list[str]
    desc: str


def xor_pak_bytes(data: bytes, key: bytes = PAK_XOR_KEY) -> bytes:
    klen = len(key)
    out = bytearray(data)
    for i in range(len(out)):
        out[i] ^= key[i % klen]
    return bytes(out)


def is_valid_png(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(8) == b"\x89PNG\r\n\x1a\n"
    except OSError:
        return False


def imread_unicode(path: Path, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray | None:
    """OpenCV imread safe for Unicode paths on Windows (e.g., Ngộ Không.png)."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, flags)
    except Exception:
        return None


def imwrite_unicode(path: Path, image: np.ndarray) -> bool:
    """OpenCV imwrite safe for Unicode paths on Windows."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        ext = path.suffix or ".png"
        ok, buf = cv2.imencode(ext, image)
        if not ok:
            return False
        buf.tofile(str(path))
        return True
    except Exception:
        return False


class AssetRepository:
    """Centralized loader for champions, shop templates, item icons, meta comps, augments & sounds."""

    def __init__(self, data_dir: Path | None = None, season: str = "19", resolution: str = "1920x1080") -> None:
        self.data_dir = data_dir or get_data_dir()
        self.season = season
        self.resolution = resolution

        self.champions: dict[str, ChampionInfo] = {}
        self.comps: list[CompInfo] = []
        self.augments: list[AugmentInfo] = []
        self.lookups: dict[str, str] = {}
        self.item_builds: dict[str, list[str]] = {}
        self.item_icons: dict[str, Path] = {}
        self.digit_templates: dict[int, Path] = {}
        self.sounds: dict[str, Path] = {}

        self.reload()

    def reload(self) -> None:
        self._load_lookups()
        self._load_item_builds()
        self._load_item_icons()
        self._load_champions()
        self._load_comps()
        self._load_augments()
        self._load_digits()
        self._load_sounds()

    def _template_dir(self) -> Path:
        base = self.data_dir / "data_tuong" / f"Mua_{self.season}"
        res_dir = base / self.resolution
        if res_dir.exists() and any(res_dir.glob("*.png")):
            return res_dir
        fallback = base / "1920x1080"
        return fallback

    def _ui_champ_dir(self) -> Path:
        return self.data_dir / "ui_tuong" / f"Mua_{self.season}"

    def _load_lookups(self) -> None:
        self.lookups = {}
        p = self.data_dir / f"cache_meta_lookups_s{self.season}.json"
        if p.exists():
            try:
                self.lookups = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass

    def _load_item_builds(self) -> None:
        self.item_builds = {}
        p = self.data_dir / "item_builds.json"
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(v, list):
                            self.item_builds[canonical_champ_key(k)] = [str(i) for i in v]
            except (OSError, json.JSONDecodeError):
                pass

    def _load_item_icons(self) -> None:
        self.item_icons = {}
        d = self.data_dir / "ui_item"
        if not d.exists():
            return
        for p in d.glob("*.png"):
            if not is_valid_png(p):
                continue
            nk = normalize_key(p.stem)
            if nk and nk not in self.item_icons:
                self.item_icons[nk] = p
            # Also strip common prefixes like artifact_, component_
            for prefix in ("artifact", "component", "radiant"):
                if nk.startswith(prefix) and len(nk) > len(prefix):
                    stripped = nk[len(prefix):]
                    self.item_icons.setdefault(stripped, p)

    def resolve_item_icon(self, item_name: str) -> Path | None:
        nk = normalize_key(item_name)
        if nk in self.item_icons:
            return self.item_icons[nk]
        for prefix in ("component", "artifact", "tftitem", "tft"):
            if nk.startswith(prefix) and nk[len(prefix):] in self.item_icons:
                return self.item_icons[nk[len(prefix):]]
        # Substring fallback for close names
        for key, path in self.item_icons.items():
            if len(nk) >= 5 and (nk in key or key in nk):
                return path
        return None

    def _parse_champ_filename(self, stem: str) -> tuple[int, str]:
        if "_" in stem:
            cost_s, name = stem.split("_", 1)
            try:
                return int(cost_s), name.strip()
            except ValueError:
                pass
        return 1, stem.strip()

    def _load_champions(self) -> None:
        self.champions = {}
        tpl_dir = self._template_dir()
        ui_dir = self._ui_champ_dir()

        if tpl_dir.exists():
            for p in sorted(tpl_dir.glob("*.png")):
                if not is_valid_png(p):
                    continue
                cost, disp = self._parse_champ_filename(p.stem)
                key = canonical_champ_key(disp)
                self.champions[key] = ChampionInfo(
                    key=key,
                    display_name=disp,
                    cost=cost,
                    template_path=p,
                    icon_path=None,
                    recommended_items=list(self.item_builds.get(key, [])),
                )

        if ui_dir.exists():
            for p in sorted(ui_dir.glob("*.png")):
                if not is_valid_png(p):
                    continue
                cost, disp = self._parse_champ_filename(p.stem)
                key = canonical_champ_key(disp)
                if key in self.champions:
                    self.champions[key].icon_path = p
                else:
                    self.champions[key] = ChampionInfo(
                        key=key,
                        display_name=disp,
                        cost=cost,
                        template_path=None,
                        icon_path=p,
                        recommended_items=list(self.item_builds.get(key, [])),
                    )

    def _load_comps(self) -> None:
        self.comps = []
        p = self.data_dir / f"cache_meta_comps_s{self.season}.json"
        if not p.exists():
            return
        try:
            raw: list[dict[str, Any]] = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for row in raw:
            if not isinstance(row, dict):
                continue
            self.comps.append(
                CompInfo(
                    title=str(row.get("title", "Unknown")),
                    champs=[str(c) for c in row.get("champs", [])],
                    play_style=str(row.get("play_style", "")),
                    avg_place=str(row.get("avg_place", "#4.50")),
                    avg_num=float(row.get("avg_num", 4.5)),
                    count=int(row.get("count", 0)),
                    is_trending=bool(row.get("is_trending", False)),
                    pick_change=float(row.get("pick_change", 0.0)),
                    items={
                        canonical_champ_key(k): [str(it) for it in v]
                        for k, v in (row.get("items") or {}).items()
                        if isinstance(v, list)
                    },
                    cluster_id=str(row.get("cluster_id", "")),
                    cluster_key=str(row.get("cluster_key", "")),
                    tft_set=str(row.get("tft_set", f"TFTSet{self.season}")),
                )
            )

    def _load_augments(self) -> None:
        self.augments = []
        p = self.data_dir / f"cache_meta_augments_s{self.season}.json"
        if not p.exists():
            return
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for row in raw:
            if not isinstance(row, dict):
                continue
            self.augments.append(
                AugmentInfo(
                    api_name=str(row.get("apiName", "")),
                    name=str(row.get("name", "")),
                    en_name=str(row.get("en_name", "")),
                    traits=[str(t) for t in row.get("traits", [])],
                    desc=str(row.get("desc", "")),
                )
            )

    def _load_digits(self) -> None:
        self.digit_templates = {}
        d = self.data_dir / "digit_templates"
        if not d.exists():
            return
        for i in range(10):
            p = d / f"{i}.png"
            if p.exists() and is_valid_png(p):
                self.digit_templates[i] = p

    def _load_sounds(self) -> None:
        self.sounds = {}
        d = self.data_dir / "sounds"
        if not d.exists():
            return
        for name in ("select", "deselect", "hover"):
            p = d / f"{name}.wav"
            if p.exists():
                self.sounds[name] = p

    def play_sound(self, name: str, enabled: bool = True) -> None:
        if not enabled:
            return
        p = self.sounds.get(name)
        if not p or not p.exists():
            return
        try:
            winsound.PlaySound(
                str(p),
                winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
        except RuntimeError:
            pass

    def get_champion(self, name_or_key: str) -> ChampionInfo | None:
        return self.champions.get(canonical_champ_key(name_or_key))

    def sorted_champions(self) -> list[ChampionInfo]:
        return sorted(self.champions.values(), key=lambda c: (c.cost, c.display_name.lower()))

    def recommend_comps(self, owned_keys: list[str], top_n: int = 8) -> list[tuple[CompInfo, float, int]]:
        """Rank meta comps by overlap with owned champions and average placement."""
        owned = {canonical_champ_key(k) for k in owned_keys if k}
        scored: list[tuple[CompInfo, float, int]] = []
        for comp in self.comps:
            comp_set = set(comp.canonical_champs)
            overlap = len(owned & comp_set) if owned else 0
            # Higher overlap dominates; tie-break by lower avg_num and trending bonus
            placement_score = max(0.0, 8.0 - comp.avg_num)
            trend_bonus = 0.25 if comp.is_trending else 0.0
            score = overlap * 3.0 + placement_score + trend_bonus
            scored.append((comp, score, overlap))
        scored.sort(key=lambda t: (-t[2], t[0].avg_num, -t[0].count))
        return scored[:top_n]

    def save_new_shop_template(self, bgr_crop: np.ndarray, cost: int, display_name: str) -> Path:
        """Save a user-cropped shop template (F6) and reload repository."""
        safe_name = display_name.strip().replace("/", "_").replace("\\", "_")
        if not safe_name:
            raise ValueError("Tên tướng không được để trống")
        tpl_dir = self._template_dir()
        tpl_dir.mkdir(parents=True, exist_ok=True)
        out_path = tpl_dir / f"{int(cost)}_{safe_name}.png"
        if not imwrite_unicode(out_path, bgr_crop):
            raise OSError(f"Không thể ghi file template: {out_path}")
        self.reload()
        return out_path

    def import_from_pak(self, pak_path: Path) -> tuple[int, int]:
        """Unpack a Hextech-compatible data.pak archive into data/ as plain PNGs."""
        extracted = 0
        skipped = 0
        with zipfile.ZipFile(pak_path, "r") as zf:
            for name in zf.namelist():
                if name.endswith("/"):
                    continue
                raw = zf.read(name)
                if name.endswith(".bin"):
                    out_bytes = xor_pak_bytes(raw)
                    out_rel = name[:-4] + ".png"
                    if not out_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                        skipped += 1
                        continue
                else:
                    out_bytes = raw
                    out_rel = name
                out_path = self.data_dir / out_rel
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(out_bytes)
                extracted += 1
        self.reload()
        return extracted, skipped
