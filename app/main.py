"""HealthGuardian 入口：托盘、菜单、调度与各子系统装配。"""
from __future__ import annotations

import html
import getpass
import logging
import os
import sys
import time

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QAction, QCursor
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QMenu,
    QSystemTrayIcon,
)

from . import config, icons, i18n, paths, ui
from .activity import ActivityMonitor
from .camera import CameraWorker
from .netaudit import NetworkAuditor
from .reminders import ReminderEngine


def _esc(value: str) -> str:
    """安全转义所有会进入 HTML 片段的用户可控字符串。"""
    return html.escape(str(value), quote=True)

MUTEX_NAME = "HealthGuardian-%s" % getpass.getuser()


def _acquire_single_instance() -> tuple[bool, QLocalServer | None]:
    socket = QLocalSocket()
    socket.connectToServer(MUTEX_NAME)
    if socket.waitForConnected(300):
        socket.disconnectFromServer()
        return False, None
    QLocalServer.removeServer(MUTEX_NAME)
    server = QLocalServer()
    server.listen(MUTEX_NAME)
    return True, server


class HealthGuardianApp(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.cfg = config.load()
        self.skin_file = self.cfg.get("skin") or None
        self.camera_on = True
        self.camera: CameraWorker | None = None
        self._last_menu_at = 0.0
        self._closed = False

        self.activity = ActivityMonitor()
        self.activity.start()

        self.engine = ReminderEngine(self.cfg)
        self.engine.due.connect(self._on_due)
        self.engine.verify_request.connect(self._on_verify_request)

        self.tray = QSystemTrayIcon(icons.skin_icon(self.skin_file), self)
        self.tray.setToolTip(i18n.t(self.lang, "tray_tip"))
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        self.menu = QMenu()
        self._rebuild_menu()

        self._start_camera()

        self.auditor = NetworkAuditor()
        self.auditor.anomaly.connect(self._on_net_anomaly)
        self.auditor.start()

        self.tick_timer = QTimer(self)
        self.tick_timer.setInterval(1000)
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start()

        # 键鼠链路三档渐进自检：约 7s / 19s / 44s，之后每 5 分钟兜底
        for delay in (7000, 19000, 44000):
            QTimer.singleShot(delay, self._self_check)
        self.self_check_timer = QTimer(self)
        self.self_check_timer.setInterval(5 * 60 * 1000)
        self.self_check_timer.timeout.connect(self._self_check)
        self.self_check_timer.start()

        logging.info("HealthGuardian v%s 已就绪", paths.VERSION)

    # ---- 基础 -------------------------------------------------------
    @property
    def lang(self) -> str:
        return self.cfg.get("lang", "zh")

    def tr_(self, key: str, **kwargs) -> str:
        return i18n.t(self.lang, key, **kwargs)

    # ---- 摄像头 -----------------------------------------------------
    def _start_camera(self) -> None:
        if self.camera is not None:
            return
        index = int(self.cfg["distance"].get("camera_index", 0))
        worker = CameraWorker(self.cfg, index)
        worker.too_close.connect(self._on_too_close)
        worker.occluded.connect(self._on_occluded)
        worker.verify_done.connect(self.engine.on_verify_result)
        worker.open_failed.connect(self._on_camera_failed)
        worker.start()
        self.camera = worker
        self.camera_on = True
        logging.info("摄像头已启动（序号 %d）", index)

    def _stop_camera(self) -> None:
        if self.camera is None:
            return
        worker = self.camera
        self.camera = None
        self.camera_on = False
        if worker.stop():
            worker.deleteLater()
        logging.info("摄像头已停止并释放设备")

    # ---- 调度 -------------------------------------------------------
    def _tick(self) -> None:
        self.engine.tick(self.activity.idle_seconds(), self.camera is not None)

    def _self_check(self) -> None:
        if self.activity.restart_if_needed():
            self._notify(self.tr_("selfcheck_title"), self.tr_("selfcheck_body"))

    # ---- 通知 -------------------------------------------------------
    def _notify(self, title: str, body: str) -> None:
        logging.info("通知：%s | %s", title, body.replace("\n", " / "))
        if QSystemTrayIcon.supportsMessages():
            self.tray.showMessage(title, body, QSystemTrayIcon.Information, 8000)
        else:
            self._popup(title, body)

    def _popup(self, title: str, body: str) -> None:
        label = QLabel("<b>%s</b><br>%s" % (_esc(title), _esc(body)))
        label.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint)
        label.setStyleSheet(
            "background:#1f2937;color:#f9fafb;padding:10px 14px;border-radius:8px;"
        )
        screen = self.app.primaryScreen().availableGeometry()
        label.adjustSize()
        label.move(
            screen.right() - label.width() - 24,
            screen.bottom() - label.height() - 48,
        )
        label.show()
        QTimer.singleShot(8000, label.close)

    def _on_due(self, messages: list) -> None:
        if not messages:
            return
        if len(messages) == 1:
            title, body = messages[0]
        else:
            title = self.tr_("merged_title")
            body = "\n".join("• %s：%s" % (t, b) for t, b in messages)
        self._notify(title, body)

    def _on_verify_request(self, seconds: int) -> None:
        if self.camera is not None:
            self.camera.request_verify(seconds)
            # 兜底：摄像头异常时也要结束验证状态，避免喝水提醒卡死
            QTimer.singleShot((seconds + 3) * 1000, lambda: self.engine.on_verify_result(False))
        else:
            self.engine.on_verify_result(False)

    def _on_too_close(self) -> None:
        if self.engine.is_paused():
            return
        section = self.cfg["distance"]
        if not section.get("enabled", True):
            return
        body = section.get("text") or self.tr_("distance_body")
        self._notify(self.tr_("distance_title"), body)

    def _on_occluded(self) -> None:
        if self.engine.is_paused():
            return
        self._notify(self.tr_("occlusion_title"), self.tr_("occlusion_body"))

    def _on_camera_failed(self, index: int) -> None:
        self._notify(
            self.tr_("notify_title"), self.tr_("camera_failed_body", idx=index)
        )

    def _on_net_anomaly(self, detail: str) -> None:
        self._notify(self.tr_("net_title"), self.tr_("net_body", detail=detail))

    # ---- 托盘菜单 ---------------------------------------------------
    def _on_tray_activated(self, _reason) -> None:
        now = time.monotonic()
        if now - self._last_menu_at < 0.35:
            return
        self._last_menu_at = now
        self._rebuild_menu()
        self.menu.exec(QCursor.pos())

    def _rebuild_menu(self) -> None:
        self.menu.clear()

        action = self.menu.addAction(self.tr_("menu_calibrate"))
        action.triggered.connect(self._open_calibration)
        action = self.menu.addAction(self.tr_("menu_settings"))
        action.triggered.connect(self._open_settings)
        action = self.menu.addAction(self.tr_("menu_skin"))
        action.triggered.connect(self._pick_skin)
        self.menu.addSeparator()

        if self.engine.is_paused():
            action = self.menu.addAction(self.tr_("menu_resume"))
        else:
            action = self.menu.addAction(self.tr_("menu_pause"))
        action.triggered.connect(self._toggle_pause)

        camera_action = self.menu.addAction(
            self.tr_("menu_camera_on") if self.camera is not None else self.tr_("menu_camera_off")
        )
        camera_action.setCheckable(True)
        camera_action.setChecked(self.camera is not None)
        camera_action.triggered.connect(self._toggle_camera)

        language_menu = self.menu.addMenu(self.tr_("menu_language"))
        for code in ("zh", "en", "fr"):
            act = QAction(self.tr_("lang_%s" % code), language_menu)
            act.setCheckable(True)
            act.setChecked(self.lang == code)
            act.triggered.connect(lambda _checked=False, c=code: self._set_language(c))
            language_menu.addAction(act)

        self.menu.addSeparator()
        for key in ("rest", "sit", "water", "distance"):
            act = QAction(self.tr_("rem_%s" % key), self.menu)
            act.setCheckable(True)
            act.setChecked(bool(self.cfg[key].get("enabled", True)))
            act.triggered.connect(lambda checked, k=key: self._toggle_reminder(k, checked))
            self.menu.addAction(act)

        self.menu.addSeparator()
        action = self.menu.addAction(self.tr_("menu_about"))
        action.triggered.connect(lambda: ui.show_about(None, self.lang))
        action = self.menu.addAction(self.tr_("menu_quit"))
        action.triggered.connect(self.quit)

    # ---- 菜单动作 ---------------------------------------------------
    def _toggle_reminder(self, key: str, enabled: bool) -> None:
        self.cfg[key]["enabled"] = bool(enabled)
        config.save(self.cfg)
        self.engine.reset_sessions()
        logging.info("提醒开关：%s=%s", key, enabled)

    def _toggle_pause(self) -> None:
        if self.engine.is_paused():
            self.engine.resume()
            self._notify(self.tr_("notify_title"), self.tr_("resumed_body"))
        else:
            self.engine.pause(30)
            self._notify(self.tr_("notify_title"), self.tr_("paused_body"))
        self._rebuild_menu()

    def _toggle_camera(self) -> None:
        if self.camera is None:
            self._start_camera()
        else:
            self._stop_camera()
        self._rebuild_menu()

    def _set_language(self, code: str) -> None:
        if self.cfg.get("lang") == code:
            return
        self.cfg["lang"] = code
        config.save(self.cfg)
        self.tray.setToolTip(self.tr_("tray_tip"))
        self._rebuild_menu()
        logging.info("界面语言切换为 %s", code)

    def _pick_skin(self) -> None:
        path = ui.choose_skin(None, self.lang)
        if not path:
            return
        self.skin_file = path
        self.cfg["skin"] = path
        config.save(self.cfg)
        self.tray.setIcon(icons.skin_icon(path))
        logging.info("自定义图标已应用（文件名：%s）", os.path.basename(path))

    def _open_settings(self) -> None:
        dialog = ui.SettingsDialog(self.cfg, self.lang)
        if dialog.exec() != QDialog.Accepted:
            return
        self.engine.cfg = self.cfg
        self.engine.reset_sessions()
        self.tray.setToolTip(self.tr_("tray_tip"))
        self._apply_camera_config()

    def _apply_camera_config(self) -> None:
        if self.camera is None:
            return
        index = int(self.cfg["distance"].get("camera_index", 0))
        if index != self.camera.index:
            self._stop_camera()
            self._start_camera()

    def _open_calibration(self) -> None:
        was_running = self.camera is not None
        self._stop_camera()
        dialog = ui.CalibrationDialog(self.cfg, self.lang)
        dialog.exec()
        if was_running:
            self._start_camera()
        self.engine.reset_sessions()

    # ---- 退出 -------------------------------------------------------
    def quit(self) -> None:
        if self._closed:
            return
        self._closed = True
        logging.info("退出中")
        self.tick_timer.stop()
        self.self_check_timer.stop()
        self._stop_camera()
        self.auditor.stop()
        self.activity.stop()
        self.tray.hide()
        self.app.quit()


def main() -> int:
    paths.setup_logging()
    paths.install_crash_handler()

    app = QApplication(sys.argv)
    app.setApplicationName(paths.APP_NAME)
    app.setApplicationVersion(paths.VERSION)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(icons.builtin_icon())

    acquired, server = _acquire_single_instance()
    if not acquired:
        logging.warning("检测到另一个实例，本次启动退出")
        return 0

    if not QSystemTrayIcon.isSystemTrayAvailable():
        logging.error("系统托盘不可用，无法启动")
        return 1

    guardian = HealthGuardianApp(app)  # noqa: F841 - 生命周期由 Qt 事件循环持有
    app.aboutToQuit.connect(guardian.quit)
    return app.exec()
