"""现代化深浅双主题确认/警告/提示弹窗组件（全面替代简陋的原生 QMessageBox）.

视觉语言与主界面（工具栏 / 仓库导航 / 文件变更列表 / 提交区卡片）保持完全一致：
- 柔和圆角矢量语义徽标（自绘 2x 抗锯齿 QPainter）
- 中间文件/明细清单自动识别路径：文件名加亮前置、目录路径弱化后置，采用清爽无衬线字号
- 底部全宽浅层色带操作条与圆角按钮
"""

import re
from typing import List, Optional, Tuple

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ..theme import get_theme


def _render_semantic_badge(kind: str, is_light: bool, size: int = 38) -> QPixmap:
    """绘制 2x 高清抗锯齿圆角矢量语义图标."""
    scale = 2
    s = float(size * scale)
    pm = QPixmap(int(s), int(s))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    palettes = {
        "danger": (
            "#CF222E" if is_light else "#F85149",
            "#FFEBE9" if is_light else "#3B1B1E",
            "#FF8182" if is_light else "#7B2C30",
        ),
        "warning": (
            "#9A6700" if is_light else "#F2C777",
            "#FFF8C5" if is_light else "#3B2E16",
            "#E3B341" if is_light else "#6E5423",
        ),
        "question": (
            "#0969DA" if is_light else "#6CB6FF",
            "#DDF4FF" if is_light else "#183B5E",
            "#80CCFF" if is_light else "#2F6CA3",
        ),
        "info": (
            "#1A7F37" if is_light else "#56D364",
            "#DAFBE1" if is_light else "#163822",
            "#82E09B" if is_light else "#26643A",
        ),
    }
    fg_hex, bg_hex, bd_hex = palettes.get(kind, palettes["info"])

    # 圆角方底
    p.setPen(QPen(QColor(bd_hex), 2.4))
    p.setBrush(QBrush(QColor(bg_hex)))
    p.drawRoundedRect(QRectF(2.0, 2.0, s - 4.0, s - 4.0), s * 0.26, s * 0.26)

    pen = QPen(QColor(fg_hex), s * 0.075, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if kind == "danger":
        # 三角警告外框 + 叹号
        tri = QPainterPath()
        tri.moveTo(s * 0.50, s * 0.22)
        tri.lineTo(s * 0.78, s * 0.73)
        tri.lineTo(s * 0.22, s * 0.73)
        tri.closeSubpath()
        p.drawPath(tri)
        p.drawLine(QPointF(s * 0.50, s * 0.40), QPointF(s * 0.50, s * 0.55))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(fg_hex)))
        p.drawEllipse(QPointF(s * 0.50, s * 0.64), s * 0.042, s * 0.042)
    elif kind == "warning":
        # 圆环 + 叹号
        p.drawEllipse(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))
        p.drawLine(QPointF(s * 0.50, s * 0.35), QPointF(s * 0.50, s * 0.53))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(fg_hex)))
        p.drawEllipse(QPointF(s * 0.50, s * 0.64), s * 0.042, s * 0.042)
    elif kind == "question":
        # 优雅问号弧线 + 点
        path = QPainterPath()
        path.moveTo(s * 0.37, s * 0.37)
        path.cubicTo(s * 0.37, s * 0.23, s * 0.64, s * 0.23, s * 0.63, s * 0.39)
        path.cubicTo(s * 0.63, s * 0.49, s * 0.50, s * 0.49, s * 0.50, s * 0.58)
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(fg_hex)))
        p.drawEllipse(QPointF(s * 0.50, s * 0.70), s * 0.044, s * 0.044)
    else:
        # 对勾
        p.drawLine(QPointF(s * 0.29, s * 0.52), QPointF(s * 0.44, s * 0.67))
        p.drawLine(QPointF(s * 0.44, s * 0.67), QPointF(s * 0.72, s * 0.35))

    p.end()
    pm.setDevicePixelRatio(float(scale))
    return pm


class _DetailListDelegate(QStyledItemDelegate):
    """弹窗明细列表自绘：小圆点 + 文件名加亮前置 + 目录路径弱化后置."""

    _BULLET_RE = re.compile(r"^\s*[•\-\*]\s*")

    def __init__(self, kind: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._kind = kind

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(200, 26)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        raw = str(index.data(Qt.DisplayRole) or "")
        text = self._BULLET_RE.sub("", raw).strip()
        is_ellipsis = text.startswith("...") or text.startswith("…")

        th = get_theme()
        is_light = th["name"] == "light"
        rect: QRect = option.rect

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 轻微斑马纹提升多行可读性
        if index.row() % 2 == 1:
            stripe = QColor("#F0F4F8" if is_light else "#22252B")
            painter.fillRect(rect, stripe)

        cy = float(rect.top() + rect.height() * 0.5)
        left_x = float(rect.left() + 10)

        # 左侧小色点
        dot_colors = {
            "danger": "#CF222E" if is_light else "#F85149",
            "warning": "#9A6700" if is_light else "#F2C777",
            "question": "#0969DA" if is_light else "#6CB6FF",
            "info": "#1A7F37" if is_light else "#56D364",
        }
        if not is_ellipsis:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(dot_colors.get(self._kind, dot_colors["info"]))))
            painter.drawEllipse(QPointF(left_x + 3.0, cy), 2.5, 2.5)
            left_x += 13.0

        avail_w = max(20, int(rect.right() - left_x - 10))
        norm = text.replace("\\", "/")

        # 判断是否为路径行（含 / 且不是说明文字）
        looks_like_path = ("/" in norm) and (not is_ellipsis) and (" " not in norm.split("/")[-1])

        base_font = QFont("Microsoft YaHei UI", 9)
        if looks_like_path:
            dir_part, name_part = norm.rsplit("/", 1)
            name_font = QFont(base_font)
            name_font.setBold(True)
            fm_name = QFontMetrics(name_font)

            dir_font = QFont("Microsoft YaHei UI", 8)
            fm_dir = QFontMetrics(dir_font)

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

            rem_w = avail_w - nw - 10
            if dir_part and rem_w > 24:
                elided_dir = fm_dir.elidedText(dir_part, Qt.ElideMiddle, rem_w)
                painter.setFont(dir_font)
                painter.setPen(dir_fg)
                painter.drawText(
                    QRectF(left_x + nw + 10.0, rect.top(), float(rem_w), float(rect.height())),
                    Qt.AlignVCenter | Qt.AlignLeft,
                    elided_dir,
                )
        else:
            painter.setFont(base_font)
            fg = QColor(th["text_muted"] if is_ellipsis else th["text_primary"])
            painter.setPen(fg)
            fm = QFontMetrics(base_font)
            elided = fm.elidedText(text, Qt.ElideRight, avail_w)
            painter.drawText(
                QRectF(left_x, rect.top(), float(avail_w), float(rect.height())),
                Qt.AlignVCenter | Qt.AlignLeft,
                elided,
            )

        painter.restore()


class ModernDialog(QDialog):
    """统一风格的现代卡片式确认/提示弹窗，支持深浅双主题与纯中文语义按钮."""

    def __init__(
        self,
        parent: Optional[QWidget],
        window_title: str,
        headline: str,
        body: str = "",
        detail_text: str = "",
        kind: str = "info",  # "danger" | "warning" | "question" | "info"
        buttons: Optional[List[Tuple[str, str, str]]] = None,
        # buttons: [(key, label, style_role: "primary"|"danger"|"secondary"), ...]
        default_key: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle(window_title)
        self.setMinimumWidth(440)
        self.setMaximumWidth(560)
        self.chosen_key: str = ""

        th = get_theme()
        is_light = th["name"] == "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ================== 上半内容区 ==================
        content = QWidget(self)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(20, 18, 20, 16)
        content_layout.setSpacing(14)

        top_row = QHBoxLayout()
        top_row.setSpacing(14)
        top_row.setAlignment(Qt.AlignTop)

        badge = QLabel(content)
        badge.setFixedSize(38, 38)
        badge.setPixmap(_render_semantic_badge(kind, is_light, 38))
        badge.setStyleSheet("background: transparent; border: none;")
        top_row.addWidget(badge, 0, Qt.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(5)
        text_col.setContentsMargins(0, 1, 0, 0)

        lbl_head = QLabel(headline, content)
        lbl_head.setWordWrap(True)
        lbl_head.setStyleSheet(
            f"color: {th['text_strong']}; font-size: 13.5px; font-weight: 600; background: transparent; border: none;"
        )
        text_col.addWidget(lbl_head)

        if body:
            lbl_body = QLabel(body, content)
            lbl_body.setWordWrap(True)
            lbl_body.setStyleSheet(
                f"color: {th['text_muted']}; font-size: 12px; background: transparent; border: none;"
            )
            text_col.addWidget(lbl_body)

        top_row.addLayout(text_col, 1)
        content_layout.addLayout(top_row)

        # 可选明细列表（统一为清爽自绘列表，文件名加亮、目录弱化、无多余空白）
        lines = [ln for ln in detail_text.strip().splitlines() if ln.strip()]
        if lines:
            lst = QListWidget(content)
            lst.setSelectionMode(QAbstractItemView.NoSelection)
            lst.setFocusPolicy(Qt.NoFocus)
            lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            lst.setItemDelegate(_DetailListDelegate(kind, lst))
            for ln in lines:
                it = QListWidgetItem(ln)
                it.setToolTip(ln.lstrip("•-* "))
                lst.addItem(it)

            visible_rows = min(7, len(lines))
            lst.setFixedHeight(visible_rows * 26 + 8)
            list_bg = "#F6F8FA" if is_light else "#1A1C20"
            list_bd = "#D8DEE4" if is_light else "#343841"
            lst.setStyleSheet(
                f"""
                QListWidget {{
                    background-color: {list_bg};
                    border: 1px solid {list_bd};
                    border-radius: 6px;
                    padding: 3px 0px;
                    outline: none;
                }}
                """
            )
            content_layout.addWidget(lst)

        root.addWidget(content, 1)

        # ================== 底部全宽色带操作栏 ==================
        footer = QFrame(self)
        footer.setObjectName("DialogFooter")
        footer_bg = "#F3F6FA" if is_light else "#23252A"
        footer_bd = "#D8DEE4" if is_light else "#343841"
        footer.setStyleSheet(
            f"""
            QFrame#DialogFooter {{
                background-color: {footer_bg};
                border-top: 1px solid {footer_bd};
            }}
            """
        )

        btn_row = QHBoxLayout(footer)
        btn_row.setContentsMargins(18, 11, 18, 11)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        btn_specs = buttons or [("ok", "我知道了", "primary")]
        danger_qss = (
            "QPushButton { background-color: #C93737; border: 1px solid #E05252; color: #FFFFFF; "
            "font-size: 12.5px; font-weight: 600; border-radius: 6px; padding: 5px 16px; min-width: 78px; }"
            "QPushButton:hover { background-color: #DC4545; border-color: #FF6B6B; }"
            "QPushButton:pressed { background-color: #A82828; }"
        )
        primary_qss = (
            f"QPushButton {{ background-color: {'#0969DA' if is_light else '#0E639C'}; "
            f"border: 1px solid {'#0550AE' if is_light else '#1F8AD2'}; color: #FFFFFF; "
            "font-size: 12.5px; font-weight: 600; border-radius: 6px; padding: 5px 16px; min-width: 78px; }"
            f"QPushButton:hover {{ background-color: {'#0550AE' if is_light else '#1177BB'}; }}"
        )
        sec_bg = "#FFFFFF" if is_light else "#2E3138"
        sec_bd = "#CFD7DF" if is_light else "#434854"
        sec_fg = "#1F2328" if is_light else "#E6EAF0"
        sec_hbg = "#EEF4FC" if is_light else "#383D47"
        secondary_qss = (
            f"QPushButton {{ background-color: {sec_bg}; border: 1px solid {sec_bd}; color: {sec_fg}; "
            "font-size: 12.5px; border-radius: 6px; padding: 5px 15px; min-width: 74px; }"
            f"QPushButton:hover {{ background-color: {sec_hbg}; }}"
        )

        for key, label, role in btn_specs:
            btn = QPushButton(label, footer)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(30)
            if role == "danger":
                btn.setStyleSheet(danger_qss)
            elif role == "primary":
                btn.setStyleSheet(primary_qss)
            else:
                btn.setStyleSheet(secondary_qss)

            if key == default_key:
                btn.setDefault(True)
                btn.setFocus()
            else:
                btn.setAutoDefault(False)

            btn.clicked.connect(lambda _chk=False, k=key: self._finish(k))
            btn_row.addWidget(btn)

        root.addWidget(footer)
        self.adjustSize()

    def _finish(self, key: str) -> None:
        self.chosen_key = key
        if key == "cancel":
            self.reject()
        else:
            self.accept()


def ask_confirm(
    parent: Optional[QWidget],
    title: str,
    headline: str,
    body: str = "",
    detail_text: str = "",
    kind: str = "question",
    confirm_text: str = "确定",
    cancel_text: str = "取消",
    danger: bool = False,
) -> bool:
    """弹出美观的中文确认框，返回 True 表示用户点击了确认按钮."""
    confirm_role = "danger" if danger else "primary"
    actual_kind = "danger" if (danger and kind == "question") else kind
    default_key = "cancel" if danger else "confirm"
    dlg = ModernDialog(
        parent=parent,
        window_title=title,
        headline=headline,
        body=body,
        detail_text=detail_text,
        kind=actual_kind,
        buttons=[
            ("cancel", cancel_text, "secondary"),
            ("confirm", confirm_text, confirm_role),
        ],
        default_key=default_key,
    )
    dlg.exec()
    return dlg.chosen_key == "confirm"


def ask_choice(
    parent: Optional[QWidget],
    title: str,
    headline: str,
    body: str = "",
    detail_text: str = "",
    kind: str = "question",
    buttons: Optional[List[Tuple[str, str, str]]] = None,
    default_key: str = "",
) -> str:
    """弹出多选项中文对话框，返回所点击按钮对应的 key（取消/关闭返回 '' 或 'cancel'）."""
    dlg = ModernDialog(
        parent=parent,
        window_title=title,
        headline=headline,
        body=body,
        detail_text=detail_text,
        kind=kind,
        buttons=buttons,
        default_key=default_key,
    )
    dlg.exec()
    return dlg.chosen_key


def show_info(
    parent: Optional[QWidget],
    title: str,
    headline: str,
    body: str = "",
    kind: str = "info",
) -> None:
    """弹出单按钮中文提示框."""
    dlg = ModernDialog(
        parent=parent,
        window_title=title,
        headline=headline,
        body=body,
        kind=kind,
        buttons=[("ok", "我知道了", "primary")],
        default_key="ok",
    )
    dlg.exec()
