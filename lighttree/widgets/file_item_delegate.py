"""统一的高清文件变更条目自绘 Delegate（供工作区暂存/未暂存、提交历史文件、贮藏文件共用）.

视觉风格与 RepoTree / NavTree 保持完全一致：
- 左侧圆角状态胶囊徽标（M / A / ? / D / R / U）
- 突出显示文件名，右侧弱化显示所在目录路径（深层路径下也能一眼看清文件名）
- 选中行左侧带 3px 亮蓝指示竖条，悬停柔和底色高亮
"""

from typing import Optional

from PySide6.QtCore import QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget

from ..theme import get_theme

ROLE_FILE_STATUS = Qt.UserRole + 20
ROLE_FILE_PATH = Qt.UserRole + 21


def _status_badge_palette(st: str, is_light: bool):
    """返回 (label, fg_hex, bg_hex, bd_hex)."""
    code = (st or "M").strip().upper()
    if code in ("?", "A"):
        lbl = "?" if code == "?" else "A"
        return (
            lbl,
            "#1A7F37" if is_light else "#56D364",
            "#DAFBE1" if is_light else "#163822",
            "#82E09B" if is_light else "#26643A",
        )
    if code == "D":
        return (
            "D",
            "#CF222E" if is_light else "#F85149",
            "#FFEBE9" if is_light else "#441A1D",
            "#FF8182" if is_light else "#7B2C30",
        )
    if code == "U":
        return (
            "!",
            "#FFFFFF",
            "#CF222E" if is_light else "#D73A49",
            "#A40E26" if is_light else "#F85149",
        )
    if code in ("R", "C"):
        return (
            code,
            "#0969DA" if is_light else "#79C0FF",
            "#DDF4FF" if is_light else "#183B5E",
            "#80CCFF" if is_light else "#2F6CA3",
        )
    # 默认 M（修改）
    return (
        code[:1] or "M",
        "#9A6700" if is_light else "#F2C777",
        "#FFF8C5" if is_light else "#3B2E16",
        "#E3B341" if is_light else "#6E5423",
    )


class FileListItemDelegate(QStyledItemDelegate):
    """自绘文件变更列表行：左侧状态徽标 + 文件名加亮 + 目录路径弱化."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(180, 27)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        st = index.data(ROLE_FILE_STATUS)
        path = index.data(ROLE_FILE_PATH)
        if not path:
            raw = index.data(Qt.DisplayRole) or ""
            path = raw
            st = st or "M"

        th = get_theme()
        is_light = th["name"] == "light"
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hover = bool(option.state & QStyle.State_MouseOver)

        rect: QRect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1. 行背景 + 选中左指示条
        if is_selected:
            painter.fillRect(rect, QColor(th["repo_row_active"]))
            painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), QColor(th["repo_active_bar"]))
        elif is_hover:
            painter.fillRect(rect, QColor(th["repo_row_hover"]))
        else:
            painter.fillRect(rect, QColor(th["graph_row_bg"]))

        cy = float(rect.top() + rect.height() * 0.5)
        left_x = float(rect.left() + 8)

        # 2. 左侧圆角状态徽标
        lbl, fg_hex, bg_hex, bd_hex = _status_badge_palette(str(st), is_light)
        bw, bh = 20.0, 17.0
        brect = QRectF(left_x, cy - bh * 0.5, bw, bh)
        painter.setPen(QPen(QColor(bd_hex), 1.0))
        painter.setBrush(QBrush(QColor(bg_hex)))
        painter.drawRoundedRect(brect, 4.0, 4.0)

        bfont = QFont(option.font)
        bfont.setPointSizeF(8.2)
        bfont.setBold(True)
        painter.setFont(bfont)
        painter.setPen(QColor(fg_hex))
        painter.drawText(brect, Qt.AlignCenter, lbl)

        left_x += bw + 8.0
        avail_w = max(20, int(rect.right() - left_x - 8))

        # 3. 拆分文件名与目录路径（优先完整显示文件名，右侧弱化显示目录；兼容末尾带 / 的未跟踪目录）
        raw_p = str(path).replace("\\", "/")
        is_dir = raw_p.endswith("/")
        norm_p = raw_p.rstrip("/")
        if "/" in norm_p:
            dir_part, name_part = norm_p.rsplit("/", 1)
        else:
            dir_part, name_part = "", norm_p
        if is_dir and name_part:
            name_part = f"{name_part}/"

        name_font = QFont(option.font)
        name_font.setPointSizeF(9.2)
        name_font.setBold(is_selected or str(st).upper() == "U")
        fm_name = QFontMetrics(name_font)

        dir_font = QFont(option.font)
        dir_font.setPointSizeF(8.5)
        fm_dir = QFontMetrics(dir_font)

        if is_selected:
            name_fg = QColor(th["repo_title_active"])
            dir_fg = QColor("#4A6A8A" if is_light else "#9EC4E8")
        elif str(st).upper() == "U":
            name_fg = QColor("#CF222E" if is_light else "#FF7B72")
            dir_fg = QColor("#9A5B5F" if is_light else "#B37A76")
        elif str(st).upper() == "D":
            name_fg = QColor("#B42318" if is_light else "#F29E99")
            dir_fg = QColor("#8C696B" if is_light else "#8B7474")
        else:
            name_fg = QColor(th["text_primary"])
            dir_fg = QColor("#6E7781" if is_light else "#7E8896")

        elided_name = fm_name.elidedText(name_part, Qt.ElideRight, avail_w)
        nw = fm_name.horizontalAdvance(elided_name)
        painter.setFont(name_font)
        painter.setPen(name_fg)
        painter.drawText(
            QRectF(left_x, rect.top(), float(nw + 2), float(rect.height())),
            Qt.AlignVCenter | Qt.AlignLeft,
            elided_name,
        )

        rem_w = avail_w - nw - 8
        if dir_part and rem_w > 28:
            elided_dir = fm_dir.elidedText(dir_part, Qt.ElideMiddle, rem_w)
            painter.setFont(dir_font)
            painter.setPen(dir_fg)
            painter.drawText(
                QRectF(left_x + nw + 8.0, rect.top(), float(rem_w), float(rect.height())),
                Qt.AlignVCenter | Qt.AlignLeft,
                elided_dir,
            )

        painter.restore()
