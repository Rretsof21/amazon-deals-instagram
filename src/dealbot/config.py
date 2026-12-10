"""Loads config.yml and environment settings."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Category:
    name: str
    search_index: str
    keywords: list[str]
    hashtags: list[str] = field(default_factory=list)


@dataclass
class Config:
    deal_source: str
    manual_max_age_hours: int
    marketplace: str
    timezone: str
    min_saving_percent: int
    min_stars: int
    max_sales_rank: int | None
    min_aspect_ratio: float
    max_aspect_ratio: float
    repeat_cooldown_days: int
    candidates_per_day: int
    post_slots: list[str]
    auto_publish: bool
    categories: list[Category]
    hashtags: list[str]
    instagram_handle: str = ""
    morning_hour: int = 7
    reel_slot: str = ""
    brand: dict = field(default_factory=dict)
    carousel_slot: str = ""
    deals_per_day: int = 3
    stories: bool = False
    carousel_titles: dict = field(default_factory=dict)
    crosspost: dict = field(default_factory=dict)
    tracking_ids: dict = field(default_factory=dict)
    hashtag_pool: list = field(default_factory=list)

    def carousel_title(self, day) -> str:
        md = day.strftime("%m-%d")
        for s in self.carousel_titles.get("seasonal", []) or []:
            if str(s["from"]) <= md <= str(s["to"]):
                return s["title"]
        return self.carousel_titles.get("default") or "Today's finds"


def _env_bool(name: str) -> bool | None:
    value = os.environ.get(name, "").strip().lower()
    if value in ("true", "1", "yes", "on"):
        return True
    if value in ("false", "0", "no", "off"):
        return False
    return None


def load_config(path: Path | None = None) -> Config:
    raw = yaml.safe_load((path or ROOT / "config.yml").read_text())
    auto = _env_bool("AUTO_PUBLISH")
    source = (os.environ.get("DEAL_SOURCE", "").strip().lower() or str(raw.get("deal_source", "api")).lower())
    if source not in ("api", "manual"):
        raise SystemExit(f"DEAL_SOURCE must be 'api' or 'manual', not {source!r}")
    return Config(
        deal_source=source,
        manual_max_age_hours=int(raw.get("manual_max_age_hours", 72)),
        marketplace=raw["marketplace"],
        timezone=raw["timezone"],
        min_saving_percent=int(raw["min_saving_percent"]),
        min_stars=int(raw["min_stars"]),
        max_sales_rank=raw.get("max_sales_rank"),
        min_aspect_ratio=float(raw.get("min_aspect_ratio", 0.8)),
        max_aspect_ratio=float(raw.get("max_aspect_ratio", 1.91)),
        repeat_cooldown_days=int(raw.get("repeat_cooldown_days", 14)),
        candidates_per_day=int(raw.get("candidates_per_day", 9)),
        post_slots=list(raw["post_slots"]),
        auto_publish=auto if auto is not None else bool(raw.get("auto_publish", False)),
        categories=[Category(**c) for c in raw["categories"]],
        hashtags=list(raw.get("hashtags", [])),
        instagram_handle=str(raw.get("instagram_handle", "") or "").lstrip("@"),
        morning_hour=int(raw.get("morning_hour", 7)),
        reel_slot=str(raw.get("reel_slot", "") or ""),
        brand=dict(raw.get("brand") or {}),
        carousel_slot=str(raw.get("carousel_slot", "") or ""),
        deals_per_day=int(raw.get("deals_per_day", len(raw["post_slots"]))),
        stories=bool(raw.get("stories", False)),
        carousel_titles=dict(raw.get("carousel_titles") or {}),
        crosspost=dict(raw.get("crosspost") or {}),
        tracking_ids=dict(raw.get("tracking_ids") or {}),
        hashtag_pool=list(raw.get("hashtag_pool") or []),
    )


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing required secret/env var: {name}")
    return value
