"""LightTree 高清矢量工具栏图标生成器（纯 QPainter 抗锯齿绘制，彻底告别粗糙系统 Emoji）."""

import math
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .theme import get_theme_name


def _make_icon(draw_fn, size: int = 44) -> QIcon:
    """以 2x 分辨率绘制抗锯齿图标，在高分屏下依然锐利."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    draw_fn(p, float(size))
    p.end()
    icon = QIcon()
    icon.addPixmap(pm)
    return icon


def _pen(color_hex: str, width: float = 3.0) -> QPen:
    pen = QPen(QColor(color_hex), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    return pen


def build_toolbar_icons(theme_name: str = "") -> dict:
    """按当前主题生成全套高清矢量工具栏图标."""
    is_light = (theme_name or get_theme_name()) == "light"

    c_blue = "#0969DA" if is_light else "#4FC1FF"
    c_green = "#1A7F37" if is_light else "#56D364"
    c_teal = "#0D9488" if is_light else "#4EC9B0"
    c_purple = "#8250DF" if is_light else "#C586C0"
    c_amber = "#B45309" if is_light else "#F2C777"
    c_neutral = "#24292F" if is_light else "#D4D8E0"
    c_muted = "#57606A" if is_light else "#9DA5B4"

    def draw_refresh(p: QPainter, s: float):
        p.setPen(_pen(c_blue, s * 0.085))
        r = QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64)
        p.drawArc(r, 35 * 16, 290 * 16)
        # 箭头头部
        ax, ay = s * 0.77, s * 0.25
        p.drawLine(QPointF(ax, ay - s * 0.12), QPointF(ax, ay + s * 0.06))
        p.drawLine(QPointF(ax, ay + s * 0.06), QPointF(ax - s * 0.15, ay + s * 0.04))

    def draw_workspace(p: QPainter, s: float):
        p.setPen(_pen(c_neutral, s * 0.075))
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.14, s * 0.54, s * 0.72), 4, 4)
        p.setPen(_pen(c_muted, s * 0.065))
        p.drawLine(QPointF(s * 0.29, s * 0.34), QPointF(s * 0.58, s * 0.34))
        p.drawLine(QPointF(s * 0.29, s * 0.50), QPointF(s * 0.52, s * 0.50))
        p.drawLine(QPointF(s * 0.29, s * 0.66), QPointF(s * 0.46, s * 0.66))
        # 右下角修改圆点徽标
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(c_amber)))
        p.drawEllipse(QPointF(s * 0.74, s * 0.70), s * 0.15, s * 0.15)

    def draw_history(p: QPainter, s: float):
        p.setPen(_pen(c_blue, s * 0.08))
        p.drawArc(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), 40 * 16, 295 * 16)
        # 时钟指针
        p.setPen(_pen(c_neutral, s * 0.075))
        p.drawLine(QPointF(s * 0.50, s * 0.50), QPointF(s * 0.50, s * 0.30))
        p.drawLine(QPointF(s * 0.50, s * 0.50), QPointF(s * 0.65, s * 0.57))

    def draw_pull(p: QPainter, s: float):
        p.setPen(_pen(c_blue, s * 0.09))
        # 向下箭头
        p.drawLine(QPointF(s * 0.50, s * 0.16), QPointF(s * 0.50, s * 0.64))
        p.drawLine(QPointF(s * 0.32, s * 0.48), QPointF(s * 0.50, s * 0.66))
        p.drawLine(QPointF(s * 0.68, s * 0.48), QPointF(s * 0.50, s * 0.66))
        # 底部托盘
        p.setPen(_pen(c_neutral, s * 0.08))
        path = QPainterPath(QPointF(s * 0.20, s * 0.68))
        path.lineTo(QPointF(s * 0.20, s * 0.82))
        path.lineTo(QPointF(s * 0.80, s * 0.82))
        path.lineTo(QPointF(s * 0.80, s * 0.68))
        p.drawPath(path)

    def draw_push(p: QPainter, s: float):
        p.setPen(_pen(c_green, s * 0.09))
        # 向上箭头
        p.drawLine(QPointF(s * 0.50, s * 0.66), QPointF(s * 0.50, s * 0.18))
        p.drawLine(QPointF(s * 0.32, s * 0.35), QPointF(s * 0.50, s * 0.17))
        p.drawLine(QPointF(s * 0.68, s * 0.35), QPointF(s * 0.50, s * 0.17))
        # 底部托盘
        p.setPen(_pen(c_neutral, s * 0.08))
        path = QPainterPath(QPointF(s * 0.20, s * 0.68))
        path.lineTo(QPointF(s * 0.20, s * 0.82))
        path.lineTo(QPointF(s * 0.80, s * 0.82))
        path.lineTo(QPointF(s * 0.80, s * 0.68))
        p.drawPath(path)

    def draw_fetch(p: QPainter, s: float):
        p.setPen(_pen(c_teal, s * 0.08))
        # 云朵轮廓
        path = QPainterPath()
        path.moveTo(s * 0.26, s * 0.64)
        path.cubicTo(s * 0.12, s * 0.64, s * 0.12, s * 0.42, s * 0.28, s * 0.40)
        path.cubicTo(s * 0.32, s * 0.20, s * 0.64, s * 0.20, s * 0.69, s * 0.38)
        path.cubicTo(s * 0.86, s * 0.38, s * 0.88, s * 0.64, s * 0.72, s * 0.64)
        p.drawPath(path)
        # 向下同步小箭头
        p.setPen(_pen(c_blue, s * 0.08))
        p.drawLine(QPointF(s * 0.50, s * 0.48), QPointF(s * 0.50, s * 0.82))
        p.drawLine(QPointF(s * 0.39, s * 0.71), QPointF(s * 0.50, s * 0.82))
        p.drawLine(QPointF(s * 0.61, s * 0.71), QPointF(s * 0.50, s * 0.82))

    def draw_remote(p: QPainter, s: float):
        p.setPen(_pen(c_blue, s * 0.075))
        r = QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68)
        p.drawEllipse(r)
        p.drawEllipse(QRectF(s * 0.34, s * 0.16, s * 0.32, s * 0.68))
        p.drawLine(QPointF(s * 0.17, s * 0.50), QPointF(s * 0.83, s * 0.50))

    def draw_branch(p: QPainter, s: float):
        p.setPen(_pen(c_green, s * 0.085))
        p.drawLine(QPointF(s * 0.32, s * 0.24), QPointF(s * 0.32, s * 0.76))
        path = QPainterPath(QPointF(s * 0.32, s * 0.64))
        path.cubicTo(QPointF(s * 0.32, s * 0.46), QPointF(s * 0.68, s * 0.54), QPointF(s * 0.68, s * 0.34))
        p.drawPath(path)
        p.setBrush(QBrush(QColor(c_green)))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(s * 0.32, s * 0.23), s * 0.10, s * 0.10)
        p.drawEllipse(QPointF(s * 0.32, s * 0.77), s * 0.10, s * 0.10)
        p.drawEllipse(QPointF(s * 0.68, s * 0.33), s * 0.10, s * 0.10)

    def draw_merge(p: QPainter, s: float):
        p.setPen(_pen(c_purple, s * 0.085))
        p.drawLine(QPointF(s * 0.32, s * 0.22), QPointF(s * 0.32, s * 0.78))
        path = QPainterPath(QPointF(s * 0.68, s * 0.72))
        path.cubicTo(QPointF(s * 0.68, s * 0.48), QPointF(s * 0.32, s * 0.52), QPointF(s * 0.32, s * 0.32))
        p.drawPath(path)
        p.setBrush(QBrush(QColor(c_purple)))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(s * 0.32, s * 0.22), s * 0.10, s * 0.10)
        p.drawEllipse(QPointF(s * 0.32, s * 0.78), s * 0.10, s * 0.10)
        p.drawEllipse(QPointF(s * 0.68, s * 0.72), s * 0.10, s * 0.10)

    def draw_stash(p: QPainter, s: float):
        p.setPen(_pen(c_amber, s * 0.08))
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.44, s * 0.68, s * 0.38), 4, 4)
        p.drawLine(QPointF(s * 0.38, s * 0.60), QPointF(s * 0.62, s * 0.60))
        # 存入箭头
        p.drawLine(QPointF(s * 0.50, s * 0.14), QPointF(s * 0.50, s * 0.42))
        p.drawLine(QPointF(s * 0.38, s * 0.31), QPointF(s * 0.50, s * 0.43))
        p.drawLine(QPointF(s * 0.62, s * 0.31), QPointF(s * 0.50, s * 0.43))

    def draw_uall(p: QPainter, s: float):
        p.setPen(_pen(c_muted, s * 0.075))
        p.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.46, s * 0.46))
        p.drawLine(QPointF(s * 0.58, s * 0.58), QPointF(s * 0.80, s * 0.80))
        p.setPen(_pen(c_blue, s * 0.075))
        p.drawLine(QPointF(s * 0.33, s * 0.41), QPointF(s * 0.49, s * 0.41))
        p.drawLine(QPointF(s * 0.41, s * 0.33), QPointF(s * 0.41, s * 0.49))

    def draw_terminal(p: QPainter, s: float):
        p.setPen(_pen(c_neutral, s * 0.075))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.20, s * 0.72, s * 0.60), 5, 5)
        p.setPen(_pen(c_teal, s * 0.08))
        p.drawLine(QPointF(s * 0.27, s * 0.38), QPointF(s * 0.41, s * 0.50))
        p.drawLine(QPointF(s * 0.41, s * 0.50), QPointF(s * 0.27, s * 0.62))
        p.drawLine(QPointF(s * 0.49, s * 0.62), QPointF(s * 0.69, s * 0.62))

    def draw_explorer(p: QPainter, s: float):
        p.setPen(_pen(c_amber, s * 0.075))
        path = QPainterPath(QPointF(s * 0.14, s * 0.28))
        path.lineTo(QPointF(s * 0.40, s * 0.28))
        path.lineTo(QPointF(s * 0.48, s * 0.36))
        path.lineTo(QPointF(s * 0.86, s * 0.36))
        path.lineTo(QPointF(s * 0.86, s * 0.78))
        path.lineTo(QPointF(s * 0.14, s * 0.78))
        path.closeSubpath()
        p.drawPath(path)

    def draw_log(p: QPainter, s: float):
        p.setPen(_pen(c_neutral, s * 0.075))
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.14, s * 0.64, s * 0.72), 4, 4)
        p.setPen(_pen(c_blue, s * 0.07))
        p.drawLine(QPointF(s * 0.30, s * 0.34), QPointF(s * 0.70, s * 0.34))
        p.setPen(_pen(c_muted, s * 0.07))
        p.drawLine(QPointF(s * 0.30, s * 0.50), QPointF(s * 0.70, s * 0.50))
        p.drawLine(QPointF(s * 0.30, s * 0.66), QPointF(s * 0.56, s * 0.66))

    def draw_sun(p: QPainter, s: float):
        p.setPen(_pen(c_amber, s * 0.075))
        p.setBrush(QBrush(QColor(c_amber)))
        p.drawEllipse(QPointF(s * 0.50, s * 0.50), s * 0.17, s * 0.17)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            p.drawLine(
                QPointF(s * 0.50 + math.cos(rad) * s * 0.27, s * 0.50 + math.sin(rad) * s * 0.27),
                QPointF(s * 0.50 + math.cos(rad) * s * 0.36, s * 0.50 + math.sin(rad) * s * 0.36),
            )

    def draw_moon(p: QPainter, s: float):
        p.setPen(_pen(c_purple, s * 0.075))
        path = QPainterPath()
        path.addEllipse(QRectF(s * 0.22, s * 0.18, s * 0.58, s * 0.64))
        cut = QPainterPath()
        cut.addEllipse(QRectF(s * 0.42, s * 0.12, s * 0.54, s * 0.56))
        crescent = path.subtracted(cut)
        p.setBrush(QBrush(QColor(c_purple)))
        p.drawPath(crescent)

    def draw_cleanup(p: QPainter, s: float):
        # 简洁垃圾桶/清理图标（暖红色语义，与分支删除直观呼应）
        c_red = "#CF222E" if is_light else "#F85149"
        p.setPen(_pen(c_red, s * 0.08))
        # 顶盖
        p.drawLine(QPointF(s * 0.20, s * 0.28), QPointF(s * 0.80, s * 0.28))
        p.drawLine(QPointF(s * 0.38, s * 0.18), QPointF(s * 0.62, s * 0.18))
        # 桶身
        path = QPainterPath(QPointF(s * 0.27, s * 0.28))
        path.lineTo(QPointF(s * 0.31, s * 0.82))
        path.lineTo(QPointF(s * 0.69, s * 0.82))
        path.lineTo(QPointF(s * 0.73, s * 0.28))
        p.drawPath(path)
        # 竖纹
        p.setPen(_pen(c_red, s * 0.068))
        p.drawLine(QPointF(s * 0.43, s * 0.42), QPointF(s * 0.44, s * 0.70))
        p.drawLine(QPointF(s * 0.57, s * 0.42), QPointF(s * 0.56, s * 0.70))

    return {
        "refresh": _make_icon(draw_refresh),
        "workspace": _make_icon(draw_workspace),
        "history": _make_icon(draw_history),
        "pull": _make_icon(draw_pull),
        "push": _make_icon(draw_push),
        "fetch": _make_icon(draw_fetch),
        "remote": _make_icon(draw_remote),
        "branch": _make_icon(draw_branch),
        "cleanup": _make_icon(draw_cleanup),
        "merge": _make_icon(draw_merge),
        "stash": _make_icon(draw_stash),
        "uall": _make_icon(draw_uall),
        "terminal": _make_icon(draw_terminal),
        "explorer": _make_icon(draw_explorer),
        "log": _make_icon(draw_log),
        "theme_to_light": _make_icon(draw_sun),
        "theme_to_dark": _make_icon(draw_moon),
    }
