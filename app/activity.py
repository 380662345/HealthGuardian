"""全局键盘 / 鼠标活动监听（仅记录"最近是否有活动"，不记录事件内容）。"""
from __future__ import annotations

import logging
import threading
import time


class ActivityMonitor:
    def __init__(self) -> None:
        self._last = time.time()
        self._kb = None
        self._mouse = None
        self._lock = threading.Lock()

    # ---- 状态 -------------------------------------------------------
    def touch(self) -> None:
        self._last = time.time()

    @property
    def last_activity(self) -> float:
        return self._last

    def idle_seconds(self) -> float:
        return max(0.0, time.time() - self._last)

    def alive(self) -> bool:
        return bool(
            self._kb is not None
            and self._mouse is not None
            and self._kb.is_alive()
            and self._mouse.is_alive()
        )

    # ---- 生命周期 ---------------------------------------------------
    def start(self) -> None:
        with self._lock:
            self._stop_locked()
            try:
                from pynput import keyboard, mouse

                self._kb = keyboard.Listener(on_press=lambda _k: self.touch())
                self._mouse = mouse.Listener(
                    on_move=lambda _x, _y: self.touch(),
                    on_click=lambda _x, _y, _b, _p: self.touch(),
                    on_scroll=lambda _x, _y, _dx, _dy: self.touch(),
                )
                self._kb.daemon = True
                self._mouse.daemon = True
                self._kb.start()
                self._mouse.start()
                logging.info("键鼠监听已启动")
            except Exception:
                logging.exception("键鼠监听启动失败")

    def _stop_locked(self) -> None:
        for listener in (self._kb, self._mouse):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass
        self._kb = self._mouse = None

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def restart_if_needed(self) -> bool:
        """自检：链路掉线则重建。返回 True 表示本次做了重启。"""
        if self.alive():
            return False
        logging.warning("键鼠监听自检未通过，自动重建")
        self.start()
        return True
