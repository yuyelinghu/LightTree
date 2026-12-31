"""左侧仓库层级树与分支/远端/Stash 导航栏.

上半区采用自绘树状连线与双行卡片徽标的 RepoTreeWidget：
- 真实父子树节点结构，支持按工程整组折叠/展开（自动记忆折叠状态）；
- 自绘连续抗锯齿树状引导线（│ / ├─ / └─），多层嵌套父子关系（如 MiniGame -> AssetRuntime -> CommonResource -> Script）一目了然；
- 顶层根仓库区块化加粗高亮，右侧对齐显示未提交变更数（橙色胶囊）与远端待同步数（蓝色胶囊）。
"""

import os
from typing import Dict, List, Optional, Set

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..icons import build_toolbar_icons
from ..models import BranchInfo, RepoSummary, StashEntry
from ..theme import get_theme

ROLE_REPO_PATH = Qt.UserRole
ROLE_REPO_DEPTH = Qt.UserRole + 1
ROLE_REPO_SUMMARY = Qt.UserRole + 2
ROLE_IS_ACTIVE = Qt.UserRole + 3
ROLE_IS_CHECKED = Qt.UserRole + 4
ROLE_NAV_INFO = Qt.UserRole + 10


def _row_bg_color(is_active: bool, is_hover: bool, depth: int) -> QColor:
    th = get_theme()
    if is_active:
        return QColor(th["repo_row_active"])
    if is_hover:
        return QColor(th["repo_row_hover"])
    if depth == 0:
        return QColor(th["repo_row_root"])
    return QColor(th["repo_row_child"])


class RepoItemDelegate(QStyledItemDelegate):
    """自绘双行仓库条目：上行仓库名 + 右侧状态胶囊，下行分支名（缓存字体对象避免高频重绘分配）."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._font_cache_key: str = ""
        self._badge_font: Optional[QFont] = None
        self._fm_badge: Optional[QFontMetrics] = None
        self._title_root_font: Optional[QFont] = None
        self._fm_title_root: Optional[QFontMetrics] = None
        self._title_child_font: Optional[QFont] = None
        self._fm_title_child: Optional[QFontMetrics] = None
        self._title_child_bold_font: Optional[QFont] = None
        self._fm_title_child_bold: Optional[QFontMetrics] = None
        self._branch_font: Optional[QFont] = None
        self._fm_branch: Optional[QFontMetrics] = None

    def _ensure_fonts(self, base_font: QFont) -> None:
        key = base_font.key()
        if key == self._font_cache_key and self._fm_badge is not None:
            return
        self._font_cache_key = key

        bf = QFont(base_font)
        bf.setPointSizeF(8.5)
        bf.setBold(True)
        self._badge_font = bf
        self._fm_badge = QFontMetrics(bf)

        tr = QFont(base_font)
        tr.setPointSizeF(10.2)
        tr.setBold(True)
        self._title_root_font = tr
        self._fm_title_root = QFontMetrics(tr)

        tc = QFont(base_font)
        tc.setPointSizeF(9.6)
        tc.setBold(False)
        self._title_child_font = tc
        self._fm_title_child = QFontMetrics(tc)

        tcb = QFont(base_font)
        tcb.setPointSizeF(9.6)
        tcb.setBold(True)
        self._title_child_bold_font = tcb
        self._fm_title_child_bold = QFontMetrics(tcb)

        brf = QFont(base_font)
        brf.setPointSizeF(8.6)
        self._branch_font = brf
        self._fm_branch = QFontMetrics(brf)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        depth = index.data(ROLE_REPO_DEPTH) or 0
        return QSize(180, 46 if depth == 0 else 42)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        path: str = index.data(ROLE_REPO_PATH) or ""
        depth: int = index.data(ROLE_REPO_DEPTH) or 0
        summary: Optional[RepoSummary] = index.data(ROLE_REPO_SUMMARY)
        is_active: bool = bool(index.data(ROLE_IS_ACTIVE))
        is_hover = bool(option.state & QStyle.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        th = get_theme()
        rect: QRect = option.rect
        bg = _row_bg_color(is_active, is_hover, depth)
        painter.fillRect(rect, bg)

        # 顶层根仓库顶部分隔线，强化不同大工程之间的分组边界
        if depth == 0 and index.row() > 0:
            painter.setPen(QPen(QColor(th["repo_sep_root"]), 1.0))
            painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())
        else:
            painter.setPen(QPen(QColor(th["repo_sep_child"]), 1.0))
            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

        # 右侧胶囊徽标计算（先从右往左排胶囊，剩余宽度留给仓库标题防挤压）
        self._ensure_fonts(option.font)
        right_x = float(rect.right() - 8)
        top_row_cy = float(rect.top() + (15 if depth == 0 else 14))

        badge_font = self._badge_font
        fm_badge = self._fm_badge

        pills = []
        if summary and summary.is_valid:
            dirty = summary.staged_count + summary.unstaged_count
            if summary.behind > 0:
                pills.append((f"↓{summary.behind}", *th["repo_pill_behind"]))
            if summary.ahead > 0:
                pills.append((f"↑{summary.ahead}", *th["repo_pill_ahead"]))
            if dirty > 0:
                pills.append((f"● {dirty}", *th["repo_pill_dirty"]))
        elif summary and not summary.is_valid:
            pills.append(("无效", *th["repo_pill_invalid"]))

        painter.setFont(badge_font)
        for txt, fg_hex, bg_hex, bd_hex in pills:
            tw = fm_badge.horizontalAdvance(txt)
            pw = tw + 11.0
            ph = 16.0
            px = right_x - pw
            py = top_row_cy - ph * 0.5
            if px < rect.left() + 60:
                break
            prect = QRectF(px, py, pw, ph)
            painter.setPen(QPen(QColor(bd_hex), 1.0))
            painter.setBrush(QBrush(QColor(bg_hex)))
            painter.drawRoundedRect(prect, 4.0, 4.0)
            painter.setPen(QColor(fg_hex))
            painter.drawText(prect, Qt.AlignCenter, txt)
            right_x = px - 4.0

        # 第一行：复选框 + 层级色块图标 + 仓库名称
        norm_p = os.path.normpath(path)
        base_name = os.path.basename(norm_p) or norm_p
        if depth == 0:
            parent_dir = os.path.basename(os.path.dirname(norm_p))
            display_title = f"{base_name}  ({parent_dir})" if parent_dir else base_name
        else:
            display_title = base_name

        left_x = float(rect.left() + 4)

        # 绘制精致勾选框（支持批量 Fetch / Pull / Push）
        is_checked: bool = bool(index.data(ROLE_IS_CHECKED))
        cb_rect = QRectF(left_x, top_row_cy - 6.5, 13.0, 13.0)
        if is_checked:
            cb_fill = QColor("#0969DA" if th["name"] == "light" else "#0E639C")
            cb_bd = QColor("#0550AE" if th["name"] == "light" else "#3794FF")
            painter.setPen(QPen(cb_bd, 1.2))
            painter.setBrush(QBrush(cb_fill))
            painter.drawRoundedRect(cb_rect, 3.0, 3.0)
            # 画白色对勾 ✓
            chk_pen = QPen(QColor("#FFFFFF"), 1.8)
            chk_pen.setCapStyle(Qt.RoundCap)
            chk_pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(chk_pen)
            chk_path = QPainterPath(QPointF(cb_rect.left() + 3.0, cb_rect.top() + 6.7))
            chk_path.lineTo(QPointF(cb_rect.left() + 5.6, cb_rect.top() + 9.4))
            chk_path.lineTo(QPointF(cb_rect.left() + 10.2, cb_rect.top() + 3.8))
            painter.drawPath(chk_path)
        else:
            cb_bd = QColor("#8C959F" if th["name"] == "light" else "#5A6475")
            cb_bg = QColor("#FFFFFF" if th["name"] == "light" else "#1A1B1F")
            painter.setPen(QPen(cb_bd, 1.2))
            painter.setBrush(QBrush(cb_bg))
            painter.drawRoundedRect(cb_rect, 3.0, 3.0)

        left_x += 18.0

        # 绘制精致小文件夹/模块色标方块，区分根工程与各级子模块
        icon_colors = th["graph_lane_colors"][:4]
        ic_col = QColor(icon_colors[min(depth, len(icon_colors) - 1)])
        icon_rect = QRectF(left_x, top_row_cy - 5.0, 10.0, 10.0)
        if depth == 0:
            painter.setPen(QPen(ic_col.darker(115) if th["name"] == "light" else ic_col.lighter(125), 1.2))
            painter.setBrush(QBrush(ic_col))
            painter.drawRoundedRect(icon_rect, 2.5, 2.5)
        else:
            fill_sub = ic_col.lighter(175) if th["name"] == "light" else ic_col.darker(220)
            painter.setPen(QPen(ic_col, 1.3))
            painter.setBrush(QBrush(fill_sub))
            painter.drawRoundedRect(QRectF(left_x + 0.5, top_row_cy - 4.5, 9.0, 9.0), 2.0, 2.0)

        left_x += 15.0

        if depth == 0:
            title_font = self._title_root_font
            fm_title = self._fm_title_root
        elif is_active:
            title_font = self._title_child_bold_font
            fm_title = self._fm_title_child_bold
        else:
            title_font = self._title_child_font
            fm_title = self._fm_title_child
        painter.setFont(title_font)

        avail_title_w = max(20, int(right_x - left_x - 4))
        if is_active:
            title_fg = QColor(th["repo_title_active"])
        elif depth == 0:
            title_fg = QColor(th["repo_title_root"])
        else:
            title_fg = QColor(th["repo_title_child"])

        painter.setPen(title_fg)
        elided_title = fm_title.elidedText(display_title, Qt.ElideRight, avail_title_w)
        painter.drawText(
            QRectF(left_x, top_row_cy - 9.0, float(avail_title_w), 18.0),
            Qt.AlignVCenter | Qt.AlignLeft,
            elided_title,
        )

        # 第二行：当前分支名（自绘圆点标识，去掉粗糙 Emoji）
        branch_font = self._branch_font
        fm_branch = self._fm_branch
        painter.setFont(branch_font)

        bot_y = float(rect.top() + (26 if depth == 0 else 23))
        branch_left = left_x
        if summary and summary.is_valid:
            branch_txt = summary.branch
            branch_fg = QColor(th["repo_branch_active"] if is_active else th["repo_branch"])
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(branch_fg))
            painter.drawEllipse(QPointF(branch_left + 3.0, bot_y + 8.0), 2.5, 2.5)
            branch_left += 10.0
        elif summary and not summary.is_valid:
            branch_txt = summary.error or "目录无效"
            branch_fg = QColor("#CF222E" if th["name"] == "light" else "#F48771")
        else:
            branch_txt = "正在读取分支..."
            branch_fg = QColor(th["text_subtle"])

        avail_branch_w = max(20, int(rect.right() - branch_left - 8))
        painter.setPen(branch_fg)
        elided_branch = fm_branch.elidedText(branch_txt, Qt.ElideRight, avail_branch_w)
        painter.drawText(
            QRectF(branch_left, bot_y, float(avail_branch_w), 16.0),
            Qt.AlignVCenter | Qt.AlignLeft,
            elided_branch,
        )

        painter.restore()


class RepoTreeWidget(QTreeWidget):
    """自绘左侧缩进区树状引导线（│ / ├─ / └─）、勾选框点击拦截与折叠三角的仓库层级树."""

    INDENT = 18
    checkbox_toggled = Signal(object)  # QTreeWidgetItem

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._hover_y: int = -1
        self.setHeaderHidden(True)
        self.setIndentation(self.INDENT)
        self.setRootIsDecorated(True)
        self.setUniformRowHeights(False)
        self.setAnimated(True)
        self.setMouseTracking(True)
        self.setItemDelegate(RepoItemDelegate(self))
        self.apply_theme()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self._hover_y = pos.y()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_y = -1
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            item = self.itemAt(pos)
            if item is not None:
                vrect = self.visualItemRect(item)
                # 仅当点击落在复选框命中区内时切换勾选，不干扰当前激活仓库切换
                if vrect.left() <= pos.x() <= vrect.left() + 21:
                    self.checkbox_toggled.emit(item)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def apply_theme(self) -> None:
        th = get_theme()
        self.setStyleSheet(
            f"""
            QTreeWidget {{
                background-color: {th['repo_tree_bg']};
                border: 1px solid {th['repo_tree_border']};
                border-radius: 4px;
            }}
            """
        )
        self.viewport().update()

    def drawBranches(self, painter: QPainter, rect: QRect, index: QModelIndex) -> None:
        item = self.itemFromIndex(index)
        if item is None:
            return

        depth: int = index.data(ROLE_REPO_DEPTH) or 0
        is_active: bool = bool(index.data(ROLE_IS_ACTIVE))
        is_hover = rect.top() <= self._hover_y <= rect.bottom()

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1. 填充与右侧内容区完全一致的整行背景色
        th = get_theme()
        bg = _row_bg_color(is_active, is_hover, depth)
        painter.fillRect(rect, bg)

        if depth == 0 and index.row() > 0:
            painter.setPen(QPen(QColor(th["repo_sep_root"]), 1.0))
            painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())
        else:
            painter.setPen(QPen(QColor(th["repo_sep_child"]), 1.0))
            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

        # 当前激活仓库在最左边缘画 3px 亮蓝指示竖条
        if is_active:
            painter.fillRect(QRect(0, rect.top(), 3, rect.height()), QColor(th["repo_active_bar"]))

        top_y = float(rect.top())
        bot_y = float(rect.bottom() + 1)
        mid_y = float(rect.top() + (15 if depth == 0 else 14))

        # 收集祖先链: [root(d=0), ..., self(d=depth)]
        chain: List[QTreeWidgetItem] = []
        cur: Optional[QTreeWidgetItem] = item
        while cur is not None:
            chain.append(cur)
            cur = cur.parent()
        chain.reverse()

        def _has_next_sibling(node: QTreeWidgetItem) -> bool:
            p = node.parent()
            if p is None:
                return False
            idx_in_p = p.indexOfChild(node)
            return 0 <= idx_in_p < (p.childCount() - 1)

        line_pen = QPen(QColor(th["repo_line_active"] if is_active else th["repo_line"]), 1.4)
        painter.setPen(line_pen)

        # 2. 绘制外层祖先贯穿竖线 │
        for d in range(0, depth - 1):
            descendant_at_next = chain[d + 1]
            if _has_next_sibling(descendant_at_next):
                gx = float(d * self.INDENT + self.INDENT * 0.5)
                painter.drawLine(QPointF(gx, top_y), QPointF(gx, bot_y))

        # 3. 绘制父节点到当前节点的 ├─ 或 └─ 折线
        has_children = item.childCount() > 0
        sx = float(depth * self.INDENT + self.INDENT * 0.5)

        if depth >= 1:
            px = float((depth - 1) * self.INDENT + self.INDENT * 0.5)
            if _has_next_sibling(item):
                painter.drawLine(QPointF(px, top_y), QPointF(px, bot_y))
            else:
                painter.drawLine(QPointF(px, top_y), QPointF(px, mid_y))

            arm_end_x = (sx - 6.0) if has_children else (sx + 2.0)
            painter.drawLine(QPointF(px, mid_y), QPointF(arm_end_x, mid_y))

            if not has_children:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(th["repo_dot_active"] if is_active else th["repo_dot"])))
                painter.drawEllipse(QPointF(arm_end_x, mid_y), 2.2, 2.2)

        # 4. 若当前节点自身拥有子仓库：绘制展开引出线与 ▼ / ▶ 折叠箭头
        if has_children:
            if item.isExpanded():
                painter.setPen(line_pen)
                painter.drawLine(QPointF(sx, mid_y + 6.5), QPointF(sx, bot_y))

            tri_color = QColor(th["repo_tri_active"] if is_active else th["repo_tri"])
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(tri_color))
            if item.isExpanded():
                poly = QPolygonF(
                    [
                        QPointF(sx - 4.2, mid_y - 2.2),
                        QPointF(sx + 4.2, mid_y - 2.2),
                        QPointF(sx, mid_y + 3.2),
                    ]
                )
            else:
                poly = QPolygonF(
                    [
                        QPointF(sx - 2.4, mid_y - 4.2),
                        QPointF(sx + 3.4, mid_y),
                        QPointF(sx - 2.4, mid_y + 4.2),
                    ]
                )
            painter.drawPolygon(poly)

        painter.restore()


class NavItemDelegate(QStyledItemDelegate):
    """自绘仓库导航树条目：高清矢量图标、路径分层着色、右侧胶囊计数与领先/落后徽标."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._icons: Dict[str, object] = {}
        self._icon_theme: str = ""

    def _get_icons(self) -> Dict[str, object]:
        th_name = get_theme()["name"]
        if th_name != self._icon_theme or not self._icons:
            self._icons = build_toolbar_icons(th_name)
            self._icon_theme = th_name
        return self._icons

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        info = index.data(ROLE_NAV_INFO) or {}
        kind = info.get("kind", "")
        if kind == "view":
            return QSize(160, 30)
        if kind == "group":
            return QSize(160, 28)
        return QSize(160, 26)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        info = index.data(ROLE_NAV_INFO) or {}
        kind = info.get("kind", "")
        title = info.get("title") or (index.data(Qt.DisplayRole) or "")

        th = get_theme()
        is_light = th["name"] == "light"
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hover = bool(option.state & QStyle.State_MouseOver)
        is_current = bool(info.get("is_current", False))

        rect: QRect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1. 行背景
        if is_selected:
            bg = QColor(th["repo_row_active"])
        elif is_hover:
            bg = QColor(th["repo_row_hover"])
        elif is_current:
            bg = QColor("#EDF6FF" if is_light else "#1B2836")
        else:
            bg = QColor(th["graph_row_bg"])
        painter.fillRect(rect, bg)

        # 分组顶部分隔微线（使 工作区/历史 与 本地分支/远端分支/贮藏 层次清晰）
        if kind == "group" and info.get("sep_top", False):
            painter.setPen(QPen(QColor(th["repo_sep_root"]), 1.0))
            painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())

        # 2. 右侧胶囊徽标（先从右往左排，再留剩余宽度给标题）
        right_x = float(rect.right() - 8)
        cy = float(rect.top() + rect.height() * 0.5)

        badge_font = QFont(option.font)
        badge_font.setPointSizeF(8.2)
        badge_font.setBold(True)
        fm_badge = QFontMetrics(badge_font)

        pills = []
        if kind == "view":
            btxt = info.get("badge_text", "")
            bkind = info.get("badge_kind", "")
            if btxt:
                if bkind == "dirty":
                    pills.append((btxt, *th["repo_pill_dirty"]))
                else:
                    fg = "#57606A" if is_light else "#8B949E"
                    pbg = "#EAEFF4" if is_light else "#2B2F37"
                    pbd = "#D0D7DE" if is_light else "#3E4450"
                    pills.append((btxt, fg, pbg, pbd))
        elif kind in ("group", "remote_host"):
            cnt = info.get("count")
            if cnt is not None:
                fg = "#57606A" if is_light else "#9DA5B4"
                pbg = "#EAEFF4" if is_light else "#2A2E36"
                pbd = "#D0D7DE" if is_light else "#3B404C"
                pills.append((str(cnt), fg, pbg, pbd))
        elif kind == "local_branch":
            behind = int(info.get("behind", 0) or 0)
            ahead = int(info.get("ahead", 0) or 0)
            if behind > 0:
                pills.append((f"↓{behind}", *th["repo_pill_behind"]))
            if ahead > 0:
                pills.append((f"↑{ahead}", *th["repo_pill_ahead"]))
            if is_current:
                fg = "#0969DA" if is_light else "#79C0FF"
                pbg = "#DDF4FF" if is_light else "#183B5E"
                pbd = "#80CCFF" if is_light else "#2F6CA3"
                pills.append(("当前", fg, pbg, pbd))
        elif kind == "stash":
            dstr = info.get("date_str", "")
            if dstr:
                fg = "#57606A" if is_light else "#8B949E"
                pbg = "#F0F3F6" if is_light else "#262A32"
                pbd = "#D8DEE4" if is_light else "#383E49"
                pills.append((dstr, fg, pbg, pbd))

        painter.setFont(badge_font)
        for txt, fg_hex, bg_hex, bd_hex in pills:
            tw = fm_badge.horizontalAdvance(txt)
            pw = max(20.0, tw + 10.0)
            ph = 16.0
            px = right_x - pw
            py = cy - ph * 0.5
            if px < rect.left() + 56:
                break
            prect = QRectF(px, py, pw, ph)
            painter.setPen(QPen(QColor(bd_hex), 1.0))
            painter.setBrush(QBrush(QColor(bg_hex)))
            painter.drawRoundedRect(prect, 8.0, 8.0)
            painter.setPen(QColor(fg_hex))
            painter.drawText(prect, Qt.AlignCenter, txt)
            right_x = px - 4.0

        # 3. 左侧图标 / 指示点
        left_x = float(rect.left() + 4)
        icon_key = info.get("icon_key", "")
        if icon_key:
            icons = self._get_icons()
            ic = icons.get(icon_key)
            if ic is not None:
                ic_sz = 15
                ic.paint(painter, QRect(int(left_x), int(cy - ic_sz * 0.5), ic_sz, ic_sz))
                left_x += ic_sz + 7.0
        elif kind == "local_branch":
            if is_current:
                dot_col = QColor("#1A7F37" if is_light else "#56D364")
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(dot_col))
                painter.drawEllipse(QPointF(left_x + 4.5, cy), 3.6, 3.6)
            else:
                dot_col = QColor("#8C959F" if is_light else "#5E6878")
                painter.setPen(QPen(dot_col, 1.3))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(QPointF(left_x + 4.5, cy), 2.8, 2.8)
            left_x += 15.0
        elif kind == "remote_branch":
            dot_col = QColor("#0969DA" if is_light else "#4FC1FF")
            painter.setPen(QPen(dot_col, 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(left_x + 4.5, cy), 2.6, 2.6)
            left_x += 15.0
        elif kind == "stash":
            dot_col = QColor("#B45309" if is_light else "#F2C777")
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(dot_col))
            painter.drawRoundedRect(QRectF(left_x + 1.5, cy - 3.0, 6.0, 6.0), 1.5, 1.5)
            left_x += 14.0

        # 4. 标题文字（分支路径前缀弱化 + 末端分支名加亮，方便快速扫读）
        text_font = QFont(option.font)
        if kind == "view":
            text_font.setPointSizeF(9.5)
            text_font.setBold(True)
        elif kind == "group":
            text_font.setPointSizeF(9.0)
            text_font.setBold(True)
        elif kind == "remote_host":
            text_font.setPointSizeF(9.0)
            text_font.setBold(True)
        else:
            text_font.setPointSizeF(9.2)
            text_font.setBold(is_current)

        painter.setFont(text_font)
        fm = QFontMetrics(text_font)
        avail_w = max(20, int(right_x - left_x - 4))

        if is_selected:
            main_fg = QColor(th["repo_title_active"])
            prefix_fg = QColor("#4A6A8A" if is_light else "#9EC4E8")
        elif is_current:
            main_fg = QColor("#0969DA" if is_light else "#79C0FF")
            prefix_fg = QColor("#4A83C8" if is_light else "#5895CE")
        elif kind == "view" and info.get("badge_kind") == "dirty":
            main_fg = QColor(th["dirty_accent"])
            prefix_fg = main_fg
        elif kind == "group":
            main_fg = QColor("#32383F" if is_light else "#C8D0DC")
            prefix_fg = main_fg
        elif kind == "remote_host":
            main_fg = QColor("#0969DA" if is_light else "#79C0FF")
            prefix_fg = main_fg
        else:
            main_fg = QColor(th["text_primary"])
            prefix_fg = QColor("#6E7781" if is_light else "#848E9C")

        elided = fm.elidedText(title, Qt.ElideRight, avail_w)
        if kind in ("local_branch", "remote_branch") and "/" in elided:
            last_slash = elided.rfind("/")
            prefix_part = elided[: last_slash + 1]
            leaf_part = elided[last_slash + 1 :]
            pw = fm.horizontalAdvance(prefix_part)
            painter.setPen(prefix_fg)
            painter.drawText(QRectF(left_x, rect.top(), float(pw + 2), float(rect.height())), Qt.AlignVCenter | Qt.AlignLeft, prefix_part)
            painter.setPen(main_fg)
            painter.drawText(
                QRectF(left_x + pw, rect.top(), float(max(10, avail_w - pw)), float(rect.height())),
                Qt.AlignVCenter | Qt.AlignLeft,
                leaf_part,
            )
        else:
            painter.setPen(main_fg)
            painter.drawText(
                QRectF(left_x, rect.top(), float(avail_w), float(rect.height())),
                Qt.AlignVCenter | Qt.AlignLeft,
                elided,
            )

        painter.restore()


class NavTreeWidget(QTreeWidget):
    """仓库导航树：自绘高对比度展开/折叠三角 + 选中左侧指示条 + 统一行背景."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setIndentation(16)
        self.setUniformRowHeights(False)
        self.setAnimated(True)
        self.setMouseTracking(True)
        self.setItemDelegate(NavItemDelegate(self))
        self.apply_theme()

    def apply_theme(self) -> None:
        th = get_theme()
        self.setStyleSheet(
            f"""
            QTreeWidget {{
                background-color: {th['graph_row_bg']};
                border: 1px solid {th['repo_tree_border']};
                border-radius: 5px;
                outline: none;
            }}
            """
        )
        self.viewport().update()

    def drawBranches(self, painter: QPainter, rect: QRect, index: QModelIndex) -> None:
        item = self.itemFromIndex(index)
        if item is None:
            return

        th = get_theme()
        is_light = th["name"] == "light"
        is_selected = self.selectionModel().isSelected(index) if self.selectionModel() else False
        info = index.data(ROLE_NAV_INFO) or {}
        is_current = bool(info.get("is_current", False))
        cursor_pos = self.viewport().mapFromGlobal(self.cursor().pos())
        row_full = QRect(0, rect.top(), self.viewport().width(), rect.height())
        is_hover = self.underMouse() and row_full.contains(cursor_pos)

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        if is_selected:
            painter.fillRect(rect, QColor(th["repo_row_active"]))
        elif is_hover:
            painter.fillRect(rect, QColor(th["repo_row_hover"]))
        elif is_current:
            painter.fillRect(rect, QColor("#EDF6FF" if is_light else "#1B2836"))
        else:
            painter.fillRect(rect, QColor(th["graph_row_bg"]))

        if info.get("kind") == "group" and info.get("sep_top", False):
            painter.setPen(QPen(QColor(th["repo_sep_root"]), 1.0))
            painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())

        if is_selected:
            painter.fillRect(QRect(0, rect.top(), 3, rect.height()), QColor(th["repo_active_bar"]))

        if item.childCount() > 0:
            indent = self.indentation()
            cx = float(rect.right() - indent * 0.5)
            cy = float(rect.top()) + rect.height() * 0.5

            if is_selected:
                tri_col = QColor("#FFFFFF" if not is_light else "#0550AE")
            else:
                tri_col = QColor("#C8D1E0" if not is_light else "#57606A")

            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(tri_col))
            if item.isExpanded():
                poly = QPolygonF(
                    [
                        QPointF(cx - 4.0, cy - 2.0),
                        QPointF(cx + 4.0, cy - 2.0),
                        QPointF(cx, cy + 3.2),
                    ]
                )
            else:
                poly = QPolygonF(
                    [
                        QPointF(cx - 2.2, cy - 4.0),
                        QPointF(cx + 3.4, cy),
                        QPointF(cx - 2.2, cy + 4.0),
                    ]
                )
            painter.drawPolygon(poly)

        painter.restore()


class RepoSidebar(QWidget):
    """左侧栏：上半部为父子树状多仓库面板，下半部展示当前仓库工作区/历史/分支/Stash."""

    repo_selected = Signal(str)
    add_repo_requested = Signal()
    scan_related_requested = Signal(str)
    remove_repo_requested = Signal(str)
    remove_repo_tree_requested = Signal(str)
    open_explorer_requested = Signal(str)
    open_terminal_requested = Signal(str)

    # 视图切换: ("workspace", "") 或 ("history", branch_or_empty)
    view_mode_requested = Signal(str, str)
    checkout_branch_requested = Signal(str, bool)  # (branch_name, is_remote)
    create_branch_from_requested = Signal(str)     # start_point
    delete_branch_requested = Signal(str)          # branch_name
    delete_remote_branch_requested = Signal(str)   # origin/branch
    cleanup_branches_requested = Signal()          # 打开批量清理本地不用分支弹窗
    merge_branch_requested = Signal(str)           # preselect_ref

    manage_remotes_requested = Signal()
    open_remote_web_requested = Signal(str)        # remote_name
    fetch_remote_requested = Signal(str)           # remote_name
    batch_action_requested = Signal(str, list)     # (action: 'fetch'|'pull'|'push', List[repo_paths])

    stash_preview_requested = Signal(object)       # StashEntry
    stash_action_requested = Signal(str, str)      # (action: 'apply'|'pop'|'drop', stash_ref)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._active_repo: str = ""
        self._all_repo_paths: List[str] = []
        self._summaries: Dict[str, RepoSummary] = {}
        self._repo_items: Dict[str, QTreeWidgetItem] = {}
        self._collapsed_paths: Set[str] = set()
        self._checked_paths: Set[str] = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        splitter = QSplitter(Qt.Vertical, self)

        # ---------------- 上半区：树状多仓库面板 ----------------
        repo_box = QWidget()
        repo_layout = QVBoxLayout(repo_box)
        repo_layout.setContentsMargins(6, 6, 6, 4)
        repo_layout.setSpacing(5)

        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        lbl = QLabel("仓库列表")
        lbl.setObjectName("SectionTitle")
        hdr.addWidget(lbl, 1)

        compact_btn_qss = "QPushButton { padding: 2px 7px; font-size: 12px; }"

        self.scan_btn = QPushButton("扫描子仓")
        self.scan_btn.setStyleSheet(compact_btn_qss)
        self.scan_btn.setToolTip("递归扫描当前选中仓库内部的所有嵌套子仓库")
        self.scan_btn.setFixedHeight(24)
        self.scan_btn.clicked.connect(self._on_scan_clicked)
        hdr.addWidget(self.scan_btn)

        self.add_btn = QPushButton("＋ 添加")
        self.add_btn.setStyleSheet(compact_btn_qss)
        self.add_btn.setToolTip("添加本地 Git 仓库（会自动一并扫描其下所有嵌套子仓库）")
        self.add_btn.setFixedHeight(24)
        self.add_btn.clicked.connect(self.add_repo_requested.emit)
        hdr.addWidget(self.add_btn)

        self.rm_btn = QPushButton("－ 移除")
        self.rm_btn.setObjectName("DangerButton")
        self.rm_btn.setStyleSheet("QPushButton { padding: 2px 7px; font-size: 12px; }")
        self.rm_btn.setToolTip("从列表中移除当前选中的仓库（不会删除本地磁盘文件，快捷键: Delete）")
        self.rm_btn.setFixedHeight(24)
        self.rm_btn.clicked.connect(self._on_remove_clicked)
        hdr.addWidget(self.rm_btn)
        repo_layout.addLayout(hdr)

        self.repo_tree = RepoTreeWidget(repo_box)
        self.repo_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.repo_tree.customContextMenuRequested.connect(self._on_repo_context_menu)
        self.repo_tree.itemClicked.connect(self._on_repo_item_clicked)
        self.repo_tree.checkbox_toggled.connect(self._on_repo_checkbox_toggled)
        self.repo_tree.itemExpanded.connect(self._on_repo_item_expanded)
        self.repo_tree.itemCollapsed.connect(self._on_repo_item_collapsed)
        repo_layout.addWidget(self.repo_tree, 1)

        # 底部批量操作条（针对勾选的多个仓库一键执行 Fetch / Pull / Push）
        self.batch_bar = QFrame(repo_box)
        self.batch_bar.setObjectName("BatchBar")
        batch_row = QHBoxLayout(self.batch_bar)
        batch_row.setContentsMargins(5, 4, 5, 4)
        batch_row.setSpacing(4)

        self.lbl_checked = QLabel("已选 0")
        self.lbl_checked.setAlignment(Qt.AlignCenter)
        batch_row.addWidget(self.lbl_checked)

        self.btn_chk_all = QPushButton("全选")
        self.btn_chk_all.setCursor(Qt.PointingHandCursor)
        self.btn_chk_all.setFixedHeight(26)
        self.btn_chk_all.clicked.connect(self._on_toggle_check_all)
        batch_row.addWidget(self.btn_chk_all)

        batch_row.addStretch(1)

        self.btn_batch_fetch = QPushButton("Fetch")
        self.btn_batch_fetch.setCursor(Qt.PointingHandCursor)
        self.btn_batch_fetch.setIconSize(QSize(14, 14))
        self.btn_batch_fetch.setFixedHeight(27)
        self.btn_batch_fetch.setToolTip("对所有勾选的仓库批量执行 git fetch --all --prune")
        self.btn_batch_fetch.clicked.connect(lambda: self._emit_batch_action("fetch"))
        batch_row.addWidget(self.btn_batch_fetch)

        self.btn_batch_pull = QPushButton("Pull")
        self.btn_batch_pull.setCursor(Qt.PointingHandCursor)
        self.btn_batch_pull.setIconSize(QSize(14, 14))
        self.btn_batch_pull.setFixedHeight(27)
        self.btn_batch_pull.setToolTip("对所有勾选的仓库批量执行 git pull（单仓冲突不影响其余仓库）")
        self.btn_batch_pull.clicked.connect(lambda: self._emit_batch_action("pull"))
        batch_row.addWidget(self.btn_batch_pull)

        self.btn_batch_push = QPushButton("Push")
        self.btn_batch_push.setCursor(Qt.PointingHandCursor)
        self.btn_batch_push.setIconSize(QSize(14, 14))
        self.btn_batch_push.setFixedHeight(27)
        self.btn_batch_push.setToolTip("对所有勾选的仓库批量推送本地领先提交（执行前确认清单）")
        self.btn_batch_push.clicked.connect(lambda: self._emit_batch_action("push"))
        batch_row.addWidget(self.btn_batch_push)

        repo_layout.addWidget(self.batch_bar)
        self._apply_batch_bar_theme()
        self._update_batch_bar_state()

        del_sc = QShortcut(QKeySequence(Qt.Key_Delete), self.repo_tree)
        del_sc.setContext(Qt.WidgetShortcut)
        del_sc.activated.connect(self._on_remove_clicked)

        splitter.addWidget(repo_box)

        # ---------------- 下半区：当前仓库导航树 ----------------
        nav_box = QWidget()
        nav_layout = QVBoxLayout(nav_box)
        nav_layout.setContentsMargins(6, 4, 6, 6)
        nav_layout.setSpacing(5)

        nav_hdr = QHBoxLayout()
        nav_hdr.setSpacing(6)
        nav_lbl = QLabel("仓库导航")
        nav_lbl.setObjectName("SectionTitle")
        nav_hdr.addWidget(nav_lbl)

        self.nav_filter_edit = QLineEdit()
        self.nav_filter_edit.setPlaceholderText("搜索分支 / Stash...")
        self.nav_filter_edit.setClearButtonEnabled(True)
        self.nav_filter_edit.setFixedHeight(24)
        self.nav_filter_edit.textChanged.connect(self._on_nav_filter_changed)
        nav_hdr.addWidget(self.nav_filter_edit, 1)
        nav_layout.addLayout(nav_hdr)

        self.nav_tree = NavTreeWidget()
        self.nav_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.nav_tree.customContextMenuRequested.connect(self._on_nav_context_menu)
        self.nav_tree.itemClicked.connect(self._on_nav_item_clicked)
        self.nav_tree.itemDoubleClicked.connect(self._on_nav_item_double_clicked)
        nav_layout.addWidget(self.nav_tree, 1)

        splitter.addWidget(nav_box)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 5)
        root.addWidget(splitter, 1)

        self._init_nav_skeleton()

    # ------------------------------------------------------------------
    # 父子仓库树构建与状态刷新
    # ------------------------------------------------------------------

    def set_repos(self, repo_paths: List[str], active_repo: str) -> None:
        self._active_repo = active_repo
        self._all_repo_paths = list(repo_paths)
        self._repo_items.clear()

        # 按路径长度从短到长排序确保父节点先于子节点创建，同级按字母序排列
        ordered = sorted(repo_paths, key=lambda p: p.lower())

        self.repo_tree.blockSignals(True)
        self.repo_tree.clear()

        for p in ordered:
            norm_p = os.path.normpath(p)
            key = norm_p.lower()

            # 寻找已创建的最深直接父仓库节点（例如 Script 的直接父仓是 CommonResource 而非 MiniGame）
            best_parent_item: Optional[QTreeWidgetItem] = None
            best_parent_len = -1
            parent_depth = -1
            for cand_key, cand_item in self._repo_items.items():
                prefix = cand_key.rstrip("\\/") + "\\"
                if key != cand_key and key.startswith(prefix) and len(cand_key) > best_parent_len:
                    best_parent_len = len(cand_key)
                    best_parent_item = cand_item
                    parent_depth = cand_item.data(0, ROLE_REPO_DEPTH) or 0

            depth = (parent_depth + 1) if best_parent_item is not None else 0
            if best_parent_item is not None:
                item = QTreeWidgetItem(best_parent_item)
            else:
                item = QTreeWidgetItem(self.repo_tree)

            summary = self._summaries.get(key)
            is_act = bool(active_repo and key == os.path.normpath(active_repo).lower())

            item.setData(0, ROLE_REPO_PATH, norm_p)
            item.setData(0, ROLE_REPO_DEPTH, depth)
            item.setData(0, ROLE_REPO_SUMMARY, summary)
            item.setData(0, ROLE_IS_ACTIVE, is_act)
            item.setData(0, ROLE_IS_CHECKED, key in self._checked_paths)
            item.setToolTip(0, self._build_repo_tooltip(norm_p, summary))

            self._repo_items[key] = item

        # 清理已不存在于列表中的旧勾选记录
        valid_keys = set(self._repo_items.keys())
        self._checked_paths = {k for k in self._checked_paths if k in valid_keys}

        # 恢复展开/折叠状态（默认全部展开）
        for key, item in self._repo_items.items():
            item.setExpanded(key not in self._collapsed_paths)
            if item.data(0, ROLE_IS_ACTIVE):
                self.repo_tree.setCurrentItem(item)

        self.repo_tree.blockSignals(False)
        self._update_batch_bar_state()
        self.repo_tree.viewport().update()

    def update_repo_summary(self, summary: RepoSummary) -> None:
        key = os.path.normpath(summary.path).lower()
        self._summaries[key] = summary
        item = self._repo_items.get(key)
        if item is not None:
            item.setData(0, ROLE_REPO_SUMMARY, summary)
            item.setToolTip(0, self._build_repo_tooltip(summary.path, summary))
            self.repo_tree.viewport().update()

    def _build_repo_tooltip(self, path: str, s: Optional[RepoSummary]) -> str:
        if not s:
            return path
        if not s.is_valid:
            return f"{path}\n状态: {s.error}"
        up = f" → {s.upstream}" if s.upstream else ""
        return (
            f"路径: {path}\n"
            f"分支: {s.branch}{up}\n"
            f"已暂存: {s.staged_count}   未暂存: {s.unstaged_count}   "
            f"待推送: ↑{s.ahead}   待拉取: ↓{s.behind}"
        )

    def _on_repo_item_expanded(self, item: QTreeWidgetItem) -> None:
        p = item.data(0, ROLE_REPO_PATH)
        if p:
            self._collapsed_paths.discard(os.path.normpath(p).lower())
            self.repo_tree.viewport().update()

    def _on_repo_item_collapsed(self, item: QTreeWidgetItem) -> None:
        p = item.data(0, ROLE_REPO_PATH)
        if p:
            self._collapsed_paths.add(os.path.normpath(p).lower())
            self.repo_tree.viewport().update()

    def _on_repo_checkbox_toggled(self, item: QTreeWidgetItem) -> None:
        """勾选/取消勾选仓库：若为父仓库，自动联动勾选/取消其下全部嵌套子仓库."""
        new_state = not bool(item.data(0, ROLE_IS_CHECKED))
        self._set_subtree_checked(item, new_state)
        self._update_batch_bar_state()
        self.repo_tree.viewport().update()

    def _set_subtree_checked(self, item: QTreeWidgetItem, checked: bool) -> None:
        p = item.data(0, ROLE_REPO_PATH)
        if p:
            key = os.path.normpath(p).lower()
            item.setData(0, ROLE_IS_CHECKED, checked)
            if checked:
                self._checked_paths.add(key)
            else:
                self._checked_paths.discard(key)
        for i in range(item.childCount()):
            self._set_subtree_checked(item.child(i), checked)

    def _on_toggle_check_all(self) -> None:
        all_checked = len(self._checked_paths) == len(self._repo_items) and len(self._repo_items) > 0
        target = not all_checked
        for key, item in self._repo_items.items():
            item.setData(0, ROLE_IS_CHECKED, target)
            if target:
                self._checked_paths.add(key)
            else:
                self._checked_paths.discard(key)
        self._update_batch_bar_state()
        self.repo_tree.viewport().update()

    def _apply_batch_bar_theme(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        icons = build_toolbar_icons(th["name"])
        self.btn_batch_fetch.setIcon(icons["fetch"])
        self.btn_batch_pull.setIcon(icons["pull"])
        self.btn_batch_push.setIcon(icons["push"])

        bar_bg = "#F3F6FA" if is_light else "#23252A"
        bar_bd = "#D8DEE4" if is_light else "#343841"
        btn_bg = "#FFFFFF" if is_light else "#2E3138"
        btn_bd = "#CFD7DF" if is_light else "#434854"
        btn_hover_bg = "#EEF4FC" if is_light else "#383D47"
        btn_hover_bd = "#0969DA" if is_light else "#5B9DF9"
        btn_press_bg = "#DCEBFA" if is_light else "#264F78"
        btn_fg = "#1F2328" if is_light else "#E6EAF0"
        dis_bg = "#F6F8FA" if is_light else "#26282E"
        dis_bd = "#E4E8EC" if is_light else "#33363F"
        dis_fg = "#9AA4AE" if is_light else "#636B78"
        chk_hover = "#E8EEF5" if is_light else "#343842"

        self.batch_bar.setStyleSheet(
            f"""
            QFrame#BatchBar {{
                background-color: {bar_bg};
                border: 1px solid {bar_bd};
                border-radius: 6px;
            }}
            """
        )

        self.btn_chk_all.setStyleSheet(
            f"""
            QPushButton {{
                background-color: transparent;
                color: {btn_fg};
                border: 1px solid transparent;
                border-radius: 5px;
                padding: 2px 6px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {chk_hover};
                border-color: {btn_bd};
            }}
            QPushButton:pressed {{
                background-color: {btn_press_bg};
            }}
            """
        )

        action_qss = f"""
            QPushButton {{
                background-color: {btn_bg};
                color: {btn_fg};
                border: 1px solid {btn_bd};
                border-radius: 6px;
                padding: 2px 7px;
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: {btn_hover_bg};
                border-color: {btn_hover_bd};
            }}
            QPushButton:pressed {{
                background-color: {btn_press_bg};
                border-color: {btn_hover_bd};
            }}
            QPushButton:disabled {{
                background-color: {dis_bg};
                color: {dis_fg};
                border-color: {dis_bd};
            }}
        """
        for btn in (self.btn_batch_fetch, self.btn_batch_pull, self.btn_batch_push):
            btn.setStyleSheet(action_qss)
        self._update_checked_pill_style()

    def _update_checked_pill_style(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        cnt = len(self._checked_paths)
        if cnt > 0:
            bg = "#DDF4FF" if is_light else "#183B5E"
            fg = "#0969DA" if is_light else "#6CB6FF"
            bd = "#80CCFF" if is_light else "#2F6CA3"
        else:
            bg = "#EAEFF4" if is_light else "#2C2F36"
            fg = "#57606A" if is_light else "#9DA5B4"
            bd = "#D0D7DE" if is_light else "#3D424D"
        self.lbl_checked.setStyleSheet(
            f"""
            QLabel {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {bd};
                border-radius: 10px;
                padding: 1px 8px;
                font-size: 11px;
                font-weight: bold;
            }}
            """
        )

    def _update_batch_bar_state(self) -> None:
        cnt = len(self._checked_paths)
        total = len(self._repo_items)
        self.lbl_checked.setText(f"已选 {cnt}")
        self._update_checked_pill_style()
        self.btn_chk_all.setText("清空" if (cnt == total and total > 0) else "全选")
        has_sel = cnt > 0
        self.btn_batch_fetch.setEnabled(has_sel)
        self.btn_batch_pull.setEnabled(has_sel)
        self.btn_batch_push.setEnabled(has_sel)

    def get_checked_repo_paths(self) -> List[str]:
        return [
            p for p in self._all_repo_paths
            if os.path.normpath(p).lower() in self._checked_paths
        ]

    def _emit_batch_action(self, action: str) -> None:
        paths = self.get_checked_repo_paths()
        if paths:
            self.batch_action_requested.emit(action, paths)

    def _on_repo_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        p = item.data(0, ROLE_REPO_PATH)
        if p and p.lower() != self._active_repo.lower():
            self._active_repo = p
            for k, it in self._repo_items.items():
                it.setData(0, ROLE_IS_ACTIVE, k == p.lower())
            self.repo_tree.viewport().update()
            self.repo_selected.emit(p)

    def _on_scan_clicked(self) -> None:
        if self._active_repo:
            self.scan_related_requested.emit(self._active_repo)

    def _on_remove_clicked(self) -> None:
        cur = self.repo_tree.currentItem()
        path = cur.data(0, ROLE_REPO_PATH) if cur else self._active_repo
        if path:
            self.remove_repo_requested.emit(path)

    def _child_repos_of(self, parent_path: str) -> List[str]:
        prefix = os.path.normpath(parent_path).lower().rstrip("\\/") + "\\"
        return [
            p for p in self._all_repo_paths
            if os.path.normpath(p).lower().startswith(prefix)
        ]

    def _on_repo_context_menu(self, pos) -> None:
        item = self.repo_tree.itemAt(pos)
        if not item:
            return
        path = item.data(0, ROLE_REPO_PATH)
        children = self._child_repos_of(path)

        menu = QMenu(self)
        act_open = menu.addAction("在资源管理器中打开")
        act_term = menu.addAction("在此处打开 PowerShell 终端")
        act_scan = menu.addAction("扫描内部嵌套子仓库")

        act_expand_all = act_collapse_all = None
        if item.childCount() > 0:
            menu.addSeparator()
            act_expand_all = menu.addAction("展开旗下全部子仓库")
            act_collapse_all = menu.addAction("折叠收起旗下子仓库")

        menu.addSeparator()
        rm_label = (
            f"从列表中移除（含旗下 {len(children)} 个子仓库）..."
            if children
            else "从列表中移除（不删本地文件）..."
        )
        act_rm = menu.addAction(rm_label)

        chosen = menu.exec(self.repo_tree.viewport().mapToGlobal(pos))
        if not chosen:
            return
        if chosen == act_open:
            self.open_explorer_requested.emit(path)
        elif chosen == act_term:
            self.open_terminal_requested.emit(path)
        elif chosen == act_scan:
            self.scan_related_requested.emit(path)
        elif chosen == act_expand_all:
            self._set_subtree_expanded(item, True)
        elif chosen == act_collapse_all:
            self._set_subtree_expanded(item, False)
        elif chosen == act_rm:
            self.remove_repo_requested.emit(path)

    def _set_subtree_expanded(self, item: QTreeWidgetItem, expanded: bool) -> None:
        item.setExpanded(expanded)
        for i in range(item.childCount()):
            self._set_subtree_expanded(item.child(i), expanded)

    # ------------------------------------------------------------------
    # 当前仓库导航树
    # ------------------------------------------------------------------

    def _init_nav_skeleton(self) -> None:
        self.nav_tree.clear()

        self.item_workspace = QTreeWidgetItem(self.nav_tree, ["工作区更改"])
        self.item_workspace.setData(0, Qt.UserRole, ("view", "workspace", ""))
        self.item_workspace.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "view", "icon_key": "workspace", "title": "工作区更改", "badge_text": "干净", "badge_kind": "clean"},
        )

        self.item_history = QTreeWidgetItem(self.nav_tree, ["提交历史 / 分支拓扑"])
        self.item_history.setData(0, Qt.UserRole, ("view", "history", ""))
        self.item_history.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "view", "icon_key": "history", "title": "提交历史 / 分支拓扑"},
        )

        self.root_local_branches = QTreeWidgetItem(self.nav_tree, ["本地分支"])
        self.root_local_branches.setData(0, Qt.UserRole, ("group", "local_branches", ""))
        self.root_local_branches.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "group", "icon_key": "branch", "title": "本地分支", "count": 0, "sep_top": True},
        )
        self.root_local_branches.setExpanded(True)

        self.root_remote_branches = QTreeWidgetItem(self.nav_tree, ["远端分支"])
        self.root_remote_branches.setData(0, Qt.UserRole, ("group", "remote_branches", ""))
        self.root_remote_branches.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "group", "icon_key": "remote", "title": "远端分支", "count": 0, "sep_top": True},
        )
        self.root_remote_branches.setExpanded(False)

        self.root_stashes = QTreeWidgetItem(self.nav_tree, ["贮藏 Stash"])
        self.root_stashes.setData(0, Qt.UserRole, ("group", "stashes", ""))
        self.root_stashes.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "group", "icon_key": "stash", "title": "贮藏 Stash", "count": 0, "sep_top": True},
        )
        self.root_stashes.setExpanded(True)

        self.nav_tree.setCurrentItem(self.item_workspace)

    def select_nav_mode(self, mode: str) -> None:
        self.nav_tree.blockSignals(True)
        if mode == "workspace":
            self.nav_tree.setCurrentItem(self.item_workspace)
        elif mode == "history":
            self.nav_tree.setCurrentItem(self.item_history)
        self.nav_tree.blockSignals(False)

    def apply_theme(self) -> None:
        self.repo_tree.apply_theme()
        self._apply_batch_bar_theme()
        self.nav_tree.apply_theme()

    def update_workspace_count(self, staged_count: int, unstaged_count: int) -> None:
        total = staged_count + unstaged_count
        if total > 0:
            self.item_workspace.setText(0, f"工作区更改 ({total})")
            self.item_workspace.setData(
                0,
                ROLE_NAV_INFO,
                {
                    "kind": "view",
                    "icon_key": "workspace",
                    "title": "工作区更改",
                    "badge_text": str(total),
                    "badge_kind": "dirty",
                },
            )
        else:
            self.item_workspace.setText(0, "工作区更改 (干净)")
            self.item_workspace.setData(
                0,
                ROLE_NAV_INFO,
                {
                    "kind": "view",
                    "icon_key": "workspace",
                    "title": "工作区更改",
                    "badge_text": "干净",
                    "badge_kind": "clean",
                },
            )
        self.nav_tree.viewport().update()

    def update_branches_and_stashes(
        self,
        local_branches: List[BranchInfo],
        remote_branches: List[BranchInfo],
        stashes: List[StashEntry],
    ) -> None:
        # 1. 本地分支
        self.root_local_branches.takeChildren()
        self.root_local_branches.setText(0, f"本地分支 ({len(local_branches)})")
        self.root_local_branches.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "group", "icon_key": "branch", "title": "本地分支", "count": len(local_branches), "sep_top": True},
        )
        for b in local_branches:
            child = QTreeWidgetItem(self.root_local_branches, [b.name])
            child.setData(0, Qt.UserRole, ("local_branch", b.name, b.is_current))
            child.setData(
                0,
                ROLE_NAV_INFO,
                {
                    "kind": "local_branch",
                    "title": b.name,
                    "is_current": b.is_current,
                    "ahead": b.ahead,
                    "behind": b.behind,
                },
            )
            child.setToolTip(0, f"{b.name} [{b.short_oid}] {b.subject}\n双击切换到该分支")

        # 2. 远端分支（按 remote 分组）
        self.root_remote_branches.takeChildren()
        self.root_remote_branches.setText(0, f"远端分支 ({len(remote_branches)})")
        self.root_remote_branches.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "group", "icon_key": "remote", "title": "远端分支", "count": len(remote_branches), "sep_top": True},
        )
        remote_groups: Dict[str, QTreeWidgetItem] = {}
        remote_counts: Dict[str, int] = {}
        for rb in remote_branches:
            if "/" in rb.name:
                rem_name, sub_name = rb.name.split("/", 1)
            else:
                rem_name, sub_name = "origin", rb.name
            grp = remote_groups.get(rem_name)
            if grp is None:
                grp = QTreeWidgetItem(self.root_remote_branches, [rem_name])
                grp.setData(0, Qt.UserRole, ("group", "remote_host", rem_name))
                remote_groups[rem_name] = grp
                remote_counts[rem_name] = 0
            remote_counts[rem_name] += 1
            child = QTreeWidgetItem(grp, [sub_name])
            child.setData(0, Qt.UserRole, ("remote_branch", rb.name, False))
            child.setData(
                0,
                ROLE_NAV_INFO,
                {"kind": "remote_branch", "title": sub_name},
            )
            child.setToolTip(0, f"{rb.name} [{rb.short_oid}] {rb.subject}\n双击检出为本地跟踪分支")

        for rem_name, grp in remote_groups.items():
            grp.setData(
                0,
                ROLE_NAV_INFO,
                {"kind": "remote_host", "title": rem_name, "count": remote_counts.get(rem_name, 0)},
            )

        # 3. Stash 列表（带上月-日 时间戳）
        self.root_stashes.takeChildren()
        self.root_stashes.setText(0, f"贮藏 Stash ({len(stashes)})")
        self.root_stashes.setData(
            0,
            ROLE_NAV_INFO,
            {"kind": "group", "icon_key": "stash", "title": "贮藏 Stash", "count": len(stashes), "sep_top": True},
        )
        for st in stashes:
            short_date = st.date_str[5:16] if len(st.date_str) >= 16 else st.date_str
            title = f"{st.ref}  {st.message}" if st.message else st.ref
            child = QTreeWidgetItem(self.root_stashes, [title])
            child.setData(0, Qt.UserRole, ("stash", st.ref, st))
            child.setData(
                0,
                ROLE_NAV_INFO,
                {"kind": "stash", "title": title, "date_str": short_date},
            )
            child.setToolTip(
                0,
                f"{st.ref} ({st.date_str})\n分支: {st.branch}\n备注: {st.message}\n\n单击查看包含的文件列表与更改内容",
            )

        # 若当前有搜索关键词，重新应用过滤
        if self.nav_filter_edit.text().strip():
            self._on_nav_filter_changed(self.nav_filter_edit.text())

    def _on_nav_filter_changed(self, text: str) -> None:
        kw = text.strip().lower()

        def _filter_group(parent_item: QTreeWidgetItem, auto_expand: bool) -> int:
            visible_cnt = 0
            for i in range(parent_item.childCount()):
                ch = parent_item.child(i)
                if ch.childCount() > 0:
                    sub_cnt = _filter_group(ch, auto_expand)
                    ch.setHidden(bool(kw) and sub_cnt == 0)
                    if kw and sub_cnt > 0 and auto_expand:
                        ch.setExpanded(True)
                    visible_cnt += sub_cnt
                else:
                    matched = (not kw) or (kw in (ch.text(0) or "").lower())
                    ch.setHidden(not matched)
                    if matched:
                        visible_cnt += 1
            if kw and visible_cnt > 0 and auto_expand:
                parent_item.setExpanded(True)
            return visible_cnt

        _filter_group(self.root_local_branches, True)
        _filter_group(self.root_remote_branches, True)
        _filter_group(self.root_stashes, True)

    def _on_nav_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        meta = item.data(0, Qt.UserRole)
        if not meta:
            return
        kind = meta[0]
        if kind == "view":
            self.view_mode_requested.emit(meta[1], meta[2])
        elif kind in ("local_branch", "remote_branch"):
            self.view_mode_requested.emit("history", meta[1])
        elif kind == "stash":
            self.stash_preview_requested.emit(meta[2])

    def _on_nav_item_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        meta = item.data(0, Qt.UserRole)
        if not meta:
            return
        kind = meta[0]
        if kind == "local_branch":
            if not meta[2]:
                self.checkout_branch_requested.emit(meta[1], False)
        elif kind == "remote_branch":
            self.checkout_branch_requested.emit(meta[1], True)

    def _on_nav_context_menu(self, pos) -> None:
        item = self.nav_tree.itemAt(pos)
        if not item:
            return
        meta = item.data(0, Qt.UserRole)
        if not meta:
            return
        kind = meta[0]
        menu = QMenu(self)

        if kind == "local_branch":
            bname, is_cur = meta[1], meta[2]
            act_co = menu.addAction(f"切换到分支 '{bname}'")
            act_co.setEnabled(not is_cur)
            act_merge = menu.addAction(f"🔀 合并 '{bname}' 到当前分支...")
            act_merge.setEnabled(not is_cur)
            act_new = menu.addAction(f"基于 '{bname}' 新建分支...")
            menu.addSeparator()
            act_del = menu.addAction(f"删除分支 '{bname}'...")
            act_del.setEnabled(not is_cur)
            act_cleanup = menu.addAction("快捷批量清理不用分支...")
            chosen = menu.exec(self.nav_tree.viewport().mapToGlobal(pos))
            if chosen == act_co:
                self.checkout_branch_requested.emit(bname, False)
            elif chosen == act_merge:
                self.merge_branch_requested.emit(bname)
            elif chosen == act_new:
                self.create_branch_from_requested.emit(bname)
            elif chosen == act_del:
                self.delete_branch_requested.emit(bname)
            elif chosen == act_cleanup:
                self.cleanup_branches_requested.emit()

        elif kind == "group" and meta[1] == "local_branches":
            act_cleanup = menu.addAction("快捷批量清理本地不用分支（可选同步删远端）...")
            chosen = menu.exec(self.nav_tree.viewport().mapToGlobal(pos))
            if chosen == act_cleanup:
                self.cleanup_branches_requested.emit()

        elif kind == "group" and meta[1] == "remote_branches":
            act_mgr = menu.addAction("🌐 管理远端仓库 (添加/编辑/打开网页)...")
            act_fetch_all = menu.addAction("📡 获取全部远端 (Fetch --all --prune)")
            chosen = menu.exec(self.nav_tree.viewport().mapToGlobal(pos))
            if chosen == act_mgr:
                self.manage_remotes_requested.emit()
            elif chosen == act_fetch_all:
                self.fetch_remote_requested.emit("")

        elif kind == "group" and meta[1] == "remote_host":
            rname = meta[2]
            act_web = menu.addAction(f"🌐 在浏览器打开 '{rname}' 远端网页")
            act_fetch = menu.addAction(f"📡 获取 '{rname}' (Fetch --prune)")
            menu.addSeparator()
            act_mgr = menu.addAction("⚙️ 管理远端配置 (编辑 URL / 添加 / 删除)...")
            chosen = menu.exec(self.nav_tree.viewport().mapToGlobal(pos))
            if chosen == act_web:
                self.open_remote_web_requested.emit(rname)
            elif chosen == act_fetch:
                self.fetch_remote_requested.emit(rname)
            elif chosen == act_mgr:
                self.manage_remotes_requested.emit()

        elif kind == "remote_branch":
            rbname = meta[1]
            act_merge = menu.addAction(f"🔀 合并 '{rbname}' 到当前分支...")
            act_co = menu.addAction(f"检出 '{rbname}' 为本地跟踪分支")
            act_new = menu.addAction(f"基于 '{rbname}' 新建分支...")
            menu.addSeparator()
            act_del_rem = menu.addAction(f"🗑️ 删除远端分支 '{rbname}'...")
            chosen = menu.exec(self.nav_tree.viewport().mapToGlobal(pos))
            if chosen == act_merge:
                self.merge_branch_requested.emit(rbname)
            elif chosen == act_co:
                self.checkout_branch_requested.emit(rbname, True)
            elif chosen == act_new:
                self.create_branch_from_requested.emit(rbname)
            elif chosen == act_del_rem:
                self.delete_remote_branch_requested.emit(rbname)

        elif kind == "stash":
            ref = meta[1]
            st_entry = meta[2]
            act_view = menu.addAction(f"查看 {ref} 包含的文件与 Diff")
            menu.addSeparator()
            act_apply = menu.addAction(f"应用 {ref} (保留贮藏)")
            act_pop = menu.addAction(f"弹出 {ref} (应用并移除)")
            menu.addSeparator()
            act_drop = menu.addAction(f"删除 {ref}...")
            chosen = menu.exec(self.nav_tree.viewport().mapToGlobal(pos))
            if chosen == act_view:
                self.stash_preview_requested.emit(st_entry)
            elif chosen == act_apply:
                self.stash_action_requested.emit("apply", ref)
            elif chosen == act_pop:
                self.stash_action_requested.emit("pop", ref)
            elif chosen == act_drop:
                self.stash_action_requested.emit("drop", ref)
