"""配置加载 / 原子写。"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading

from . import paths

VERSION = paths.VERSION

DEFAULTS: dict = {
    "version": VERSION,
    "lang": "zh",
    "skin": "",
    "rest": {
        "enabled": True,
        "interval_min": 45,
        "idle_reset_min": 3,
        "cooldown_min": 5,
        "text": "",
    },
    "sit": {
        "enabled": True,
        "interval_min": 45,
        "idle_reset_min": 3,
        "cooldown_min": 5,
        "text": "",
    },
    "water": {
        "enabled": True,
        "interval_min": 30,
        "idle_reset_min": 3,
        "cooldown_min": 5,
        "verify_seconds": 20,
        "retry_min": 3,
        "max_retries": 5,
        "text": "",
    },
    "distance": {
        "enabled": True,
        "ratio_threshold": 0.55,
        "hold_seconds": 2.0,
        "cooldown_seconds": 60,
        "fps": 2.0,
        "camera_index": 0,
        "text": "",
    },
    "calibration": {
        "baseline_ratio": None,
        "calibrated_at": None,
    },
}

_LOCK = threading.Lock()


# ---- 边界与校验 -------------------------------------------------------

def _clamp(val, lo, hi):
    """将数值限制在 [lo, hi] 范围内，兼容 float 和 int。"""
    if isinstance(val, bool):
        return val
    if not isinstance(val, (int, float)):
        try:
            val = float(val) if isinstance(hi, float) else int(val)
        except (TypeError, ValueError):
            return lo
    if val < lo:
        return lo
    if val > hi:
        return hi
    return val


def _sanitize(cfg: dict) -> dict:
    """对已加载的配置做运行时边界校验，防止非法值传入导致崩溃。"""
    # 语言
    if cfg.get("lang") not in ("zh", "en", "fr"):
        cfg["lang"] = "zh"
    # 皮肤路径
    skin = cfg.get("skin", "")
    if skin and (not isinstance(skin, str) or len(skin) > 512):
        cfg["skin"] = ""

    # rest / sit
    for key in ("rest", "sit"):
        sec = cfg[key]
        sec["enabled"] = bool(sec.get("enabled", True))
        sec["interval_min"] = _clamp(sec.get("interval_min", 45), 1, 180)
        sec["idle_reset_min"] = _clamp(sec.get("idle_reset_min", 3), 1, 30)
        sec["cooldown_min"] = _clamp(sec.get("cooldown_min", 5), 1, 60)
        sec["text"] = str(sec.get("text", ""))[:200]

    # water
    w = cfg["water"]
    w["enabled"] = bool(w.get("enabled", True))
    w["interval_min"] = _clamp(w.get("interval_min", 30), 5, 180)
    w["idle_reset_min"] = _clamp(w.get("idle_reset_min", 3), 1, 30)
    w["cooldown_min"] = _clamp(w.get("cooldown_min", 5), 1, 60)
    w["verify_seconds"] = _clamp(w.get("verify_seconds", 20), 15, 30)
    w["retry_min"] = _clamp(w.get("retry_min", 3), 1, 30)
    w["max_retries"] = _clamp(w.get("max_retries", 5), 0, 20)
    w["text"] = str(w.get("text", ""))[:200]

    # distance —— 重点：camera_index 必须是非负整数
    d = cfg["distance"]
    d["enabled"] = bool(d.get("enabled", True))
    d["ratio_threshold"] = round(_clamp(d.get("ratio_threshold", 0.55), 0.10, 0.95), 2)
    d["hold_seconds"] = round(_clamp(d.get("hold_seconds", 2.0), 0.5, 10.0), 1)
    d["cooldown_seconds"] = _clamp(d.get("cooldown_seconds", 60), 10, 600)
    d["fps"] = round(_clamp(d.get("fps", 2.0), 0.5, 5.0), 1)
    cam_idx = d.get("camera_index", 0)
    try:
        cam_idx = int(cam_idx)
    except (TypeError, ValueError):
        cam_idx = 0
    if cam_idx < 0 or cam_idx > 32:
        cam_idx = 0
    d["camera_index"] = cam_idx
    d["text"] = str(d.get("text", ""))[:200]

    # calibration
    cal = cfg["calibration"]
    if cal.get("baseline_ratio") is not None:
        cal["baseline_ratio"] = round(
            _clamp(cal["baseline_ratio"], 0.0, 1.0), 4
        )

    return cfg


# ---- 合并与 I/O -------------------------------------------------------

def _merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _merge(base[key], value)
        elif key in base:
            base[key] = value
    return base


def load() -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    try:
        with open(paths.config_path(), "r", encoding="utf-8") as f:
            _merge(cfg, json.load(f))
    except FileNotFoundError:
        pass
    except Exception:
        logging.exception("配置文件读取失败，使用默认值")
    cfg = _sanitize(cfg)
    return cfg


def save(cfg: dict) -> None:
    """先写临时文件再原子替换，断电不产生碎文件。"""
    target = paths.config_path()
    with _LOCK:
        tmp = target + ".tmp"
        try:
            cfg = _sanitize(cfg)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
        except Exception:
            logging.exception("配置写入失败")
