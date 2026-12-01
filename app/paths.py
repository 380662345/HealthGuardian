"""应用常量、数据目录与日志配置。"""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys

APP_NAME = "HealthGuardian"
VERSION = "1.3.2"


def data_dir() -> str:
    """配置文件与日志目录：%USERPROFILE%\\.health_guardian"""
    path = os.path.join(os.path.expanduser("~"), ".health_guardian")
    os.makedirs(path, exist_ok=True)
    return path


def log_path() -> str:
    return os.path.join(data_dir(), "health_guardian.log")


def config_path() -> str:
    return os.path.join(data_dir(), "config.json")


def skin_path() -> str:
    return os.path.join(data_dir(), "custom_icon.png")


def setup_logging() -> None:
    target = log_path()
    # 日志可能被另一个实例占用，先尝试轮转，失败就继续追加写
    try:
        if os.path.getsize(target) >= 4 * 1024 * 1024:
            os.replace(target, target + ".1")
    except OSError:
        pass
    handler = logging.handlers.RotatingFileHandler(
        target, maxBytes=5 * 1024 * 1024, backupCount=1, encoding="utf-8", delay=True
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    logging.info("===== %s v%s 启动 =====", APP_NAME, VERSION)


def install_crash_handler() -> None:
    """异常退出时在数据目录留下崩溃记录。"""
    import traceback

    def _hook(exc_type, exc_value, exc_tb) -> None:
        try:
            import time

            name = "crash_%s.log" % time.strftime("%Y%m%d_%H%M%S")
            with open(os.path.join(data_dir(), name), "w", encoding="utf-8") as f:
                f.write("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        finally:
            logging.error("未捕获异常", exc_info=(exc_type, exc_value, exc_tb))
            sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _hook
