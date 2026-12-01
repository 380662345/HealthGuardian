"""设置窗口、校准向导、关于。"""
from __future__ import annotations

import logging
import statistics
import time

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import config, icons, i18n, paths


def _spin(minimum: int, maximum: int, value, suffix: str) -> QSpinBox:
    box = QSpinBox()
    box.setRange(minimum, maximum)
    box.setValue(int(value))
    box.setSuffix(suffix)
    return box


def _dspin(minimum: float, maximum: float, value, step: float, suffix: str) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(minimum, maximum)
    box.setDecimals(2)
    box.setSingleStep(step)
    box.setValue(float(value))
    box.setSuffix(suffix)
    return box


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, lang: str, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.lang = lang
        self.setWindowTitle(self.tr_("settings_title"))
        self.setWindowIcon(icons.skin_icon(cfg.get("skin") or None))
        self.setMinimumWidth(430)

        self._build_usage_tab("rest")
        self._build_usage_tab("sit")
        self._build_water_tab()
        self._build_distance_tab()
        self._build_texts_tab()

        self.tabs = QTabWidget()
        for widget, key in (
            (self.rest_page, "grp_rest"),
            (self.sit_page, "grp_sit"),
            (self.water_page, "grp_water"),
            (self.distance_page, "grp_distance"),
            (self.texts_page, "grp_texts"),
        ):
            self.tabs.addTab(widget, self.tr_(key))

        save = QPushButton(self.tr_("btn_save"))
        save.setDefault(True)
        save.clicked.connect(self._save)
        cancel = QPushButton(self.tr_("btn_cancel"))
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(save)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addLayout(buttons)

    def tr_(self, key: str, **kwargs) -> str:
        return i18n.t(self.lang, key, **kwargs)

    # ---- 页面构建 ---------------------------------------------------
    def _form(self, group_key: str) -> tuple[QWidget, QFormLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox(self.tr_(group_key))
        form = QFormLayout(group)
        layout.addWidget(group)
        layout.addStretch(1)
        return page, form

    def _build_usage_tab(self, key: str) -> None:
        page, form = self._form("grp_%s" % key)
        section = self.cfg[key]
        enable = QCheckBox(self.tr_("lbl_enabled"))
        enable.setChecked(bool(section.get("enabled", True)))
        interval = _spin(1, 180, section["interval_min"], self.tr_("unit_min"))
        idle = _spin(1, 30, section["idle_reset_min"], self.tr_("unit_min"))
        cooldown = _spin(1, 60, section["cooldown_min"], self.tr_("unit_min"))
        form.addRow(enable)
        form.addRow(self.tr_("lbl_interval"), interval)
        form.addRow(self.tr_("lbl_idle_reset"), idle)
        form.addRow(self.tr_("lbl_cooldown"), cooldown)
        setattr(self, "%s_page" % key, page)
        setattr(self, "%s_enable" % key, enable)
        setattr(self, "%s_interval" % key, interval)
        setattr(self, "%s_idle" % key, idle)
        setattr(self, "%s_cooldown" % key, cooldown)

    def _build_water_tab(self) -> None:
        page, form = self._form("grp_water")
        section = self.cfg["water"]
        self.water_enable = QCheckBox(self.tr_("lbl_enabled"))
        self.water_enable.setChecked(bool(section.get("enabled", True)))
        self.water_interval = _spin(5, 180, section["interval_min"], self.tr_("unit_min"))
        self.water_verify = _spin(15, 30, section["verify_seconds"], self.tr_("unit_sec"))
        self.water_retry = _spin(1, 30, section["retry_min"], self.tr_("unit_min"))
        self.water_cooldown = _spin(1, 60, section["cooldown_min"], self.tr_("unit_min"))
        form.addRow(self.water_enable)
        form.addRow(self.tr_("lbl_interval"), self.water_interval)
        form.addRow(self.tr_("lbl_verify"), self.water_verify)
        form.addRow(self.tr_("lbl_retry"), self.water_retry)
        form.addRow(self.tr_("lbl_cooldown"), self.water_cooldown)
        self.water_page = page

    def _build_distance_tab(self) -> None:
        page, form = self._form("grp_distance")
        section = self.cfg["distance"]
        self.distance_enable = QCheckBox(self.tr_("lbl_enabled"))
        self.distance_enable.setChecked(bool(section.get("enabled", True)))
        self.distance_threshold = _dspin(0.10, 0.95, section["ratio_threshold"], 0.05, "")
        self.distance_hold = _dspin(0.5, 10.0, section["hold_seconds"], 0.5, self.tr_("unit_sec"))
        self.distance_cooldown = _spin(10, 600, section["cooldown_seconds"], self.tr_("unit_sec"))
        self.distance_fps = _dspin(1.0, 2.0, section["fps"], 0.1, self.tr_("unit_fps"))
        self.distance_camera = _spin(0, 5, section["camera_index"], "")
        form.addRow(self.distance_enable)
        form.addRow(self.tr_("lbl_threshold"), self.distance_threshold)
        form.addRow(self.tr_("lbl_hold"), self.distance_hold)
        form.addRow(self.tr_("lbl_cooldown"), self.distance_cooldown)
        form.addRow(self.tr_("lbl_fps"), self.distance_fps)
        form.addRow(self.tr_("lbl_camera_index"), self.distance_camera)
        self.distance_page = page

    def _build_texts_tab(self) -> None:
        page, form = self._form("grp_texts")
        self.text_rest = QLineEdit(self.cfg["rest"].get("text", ""))
        self.text_sit = QLineEdit(self.cfg["sit"].get("text", ""))
        self.text_water = QLineEdit(self.cfg["water"].get("text", ""))
        self.text_distance = QLineEdit(self.cfg["distance"].get("text", ""))
        form.addRow(self.tr_("lbl_text_rest"), self.text_rest)
        form.addRow(self.tr_("lbl_text_sit"), self.text_sit)
        form.addRow(self.tr_("lbl_text_water"), self.text_water)
        form.addRow(self.tr_("lbl_text_distance"), self.text_distance)
        self.texts_page = page

    # ---- 保存 -------------------------------------------------------
    def _save(self) -> None:
        for key in ("rest", "sit"):
            section = self.cfg[key]
            section["enabled"] = getattr(self, "%s_enable" % key).isChecked()
            section["interval_min"] = getattr(self, "%s_interval" % key).value()
            section["idle_reset_min"] = getattr(self, "%s_idle" % key).value()
            section["cooldown_min"] = getattr(self, "%s_cooldown" % key).value()
        water = self.cfg["water"]
        water["enabled"] = self.water_enable.isChecked()
        water["interval_min"] = self.water_interval.value()
        water["verify_seconds"] = self.water_verify.value()
        water["retry_min"] = self.water_retry.value()
        water["cooldown_min"] = self.water_cooldown.value()
        distance = self.cfg["distance"]
        distance["enabled"] = self.distance_enable.isChecked()
        distance["ratio_threshold"] = round(self.distance_threshold.value(), 2)
        distance["hold_seconds"] = round(self.distance_hold.value(), 1)
        distance["cooldown_seconds"] = self.distance_cooldown.value()
        distance["fps"] = round(self.distance_fps.value(), 1)
        distance["camera_index"] = self.distance_camera.value()
        self.cfg["rest"]["text"] = self.text_rest.text().strip()
        self.cfg["sit"]["text"] = self.text_sit.text().strip()
        self.cfg["water"]["text"] = self.text_water.text().strip()
        self.cfg["distance"]["text"] = self.text_distance.text().strip()
        config.save(self.cfg)
        logging.info("设置已保存并热生效")
        self.accept()


class CalibrationDialog(QDialog):
    """校准向导：采轮廓占比取最大值，支持提前完成与页内重试。

    v1.3.2 重写算法（连续两次 MOG2 / 静态背景 对静坐用户失效后确认）：
      - 完全静坐时任何"背景建模 + absdiff"都检测不到前景（画面没变化）
      - 改用「帧间 absdiff + 取最大值」：
          用户轻微晃一下头就能让前景比飙到真实轮廓值，取 max 规避噪声
      - 提示文案引导用户"可以轻微晃动头部"
      - 采样间隔 300ms，总 15 帧 / 5 帧可提前完成
    """

    # 总帧数 / 提前完成门槛
    TOTAL_FRAMES = 15
    EARLY_FRAMES = 5
    SAMPLE_INTERVAL_MS = 300

    # absdiff 前景最小阈值（调到 12 更敏感，过滤相机噪声同时保留轻微运动）
    DIFF_MIN = 12
    # 过亮的前景占比视为异常（背景漂移 / 曝光骤变），丢弃
    VALID_RATIO_MAX = 0.92

    # 超时
    NO_PERSON_TIMEOUT = 10.0     # 10s 采不到 EARLY 帧 → 判无人/过暗
    AUTO_FINISH_TIMEOUT = 18.0  # 18s 自动收尾

    def __init__(self, cfg: dict, lang: str, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.lang = lang
        self.cap = None
        self.ratios: list[float] = []
        self.dark_frames = 0
        self.frame_count = 0
        self.start_time = 0.0
        self.prev_gray: np.ndarray | None = None  # 帧间 absdiff 上一帧灰度

        self.setWindowTitle(self.tr_("cal_title"))
        self.setWindowIcon(icons.skin_icon(cfg.get("skin") or None))
        self.setModal(True)
        self.setMinimumWidth(420)

        self.hint = QLabel(self.tr_("cal_hint"))
        self.hint.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, self.TOTAL_FRAMES)
        self.progress.setValue(0)
        self.status = QLabel("")
        font = QFont()
        font.setBold(True)
        self.status.setFont(font)
        self.status.setWordWrap(True)

        self.btn_finish = QPushButton(self.tr_("cal_finish_now"))
        self.btn_finish.setEnabled(False)
        self.btn_finish.clicked.connect(self._finish)
        self.btn_retry = QPushButton(self.tr_("cal_retry"))
        self.btn_retry.clicked.connect(self._start)
        self.btn_retry.hide()
        self.btn_cancel = QPushButton(self.tr_("cal_cancel"))
        self.btn_cancel.clicked.connect(self.reject)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.btn_cancel)
        row.addWidget(self.btn_retry)
        row.addWidget(self.btn_finish)

        layout = QVBoxLayout(self)
        layout.addWidget(self.hint)
        layout.addWidget(self.progress)
        layout.addWidget(self.status)
        layout.addLayout(row)

        self.timer = QTimer(self)
        self.timer.setInterval(self.SAMPLE_INTERVAL_MS)
        self.timer.timeout.connect(self._grab)
        QTimer.singleShot(60, self._start)

    def tr_(self, key: str, **kwargs) -> str:
        return i18n.t(self.lang, key, **kwargs)

    # ---- 采集 -------------------------------------------------------
    def _start(self) -> None:
        self._release()
        self.ratios.clear()
        self.dark_frames = 0
        self.frame_count = 0
        self.prev_gray = None
        self.start_time = time.monotonic()
        self.progress.setValue(0)
        self.status.setText(self.tr_("cal_progress", n=0, total=self.TOTAL_FRAMES))
        self.btn_finish.setEnabled(False)
        self.btn_finish.setVisible(True)
        self.btn_retry.hide()
        self.btn_cancel.show()

        index = int(self.cfg["distance"].get("camera_index", 0))
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            self.cap.release()
            self.cap = cv2.VideoCapture(index)
        if not self.cap.isOpened():
            self._fail("cal_fail_open")
            return
        # 帧间 absdiff + 取最大值，依赖用户轻微晃动产生前景
        self.timer.start()

    def _grab(self) -> None:
        if self.cap is None:
            return
        ok, frame = self.cap.read()
        if not ok:
            self._fail("cal_fail_open")
            return
        small = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        self.frame_count += 1

        # ---- 第一帧只初始化 prev，不做 absdiff ------------------------
        if self.prev_gray is None:
            self.prev_gray = gray.copy()
            return

        # ---- 帧间 absdiff 前景检测 ------------------------------------
        diff = cv2.absdiff(gray, self.prev_gray)
        self.prev_gray = gray.copy()
        _, mask = cv2.threshold(diff, self.DIFF_MIN, 255, cv2.THRESH_BINARY)
        # 形态学清理：去噪 + 合并小区域
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.dilate(mask, kernel, iterations=2)
        ratio = cv2.countNonZero(mask) / float(320 * 240)

        # ---- 暗场检测 ---------------------------------------------------
        lap = cv2.Laplacian(gray, cv2.CV_64F).var()
        if (gray.mean() < 15 and gray.std() < 8) or lap < 1.2:
            self.dark_frames += 1

        # ---- 有效帧：过亮 / 过暗 / 过噪 的丢弃 --------------------------
        if ratio < 0.01 or ratio > self.VALID_RATIO_MAX:
            # 完全没变化或变化过度，跳过
            pass
        else:
            self.ratios.append(ratio)
        count = len(self.ratios)
        self.progress.setValue(min(count, self.TOTAL_FRAMES))
        self.status.setText(self.tr_("cal_progress", n=count, total=self.TOTAL_FRAMES))
        self.btn_finish.setEnabled(count >= self.EARLY_FRAMES)

        if count >= self.TOTAL_FRAMES:
            self._finish()
            return

        elapsed = time.monotonic() - self.start_time
        if elapsed >= self.NO_PERSON_TIMEOUT and count < self.EARLY_FRAMES:
            if self.dark_frames > self.frame_count * 0.6:
                self._fail("cal_fail_dark")
            else:
                self._fail("cal_fail_no_person")
        elif elapsed >= self.AUTO_FINISH_TIMEOUT and count < self.TOTAL_FRAMES:
            self._finish()

    # ---- 收尾 -------------------------------------------------------
    def _finish(self) -> None:
        if not self.ratios:
            self._fail("cal_fail_no_person")
            return
        self.timer.stop()
        self._release()
        # 取最大值而非中位数：用户轻微晃动头部时，absdiff 覆盖范围最大，
        # 此时的前景比最接近真实轮廓占比；中位值容易被无变化的帧稀释
        baseline = max(self.ratios)
        self.cfg["calibration"]["baseline_ratio"] = round(baseline, 4)
        self.cfg["calibration"]["calibrated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        config.save(self.cfg)
        logging.info("校准完成，基线 %.3f（%d 帧，采到 %d 次运动）",
                     baseline, self.frame_count, len(self.ratios))
        self.progress.setValue(self.TOTAL_FRAMES)
        self.status.setText(self.tr_("cal_success", pct="%.0f" % (baseline * 100)))
        self.btn_finish.setText(self.tr_("btn_save"))
        self.btn_finish.setVisible(True)
        self.btn_finish.setEnabled(True)
        self.btn_cancel.hide()
        try:
            self.btn_finish.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.btn_finish.clicked.connect(self.accept)

    def _fail(self, reason_key: str) -> None:
        self.timer.stop()
        self._release()
        self.status.setText(self.tr_(reason_key))
        self.btn_finish.setVisible(False)
        self.btn_retry.show()
        self.btn_retry.setEnabled(True)
        logging.warning("校准失败：%s", reason_key)

    def _release(self) -> None:
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

    def done(self, result: int) -> None:  # noqa: D401 - Qt 覆写
        self.timer.stop()
        self._release()
        super().done(result)


def choose_skin(parent, lang: str) -> str | None:
    path, _ = QFileDialog.getOpenFileName(
        parent, i18n.t(lang, "skin_title"), "", i18n.t(lang, "skin_filter")
    )
    if not path:
        return None
    try:
        return icons.process_skin(path)
    except Exception:
        logging.exception("皮肤图片处理失败")
        QMessageBox.warning(parent, i18n.t(lang, "notify_title"), i18n.t(lang, "skin_failed"))
        return None


def show_about(parent, lang: str) -> None:
    QMessageBox.about(
        parent,
        i18n.t(lang, "about_title"),
        i18n.t(lang, "about_text", ver=paths.VERSION),
    )
