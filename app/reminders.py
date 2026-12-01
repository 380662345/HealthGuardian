"""提醒状态机：连续使用计时、冷却、喝水验证、多条合并。"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, Signal

from . import i18n

USAGE_KEYS = ("rest", "sit", "water")


class ReminderEngine(QObject):
    due = Signal(list)             # [(title, body), ...] 同一拍合并
    verify_request = Signal(int)   # 喝水验证窗秒数

    def __init__(self, cfg: dict) -> None:
        super().__init__()
        self.cfg = cfg
        now = time.monotonic()
        self._session = {key: now for key in USAGE_KEYS}
        self._last_fire = {key: 0.0 for key in USAGE_KEYS}
        self._water_next = 0.0
        self._water_retries = 0
        self._water_verifying = False
        self._pause_until = 0.0
        self._last_tick = now

    # ---- 状态 -------------------------------------------------------
    @property
    def lang(self) -> str:
        return self.cfg.get("lang", "zh")

    def is_paused(self) -> bool:
        return time.monotonic() < self._pause_until

    def pause_minutes_left(self) -> int:
        return int(max(0.0, self._pause_until - time.monotonic()) // 60) + 1

    def pause(self, minutes: int = 30) -> None:
        self._pause_until = time.monotonic() + minutes * 60
        logging.info("提醒已暂停 %d 分钟", minutes)

    def resume(self) -> None:
        self._pause_until = 0.0
        logging.info("提醒已恢复")

    def reset_sessions(self) -> None:
        now = time.monotonic()
        self._session = {key: now for key in USAGE_KEYS}
        self._water_retries = 0
        self._water_next = 0.0
        self._last_tick = now

    # ---- 主循环（每秒一次）------------------------------------------
    def tick(self, idle_seconds: float, camera_on: bool) -> None:
        now = time.monotonic()
        self._last_tick = now
        if self.is_paused():
            return

        lang = self.lang
        messages: list[tuple[str, str]] = []

        for key in ("rest", "sit"):
            section = self.cfg[key]
            if not section.get("enabled", True):
                self._session[key] = now
                continue
            if idle_seconds > float(section["idle_reset_min"]) * 60:
                self._session[key] = now
            elapsed = now - self._session[key]
            if elapsed < float(section["interval_min"]) * 60:
                continue
            if now - self._last_fire[key] < float(section["cooldown_min"]) * 60:
                continue
            body = section.get("text") or i18n.t(
                lang, "%s_body" % key, n=int(section["interval_min"])
            )
            messages.append((i18n.t(lang, "%s_title" % key), body))
            self._last_fire[key] = now
            self._session[key] = now
            logging.info("%s 提醒触发", key)

        if self._tick_water(now, idle_seconds, camera_on, messages):
            pass

        if messages:
            self.due.emit(messages)

    def _tick_water(self, now: float, idle_seconds: float, camera_on: bool,
                    messages: list) -> bool:
        water = self.cfg["water"]
        lang = self.lang
        if not water.get("enabled", True):
            self._session["water"] = now
            self._water_verifying = False
            self._water_retries = 0
            return False
        if self._water_verifying:
            return False
        if idle_seconds > float(water["idle_reset_min"]) * 60:
            self._session["water"] = now
            self._water_retries = 0
            self._water_next = 0.0
        if now < self._water_next:
            return False
        elapsed = now - self._session["water"]
        if elapsed < float(water["interval_min"]) * 60:
            return False
        if now - self._last_fire["water"] < float(water["cooldown_min"]) * 60:
            return False

        seconds = int(water["verify_seconds"])
        if camera_on:
            body = water.get("text") or i18n.t(lang, "water_body", sec=seconds)
            messages.append((i18n.t(lang, "water_title"), body))
            self._water_verifying = True
            logging.info("喝水验证窗开启（%d 秒）", seconds)
            self.verify_request.emit(seconds)
        else:
            body = water.get("text") or i18n.t(lang, "water_body_nocam")
            messages.append((i18n.t(lang, "water_title"), body))
            self._last_fire["water"] = now
            self._session["water"] = now
            logging.info("喝水提醒触发（无摄像头）")
        return True

    # ---- 喝水验证结果 -----------------------------------------------
    def on_verify_result(self, confirmed: bool) -> None:
        if not self._water_verifying:
            return
        self._water_verifying = False
        water = self.cfg["water"]
        now = time.monotonic()
        lang = self.lang

        if confirmed:
            self._last_fire["water"] = now
            self._session["water"] = now
            self._water_retries = 0
            self._water_next = 0.0
            logging.info("喝水已确认，计时重置")
            return

        self._water_retries += 1
        max_retries = int(water["max_retries"])
        if self._water_retries <= max_retries:
            self._water_next = now + float(water["retry_min"]) * 60
            body = i18n.t(lang, "water_retry_body", n=int(water["retry_min"]))
            self.due.emit([(i18n.t(lang, "water_title"), body)])
            logging.info("喝水未确认，第 %d 次追加提醒", self._water_retries)
        else:
            # 达到上限后静默，恢复正常间隔，避免轰炸
            self._last_fire["water"] = now
            self._session["water"] = now
            self._water_retries = 0
            self._water_next = 0.0
            logging.info("喝水追加提醒达上限，恢复正常间隔")
