"""Иконки Feather из макетов (папка icons). Цвет в SVG задан как currentColor и
подставляется при отрисовке токеном темы — как вариант цвета у компонента Icon в Figma.
"""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICONS_DIR = Path(__file__).resolve().parent / "icons"


@lru_cache(maxsize=32)
def _svg(name: str) -> str:
    return (ICONS_DIR / f"{name}.svg").read_text(encoding="utf-8")


@lru_cache(maxsize=256)
def pixmap(name: str, color: str, size: int, device_pixel_ratio: float = 2.0) -> QPixmap:
    """Иконка name цвета color (hex) размером size×size логических пикселей."""
    data = QByteArray(_svg(name).replace("currentColor", color).encode("utf-8"))
    renderer = QSvgRenderer(data)
    side = round(size * device_pixel_ratio)
    image = QPixmap(side, side)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, side, side))
    painter.end()
    image.setDevicePixelRatio(device_pixel_ratio)
    return image


def icon(name: str, color: str, size: int) -> QIcon:
    return QIcon(pixmap(name, color, size))
