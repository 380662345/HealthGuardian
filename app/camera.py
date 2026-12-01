"""摄像头工作线程：轮廓占比 / 遮挡检测 / 喝水验证。

画面只在内存中存在一帧并立即转化为标量（占比、遮挡标志、命中计数），
不保留帧数组、不写磁盘、无任何网络代码路径。
"""
from __future__ import annotations

import logging
import statistics
import threading
import time
from collections import deque

import cv2
from PySide6.QtCore import QThread, Signal

FRAME_W, FRAME_H = 320, 240


class CameraWorker(QThread):
    too_close = Signal()
    occluded = Signal()
    verify_done = Signal(bool)
    open_failed = Signal(int)

    def __init__(self, cfg: dict, camera_index: int) -> None:
        super().__init__()
        self._cfg = cfg
        self._index = camera_index
        self._running = True
        self._lock = threading.Lock()

        # 距离判定
        self._ratio_hist: deque[float] = deque(maxlen=10)
        self._hold = 0.0
        self._last_close = 0.0
        self._dark_since = None
        self._occlusion_warned = False

        # 喝水验证
        self._verify_deadline = 0.0
        self._verifying = False
        self._hit_run = 0
        self._bow_run = 0
        self._baseline_cy = None
        self._areas: deque[float] = deque(maxlen=12)

    # ---- 外部控制 ---------------------------------------------------
    @property
    def index(self) -> int:
        return self._index

    def request_verify(self, seconds: int) -> None:
        with self._lock:
            self._verify_deadline = time.monotonic() + max(5, int(seconds))
            self._verifying = True
            self._hit_run = 0
            self._bow_run = 0

    def stop(self) -> bool:
        self._running = False
        stopped = self.wait(6000)
        if not stopped:
            logging.warning("摄像头线程未在 6 秒内退出")
        return stopped

    # ---- 线程主体 ---------------------------------------------------
    def run(self) -> None:
        cap = None
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        mog = self._new_mog()
        last_t = 0.0
        fail_reported = False

        while self._running:
            now = time.monotonic()
            fps = float(self._cfg["distance"].get("fps", 2.0))
            interval = 1.0 / max(0.5, fps)
            if now - last_t < interval:
                time.sleep(0.02)
                continue

            if cap is None:
                cap = self._open()
                if cap is None:
                    if not fail_reported:
                        logging.error("摄像头 #%s 打开失败", self._index)
                        self.open_failed.emit(self._index)
                        fail_reported = True
                    time.sleep(3.0)
                    continue
                fail_reported = False
                mog = self._new_mog()
                for _ in range(4):
                    cap.read()

            ok, frame = cap.read()
            if not ok:
                cap.release()
                cap = None
                continue

            dt = now - last_t if last_t else interval
            last_t = now
            try:
                self._process(frame, mog, kernel, min(dt, 2.0), now)
            except (cv2.error, statistics.StatisticsError, RuntimeError) as exc:
                logging.warning("画面处理异常可忽略：%s", exc)
            except Exception:
                logging.exception("画面处理异常（未分类）")

        if cap is not None:
            cap.release()

    def _open(self):
        cap = cv2.VideoCapture(self._index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(self._index)
        return cap if cap.isOpened() else None

    @staticmethod
    def _new_mog():
        # 学习率压得很低：坐姿不会被快速吸收进背景
        return cv2.createBackgroundSubtractorMOG2(
            history=500, varThreshold=25, detectShadows=False
        )

    # ---- 单帧处理 ---------------------------------------------------
    def _process(self, frame, mog, kernel, dt: float, now: float) -> None:
        small = cv2.resize(frame, (FRAME_W, FRAME_H), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        mask = mog.apply(gray, learningRate=0.001)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.dilate(mask, kernel, iterations=2)

        ratio = cv2.countNonZero(mask) / float(FRAME_W * FRAME_H)
        self._ratio_hist.append(ratio)
        median_ratio = statistics.median(self._ratio_hist)

        self._check_occlusion(gray, now)

        with self._lock:
            verifying = self._verifying
            deadline = self._verify_deadline

        if verifying:
            self._analyze_drink(mask, now, deadline)
        else:
            self._check_distance(median_ratio, dt, now)
            self._update_baseline(mask)

    def _check_occlusion(self, gray, now: float) -> None:
        mean = float(gray.mean())
        std = float(gray.std())
        lap = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        dark = (mean < 15 and std < 8) or lap < 1.2
        if dark:
            if self._dark_since is None:
                self._dark_since = now
            elif now - self._dark_since >= 5.0 and not self._occlusion_warned:
                self._occlusion_warned = True
                logging.info("检测到摄像头被遮挡")
                self.occluded.emit()
        else:
            self._dark_since = None
            self._occlusion_warned = False

    def _check_distance(self, median_ratio: float, dt: float, now: float) -> None:
        dist = self._cfg["distance"]
        threshold = float(dist.get("ratio_threshold", 0.55))
        hold_need = float(dist.get("hold_seconds", 2.0))
        cooldown = float(dist.get("cooldown_seconds", 60))

        if median_ratio >= threshold:
            self._hold += dt
        else:
            self._hold = 0.0

        if self._hold >= hold_need and now - self._last_close >= cooldown:
            self._last_close = now
            self._hold = 0.0
            logging.info("太近提醒触发（占比 %.2f）", median_ratio)
            self.too_close.emit()

    def _foreground_centroid(self, mask):
        moments = cv2.moments(mask, binaryImage=True)
        if moments["m00"] <= 0:
            return None
        return (
            moments["m10"] / moments["m00"] / FRAME_W,
            moments["m01"] / moments["m00"] / FRAME_H,
        )

    def _update_baseline(self, mask) -> None:
        centroid = self._foreground_centroid(mask)
        if centroid is None:
            return
        if self._baseline_cy is None:
            self._baseline_cy = centroid[1]
        else:
            self._baseline_cy = 0.9 * self._baseline_cy + 0.1 * centroid[1]

    def _analyze_drink(self, mask, now: float, deadline: float) -> None:
        """姿势二选一：手/杯具进入嘴部区域，或低头凑杯（前景质心下移）。"""
        hit = False
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        total = FRAME_W * FRAME_H
        for contour in contours:
            area = cv2.contourArea(contour)
            area_ratio = area / total
            if not (0.0015 <= area_ratio <= 0.12):
                continue
            moments = cv2.moments(contour)
            if moments["m00"] <= 0:
                continue
            cx = moments["m10"] / moments["m00"] / FRAME_W
            cy = moments["m01"] / moments["m00"] / FRAME_H
            if 0.25 <= cx <= 0.75 and 0.05 <= cy <= 0.55:
                hit = True
                break

        self._hit_run = self._hit_run + 1 if hit else 0

        centroid = self._foreground_centroid(mask)
        bow = False
        if centroid is not None:
            area_ratio = cv2.countNonZero(mask) / float(total)
            self._areas.append(area_ratio)
            median_area = statistics.median(self._areas) if self._areas else 0.0
            if (
                self._baseline_cy is not None
                and centroid[1] - self._baseline_cy > 0.08
                and median_area > 0.01
            ):
                bow = True
        self._bow_run = self._bow_run + 1 if bow else 0

        if self._hit_run >= 3 or self._bow_run >= 3:
            with self._lock:
                self._verifying = False
            self._hit_run = 0
            self._bow_run = 0
            logging.info("喝水动作已确认")
            self.verify_done.emit(True)
        elif now >= deadline:
            with self._lock:
                self._verifying = False
            self._hit_run = 0
            self._bow_run = 0
            logging.info("喝水验证窗超时，未确认")
            self.verify_done.emit(False)
