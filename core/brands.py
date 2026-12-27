"""Brand config (G2). WHY: YAML per brand — tone, allowed actions, languages.
A disallowed action is OFFERED TO OPS (timeline event), never executed."""

from __future__ import annotations

import glob
import os

import yaml

from core.config import get_settings

DEFAULT = {"tone": "polite", "languages": ["en", "hinglish", "hi", "ta"],
           "allowed_actions": ["reattempt", "address", "prepaid", "rto"],
           "ops_contact": "support@dellivery.example"}

_CACHE: dict[str, dict] = {}


def brand_dir() -> str:
    return get_settings().brands_dir or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "brands"
    )


def load_brand(brand: str) -> dict:
    if brand in _CACHE:
        return _CACHE[brand]
    cfg = dict(DEFAULT)
    path = os.path.join(brand_dir(), f"{brand}.yaml")
    if not os.path.exists(path):
        path = os.path.join(brand_dir(), "default.yaml")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        for key in ("tone", "languages", "allowed_actions", "ops_contact"):
            if key in data:
                cfg[key] = data[key]
    _CACHE[brand] = cfg
    return cfg


def is_allowed(brand: str, action: str) -> bool:
    # WHY: unknown brands fall back to default.yaml (fail open to default, never crash).
    return action in load_brand(brand).get("allowed_actions", [])


def language_allowed(brand: str, lang: str) -> bool:
    langs = load_brand(brand).get("languages", [])
    return lang in langs


def clear_cache() -> None:
    _CACHE.clear()
