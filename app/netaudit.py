"""网络自我证明：每 30 秒用无窗口子进程审计本进程的全部 TCP/UDP 端点。"""
from __future__ import annotations

import logging
import os
import subprocess
import time

from PySide6.QtCore import QThread, Signal

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class NetworkAuditor(QThread):
    anomaly = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._running = True
        self._pid = os.getpid()

    def stop(self) -> None:
        self._running = False
        if not self.wait(3000):
            logging.warning("网络自审计线程未按时退出")

    def run(self) -> None:
        last_ok_log = 0.0
        while self._running:
            endpoints = self._audit()
            now = time.monotonic()
            if endpoints:
                detail = ", ".join(sorted(set(endpoints))[:5])
                logging.warning("网络自审计：发现 %d 个端点（%s）", len(endpoints), detail)
                self.anomaly.emit(detail)
            elif now - last_ok_log >= 3600:
                logging.info("网络自审计：本进程网络端点 0 个（每小时聚合记录）")
                last_ok_log = now
            for _ in range(300):
                if not self._running:
                    return
                time.sleep(0.1)

    def _audit(self) -> list[str]:
        try:
            proc = subprocess.run(
                ["netstat", "-ano"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=20,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
        except FileNotFoundError:
            logging.warning("未找到 netstat 命令，网络自审计跳过")
            return []
        except subprocess.TimeoutExpired:
            logging.warning("netstat 超时，网络自审计跳过")
            return []
        except OSError as exc:
            logging.warning("netstat 调用失败：%s", exc)
            return []
        text = self._decode(proc.stdout or b"")
        hits: list[str] = []
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 4 or parts[0] not in ("TCP", "UDP"):
                continue
            if parts[-1] != str(self._pid):
                continue
            hits.append("%s %s" % (parts[0], parts[1]))
        return hits

    @staticmethod
    def _decode(raw: bytes) -> str:
        """netstat 输出编码随系统变化（UTF-8 / GBK），逐个尝试。"""
        for encoding in ("utf-8", "gbk", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw.decode("latin-1", "ignore")
