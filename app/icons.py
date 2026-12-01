"""图标生成与皮肤（自定义图标）处理。"""
from __future__ import annotations

import logging
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)

from . import paths

_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _draw_icon(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)

    margin = size * 0.05
    rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor("#3B82F6"))
    gradient.setColorAt(1.0, QColor("#1D4ED8"))
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(rect)

    # 白色心形 + 十字，兜底图形不依赖外部资源
    path = QPainterPath()
    cx = size * 0.5
    top = size * 0.32
    path.moveTo(cx, size * 0.72)
    path.cubicTo(size * 0.30, size * 0.56, size * 0.30, size * 0.36, cx, top)
    path.cubicTo(size * 0.70, size * 0.36, size * 0.70, size * 0.56, cx, size * 0.72)
    painter.setBrush(QColor(255, 255, 255, 235))
    painter.drawPath(path)

    cross_w = max(1.5, size * 0.055)
    painter.setBrush(QColor("#1D4ED8"))
    painter.drawRoundedRect(
        QRectF(cx - cross_w / 2, size * 0.41, cross_w, size * 0.18), 1, 1
    )
    painter.drawRoundedRect(
        QRectF(cx - size * 0.055, size * 0.455, size * 0.11, cross_w), 1, 1
    )
    painter.end()
    return pixmap


def builtin_icon() -> QIcon:
    icon = QIcon()
    for size in _SIZES:
        icon.addPixmap(_draw_icon(size))
    return icon


def skin_icon(skin_file: str | None) -> QIcon:
    """有可用皮肤图则用皮肤，缺失/损坏静默回退内置图标。"""
    if skin_file:
        try:
            if os.path.isfile(skin_file):
                image = QImage(skin_file)
                if not image.isNull():
                    return QIcon(QPixmap.fromImage(image))
        except Exception:
            logging.exception("皮肤图标加载失败，回退内置图标")
    return builtin_icon()


def process_skin(source: str) -> str:
    """自动抠圆居中缩放，结果写入数据目录供全部界面使用。"""
    image = QImage(source)
    if image.isNull():
        raise ValueError("无法解码图片")
    side = min(image.width(), image.height())
    cropped = image.copy(
        (image.width() - side) // 2, (image.height() - side) // 2, side, side
    )
    scaled = cropped.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    result = QImage(256, 256, QImage.Format_ARGB32)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addEllipse(QRectF(0, 0, 256, 256))
    painter.setClipPath(path)
    painter.drawImage(QPointF(0, 0), scaled)
    painter.end()

    target = paths.skin_path()
    if not result.save(target, "PNG"):
        raise ValueError("皮肤保存失败")
    logging.info("自定义图标已更新")
    return target
