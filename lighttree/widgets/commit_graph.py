"""基于 QAbstractTableModel + QStyledItemDelegate 的虚拟化分支拓扑图表格."""

from typing import List, Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QWidget,
)

from ..models import CommitNode
from ..theme import get_theme


class CommitTableModel(QAbstractTableModel):
    HEADERS = ["分支拓扑 / 提交说明", "作者", "提交时间", "哈希"]

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._commits: List[CommitNode] = []

    def set_commits(self, commits: List[CommitNode]) -> None:
        self.beginResetModel()
        self._commits = commits
        self.endResetModel()

    def get_commit(self, row: int) -> Optional[CommitNode]:
        if 0 <= row < len(self._commits):
            return self._commits[row]
        return None

    def find_row_by_ref_or_oid(self, target: str) -> int:
        if not target:
            return -1
        for idx, c in enumerate(self._commits):
            if c.oid.startswith(target) or c.short_oid == target:
                return idx
            for r in c.refs:
                if r.name == target:
                    return idx
        return -1

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._commits)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        c = self._commits[index.row()]
        col = index.column()

        if role == Qt.DisplayRole:
            if col == 0:
                return c.subject
            elif col == 1:
                return c.author_name
            elif col == 2:
                return c.date_str
            elif col == 3:
                return c.short_oid
        elif role == Qt.UserRole:
            return c
        elif role == Qt.ToolTipRole:
            refs_txt = ", ".join(r.name for r in c.refs)
            prefix = f"[{refs_txt}]\n" if refs_txt else ""
            return f"{prefix}{c.oid}\n作者: {c.author_name} <{c.author_email}>\n时间: {c.date_str}\n\n{c.subject}"
        return None


class CommitGraphDelegate(QStyledItemDelegate):
    """在第一列自绘平滑抗锯齿分支拓扑线、节点圆环、分支/Tag 胶囊标签与提交标题."""

    LANE_WIDTH = 14
    LEFT_PAD = 10
    NODE_RADIUS = 4.2

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._font_cache_key: str = ""
        self._tag_font: Optional[QFont] = None
        self._fm_tag: Optional[QFontMetrics] = None
        self._subj_font: Optional[QFont] = None
        self._fm_subj: Optional[QFontMetrics] = None
        self._subj_bold_font: Optional[QFont] = None
        self._fm_subj_bold: Optional[QFontMetrics] = None

    def _ensure_fonts(self, base_font: QFont) -> None:
        key = base_font.key()
        if key == self._font_cache_key and self._fm_tag is not None:
            return
        self._font_cache_key = key

        tf = QFont(base_font)
        tf.setPointSizeF(max(base_font.pointSizeF() - 1.0, 8.5))
        tf.setBold(True)
        self._tag_font = tf
        self._fm_tag = QFontMetrics(tf)

        sf = QFont(base_font)
        sf.setBold(False)
        self._subj_font = sf
        self._fm_subj = QFontMetrics(sf)

        sfb = QFont(base_font)
        sfb.setBold(True)
        self._subj_bold_font = sfb
        self._fm_subj_bold = QFontMetrics(sfb)

    def _lane_color(self, idx: int) -> QColor:
        colors = get_theme()["graph_lane_colors"]
        return QColor(colors[idx % len(colors)])

    def _lane_x(self, base_x: int, lane: int) -> float:
        return float(base_x + self.LEFT_PAD + lane * self.LANE_WIDTH)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        if index.column() != 0:
            super().paint(painter, option, index)
            return

        commit: Optional[CommitNode] = index.data(Qt.UserRole)
        if commit is None:
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        rect: QRect = option.rect
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hover = bool(option.state & QStyle.State_MouseOver)

        # 1. 绘制行背景
        th = get_theme()
        if is_selected:
            painter.fillRect(rect, QColor(th["graph_row_sel"]))
        elif is_hover:
            painter.fillRect(rect, QColor(th["graph_row_hover"]))
        elif index.row() % 2 == 1:
            painter.fillRect(rect, QColor(th["graph_row_alt"]))
        else:
            painter.fillRect(rect, QColor(th["graph_row_bg"]))

        top_y = float(rect.top())
        bot_y = float(rect.bottom() + 1)
        mid_y = float(rect.top()) + rect.height() * 0.5
        bx = rect.left()

        # 2. 绘制上半段直通线（当非首行，或存在从上方延续下来的泳道时）
        # 对 passing_lanes 画从 top_y 到 mid_y 的直线；若当前节点并非新分支起点（上方已有线连入），
        # 上一行的 edges_to_next 已经连到了 (my_lane, top_y)，所以这里也要把 my_lane 的 top_y -> mid_y 补齐（除非它是图形第一行或无入边）
        # 判断当前节点是否有来自上一行的入边：检查上一行的 edges_to_next 中是否存在 to_lane == commit.lane
        has_incoming = False
        if index.row() > 0:
            prev_commit: Optional[CommitNode] = index.sibling(index.row() - 1, 0).data(Qt.UserRole)
            if prev_commit:
                for _f, to_ln, in_col in prev_commit.edges_to_next:
                    if to_ln == commit.lane:
                        has_incoming = True
                        x_cur = self._lane_x(bx, commit.lane)
                        pen = QPen(self._lane_color(in_col), 1.8)
                        painter.setPen(pen)
                        painter.drawLine(QPointF(x_cur, top_y), QPointF(x_cur, mid_y))

        for pl_lane, pl_col in commit.passing_lanes:
            px = self._lane_x(bx, pl_lane)
            pen = QPen(self._lane_color(pl_col), 1.8)
            painter.setPen(pen)
            painter.drawLine(QPointF(px, top_y), QPointF(px, mid_y))

        # 3. 绘制下半段连向下一行的边（直线或平滑三次贝塞尔曲线）
        for from_ln, to_ln, col_idx in commit.edges_to_next:
            x1 = self._lane_x(bx, from_ln)
            x2 = self._lane_x(bx, to_ln)
            pen = QPen(self._lane_color(col_idx), 1.8)
            painter.setPen(pen)
            if from_ln == to_ln:
                painter.drawLine(QPointF(x1, mid_y), QPointF(x2, bot_y))
            else:
                path = QPainterPath(QPointF(x1, mid_y))
                ctrl_y = (mid_y + bot_y) * 0.55
                path.cubicTo(QPointF(x1, ctrl_y), QPointF(x2, ctrl_y), QPointF(x2, bot_y))
                painter.drawPath(path)

        # 4. 绘制当前提交圆点（Merge 提交绘制空心双环，HEAD 绘制高亮外圈）
        nx = self._lane_x(bx, commit.lane)
        node_color = self._lane_color(commit.color_idx)
        is_merge = len(commit.parents) > 1
        is_head = any(r.kind in ("head_branch", "head") for r in commit.refs)

        if is_head:
            painter.setPen(QPen(QColor(th["graph_head_ring"]), 1.6))
            painter.setBrush(QBrush(node_color))
            painter.drawEllipse(QPointF(nx, mid_y), self.NODE_RADIUS + 1.3, self.NODE_RADIUS + 1.3)
        elif is_merge:
            painter.setPen(QPen(node_color, 2.0))
            painter.setBrush(QBrush(QColor(th["graph_node_bg"])))
            painter.drawEllipse(QPointF(nx, mid_y), self.NODE_RADIUS + 0.6, self.NODE_RADIUS + 0.6)
        else:
            painter.setPen(QPen(QColor(th["graph_node_bg"]), 1.0))
            painter.setBrush(QBrush(node_color))
            painter.drawEllipse(QPointF(nx, mid_y), self.NODE_RADIUS, self.NODE_RADIUS)

        # 5. 计算文字与引用标签起始横坐标（动态预留足够泳道宽度，避免与线条重叠）
        lanes_span = min(max(commit.max_lanes, 2), 14)
        cur_x = float(bx + self.LEFT_PAD + lanes_span * self.LANE_WIDTH + 6)

        # 6. 绘制分支 / 远端 / Tag 胶囊标签
        self._ensure_fonts(option.font)
        painter.setFont(self._tag_font)
        fm_tag = self._fm_tag

        pill_styles = th["ref_pills"]

        for ref in commit.refs[:5]:
            fg_hex, bg_hex, bd_hex, pfx = pill_styles.get(
                ref.kind, ("#DCDCDC", "#333337", "#555555", "")
            )
            label_txt = pfx + ref.name
            tw = fm_tag.horizontalAdvance(label_txt)
            pill_w = tw + 12.0
            pill_h = min(float(rect.height() - 6), 18.0)
            pill_y = mid_y - pill_h * 0.5

            if cur_x + pill_w > rect.right() - 40:
                break

            pill_rect = QRectF(cur_x, pill_y, pill_w, pill_h)
            painter.setPen(QPen(QColor(bd_hex), 1.0))
            painter.setBrush(QBrush(QColor(bg_hex)))
            painter.drawRoundedRect(pill_rect, 3.5, 3.5)

            painter.setPen(QColor(fg_hex))
            painter.drawText(pill_rect, Qt.AlignCenter, label_txt)
            cur_x += pill_w + 5.0

        # 7. 绘制提交标题（Subject）
        subj_font = self._subj_bold_font if is_head else self._subj_font
        fm_subj = self._fm_subj_bold if is_head else self._fm_subj
        painter.setFont(subj_font)

        avail_w = int(rect.right() - cur_x - 8)
        if avail_w > 10:
            painter.setPen(QColor(th["graph_text_sel"] if is_selected else th["graph_text"]))
            elided = fm_subj.elidedText(commit.subject, Qt.ElideRight, avail_w)
            text_rect = QRectF(cur_x, float(rect.top()), float(avail_w), float(rect.height()))
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, elided)

        painter.restore()


class CommitGraphView(QTableView):
    """封装好列宽策略与平滑单行选中的分支拓扑表格视图."""

    commit_selected = Signal(object)  # CommitNode

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.model_obj = CommitTableModel(self)
        self.setModel(self.model_obj)
        self.setItemDelegateForColumn(0, CommitGraphDelegate(self))

        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(26)
        self.setMouseTracking(True)

        hdr = self.horizontalHeader()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.Fixed)
        self.setColumnWidth(1, 130)
        self.setColumnWidth(2, 132)
        self.setColumnWidth(3, 86)

        self.selectionModel().currentRowChanged.connect(self._on_row_changed)

    def set_commits(self, commits: List[CommitNode], select_first: bool = True) -> None:
        prev_oid = ""
        cur_idx = self.currentIndex()
        if cur_idx.isValid():
            old_c = self.model_obj.get_commit(cur_idx.row())
            if old_c:
                prev_oid = old_c.oid

        self.model_obj.set_commits(commits)
        if not commits:
            return

        target_row = 0
        if prev_oid:
            found = self.model_obj.find_row_by_ref_or_oid(prev_oid)
            if found >= 0:
                target_row = found
        if select_first or prev_oid:
            self.selectRow(target_row)

    def jump_to_ref(self, ref_or_oid: str) -> bool:
        row = self.model_obj.find_row_by_ref_or_oid(ref_or_oid)
        if row >= 0:
            self.selectRow(row)
            self.scrollTo(self.model_obj.index(row, 0), QAbstractItemView.PositionAtCenter)
            return True
        return False

    def _on_row_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if current.isValid():
            c = self.model_obj.get_commit(current.row())
            if c:
                self.commit_selected.emit(c)
