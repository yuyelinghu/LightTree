"""快捷清理本地不用分支对话框（支持批量勾选、关键词筛选、全局与单行独立开关同步删除远端分支）."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Set

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ..icons import build_toolbar_icons
from ..models import BranchInfo
from ..theme import get_theme
from .confirm_dialog import ask_confirm, show_info

ROLE_ITEM_DATA = Qt.UserRole

_PROTECTED_EXACT = {"main", "master", "develop", "dev"}
_PROTECTED_PREFIXES = ("release/", "miniw/master", "miniw/release/")


@dataclass
class BranchDeleteTarget:
    """单条待删除分支决策."""
    branch_name: str
    remote_ref: str           # 若为空则无对应远端分支；否则如 'origin/xxx'
    delete_remote: bool       # 是否同步删除远端分支
    is_merged: bool = False
    is_protected: bool = False
    short_oid: str = ""
    subject: str = ""
    checked: bool = False


@dataclass
class BranchCleanupPlan:
    targets: List[BranchDeleteTarget]
    force_local: bool


def is_protected_branch_name(name: str) -> bool:
    low = name.strip().lower()
    if low in _PROTECTED_EXACT:
        return True
    return any(low.startswith(p) for p in _PROTECTED_PREFIXES)


def resolve_matching_remote_ref(branch: BranchInfo, remote_names: Set[str]) -> str:
    """为本地分支匹配对应的远端分支全名（如 origin/my-branch）."""
    if branch.upstream and branch.upstream in remote_names:
        return branch.upstream
    cand = f"origin/{branch.name}"
    if cand in remote_names:
        return cand
    # 兼容其他 remote 名（如 upstream/<branch>）
    suffix = f"/{branch.name}"
    for r in remote_names:
        if r.endswith(suffix):
            return r
    return ""


class _CleanupBranchDelegate(QStyledItemDelegate):
    """自绘双行分支清理条目：左侧勾选框 + 分层分支名 + 状态胶囊 + 右侧可点击「同步删远端」开关胶囊."""

    REMOTE_TOGGLE_W = 104

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(460, 54)

    @classmethod
    def remote_toggle_rect(cls, row_rect: QRect) -> QRectF:
        w = float(cls.REMOTE_TOGGLE_W)
        h = 22.0
        x = float(row_rect.right() - w - 12)
        y = float(row_rect.top() + 7)
        return QRectF(x, y, w, h)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        item: Optional[BranchDeleteTarget] = index.data(ROLE_ITEM_DATA)
        if item is None:
            return

        th = get_theme()
        is_light = th["name"] == "light"
        is_hover = bool(option.state & QStyle.State_MouseOver)
        rect: QRect = option.rect

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1. 行背景 + 选中指示条 + 底部分隔线
        if item.checked:
            bg = QColor("#FFF1F0" if is_light else "#2C1D20")
            bar_col = QColor("#CF222E" if is_light else "#F85149")
            painter.fillRect(rect, bg)
            painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), bar_col)
        elif is_hover:
            painter.fillRect(rect, QColor(th["repo_row_hover"]))
        else:
            painter.fillRect(rect, QColor(th["graph_row_bg"]))

        painter.setPen(QPen(QColor(th["repo_sep_child"]), 1.0))
        painter.drawLine(rect.left() + 8, rect.bottom(), rect.right() - 8, rect.bottom())

        top_cy = float(rect.top() + 18)
        bot_y = float(rect.top() + 31)
        left_x = float(rect.left() + 12)
        right_x = float(rect.right() - 12)

        # 2. 左侧勾选框
        cb_rect = QRectF(left_x, top_cy - 7.5, 15.0, 15.0)
        if item.checked:
            cb_fill = QColor("#CF222E" if is_light else "#D73A49")
            cb_bd = QColor("#A40E26" if is_light else "#F85149")
            painter.setPen(QPen(cb_bd, 1.2))
            painter.setBrush(QBrush(cb_fill))
            painter.drawRoundedRect(cb_rect, 3.5, 3.5)
            chk_pen = QPen(QColor("#FFFFFF"), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(chk_pen)
            path = QPainterPath(QPointF(cb_rect.left() + 3.4, cb_rect.top() + 7.6))
            path.lineTo(QPointF(cb_rect.left() + 6.4, cb_rect.top() + 10.8))
            path.lineTo(QPointF(cb_rect.left() + 11.6, cb_rect.top() + 4.4))
            painter.drawPath(path)
        else:
            cb_bd = QColor("#8C959F" if is_light else "#5A6475")
            cb_bg = QColor("#FFFFFF" if is_light else "#1A1B1F")
            painter.setPen(QPen(cb_bd, 1.2))
            painter.setBrush(QBrush(cb_bg))
            painter.drawRoundedRect(cb_rect, 3.5, 3.5)

        left_x += 23.0

        # 3. 右侧「同步删远端 / 仅删本地」独立开关胶囊（仅当存在远端对应分支时显示）
        pill_font = QFont("Microsoft YaHei UI", 8)
        pill_font.setBold(True)
        fm_pill = QFontMetrics(pill_font)

        if item.remote_ref:
            rrect = self.remote_toggle_rect(rect)
            if item.delete_remote:
                r_bg = "#FFEBE9" if is_light else "#461D22"
                r_bd = "#FF8182" if is_light else "#B83B44"
                r_fg = "#CF222E" if is_light else "#FF8B84"
                r_txt = "✓ 同步删远端"
            else:
                r_bg = "#EAEFF4" if is_light else "#262A32"
                r_bd = "#CFD7DF" if is_light else "#3E4452"
                r_fg = "#57606A" if is_light else "#9DA5B4"
                r_txt = "仅删本地"
            painter.setPen(QPen(QColor(r_bd), 1.0))
            painter.setBrush(QBrush(QColor(r_bg)))
            painter.drawRoundedRect(rrect, 5.0, 5.0)
            painter.setFont(pill_font)
            painter.setPen(QColor(r_fg))
            painter.drawText(rrect, Qt.AlignCenter, r_txt)
            right_x = rrect.left() - 8.0
        else:
            # 仅本地标签
            tag = "仅本地"
            tw = fm_pill.horizontalAdvance(tag) + 12.0
            trect = QRectF(right_x - tw, top_cy - 9.0, tw, 18.0)
            painter.setPen(QPen(QColor("#D0D7DE" if is_light else "#383E49"), 1.0))
            painter.setBrush(QBrush(QColor("#F0F3F6" if is_light else "#242830")))
            painter.drawRoundedRect(trect, 4.5, 4.5)
            painter.setFont(pill_font)
            painter.setPen(QColor("#6E7781" if is_light else "#7E8896"))
            painter.drawText(trect, Qt.AlignCenter, tag)
            right_x = trect.left() - 8.0

        # 4. 上行状态胶囊（从右往左紧挨开关摆放：保护分支 / 已合并）
        def _draw_right_pill(txt: str, fg_h: str, bg_h: str, bd_h: str) -> None:
            nonlocal right_x
            pw = fm_pill.horizontalAdvance(txt) + 11.0
            px = right_x - pw
            if px < left_x + 90:
                return
            prect = QRectF(px, top_cy - 9.0, pw, 18.0)
            painter.setPen(QPen(QColor(bd_h), 1.0))
            painter.setBrush(QBrush(QColor(bg_h)))
            painter.drawRoundedRect(prect, 4.5, 4.5)
            painter.setFont(pill_font)
            painter.setPen(QColor(fg_h))
            painter.drawText(prect, Qt.AlignCenter, txt)
            right_x = px - 6.0

        if item.is_protected:
            _draw_right_pill(
                "主干/发布",
                "#9A6700" if is_light else "#F2C777",
                "#FFF8C5" if is_light else "#3B2E16",
                "#E3B341" if is_light else "#7A5B22",
            )
        if item.is_merged:
            _draw_right_pill(
                "已合并",
                "#1A7F37" if is_light else "#56D364",
                "#DAFBE1" if is_light else "#163822",
                "#82E09B" if is_light else "#26643A",
            )

        # 5. 分支名（路径前缀弱化 + 末端分支名加亮）
        name_font = QFont("Microsoft YaHei UI", 9)
        name_font.setBold(True)
        fm_name = QFontMetrics(name_font)
        avail_w = max(30, int(right_x - left_x))
        elided_name = fm_name.elidedText(item.branch_name, Qt.ElideRight, avail_w)

        main_fg = QColor("#CF222E" if (item.checked and is_light) else ("#FF9B95" if item.checked else th["text_primary"]))
        pref_fg = QColor("#9A5B5F" if (item.checked and is_light) else ("#C47D7A" if item.checked else ("#6E7781" if is_light else "#848E9C")))

        painter.setFont(name_font)
        if "/" in elided_name:
            idx_s = elided_name.rfind("/")
            p_part = elided_name[: idx_s + 1]
            l_part = elided_name[idx_s + 1 :]
            pw = fm_name.horizontalAdvance(p_part)
            painter.setPen(pref_fg)
            painter.drawText(QRectF(left_x, top_cy - 9.0, float(pw + 2), 18.0), Qt.AlignVCenter | Qt.AlignLeft, p_part)
            painter.setPen(main_fg)
            painter.drawText(
                QRectF(left_x + pw, top_cy - 9.0, float(max(10, avail_w - pw)), 18.0),
                Qt.AlignVCenter | Qt.AlignLeft,
                l_part,
            )
        else:
            painter.setPen(main_fg)
            painter.drawText(QRectF(left_x, top_cy - 9.0, float(avail_w), 18.0), Qt.AlignVCenter | Qt.AlignLeft, elided_name)

        # 6. 下行：短哈希 + 远端路径提示 + 提交说明
        sub_font = QFont("Microsoft YaHei UI", 8)
        fm_sub = QFontMetrics(sub_font)
        sub_left = left_x
        sub_w = max(30, int(rect.right() - sub_left - 14))
        parts = []
        if item.short_oid:
            parts.append(item.short_oid[:8])
        if item.remote_ref:
            parts.append(f"远端: {item.remote_ref}")
        if item.subject:
            parts.append(item.subject)
        sub_txt = "  ·  ".join(parts) if parts else "(无提交说明)"
        elided_sub = fm_sub.elidedText(sub_txt, Qt.ElideRight, sub_w)
        painter.setFont(sub_font)
        painter.setPen(QColor(th["text_muted"]))
        painter.drawText(QRectF(sub_left, bot_y, float(sub_w), 18.0), Qt.AlignVCenter | Qt.AlignLeft, elided_sub)

        painter.restore()


class _CleanupBranchListWidget(QListWidget):
    """支持点击行切换勾选、点击右侧胶囊独立切换「同步删远端」的列表控件."""

    item_state_changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setItemDelegate(_CleanupBranchDelegate(self))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            it = self.itemAt(pos)
            if it is not None:
                data: Optional[BranchDeleteTarget] = it.data(ROLE_ITEM_DATA)
                if data is not None:
                    vrect = self.visualItemRect(it)
                    if data.remote_ref and _CleanupBranchDelegate.remote_toggle_rect(vrect).contains(QPointF(pos)):
                        data.delete_remote = not data.delete_remote
                        # 开启同步删远端时，顺手勾选该分支
                        if data.delete_remote and not data.checked:
                            data.checked = True
                    else:
                        data.checked = not data.checked
                    self.viewport().update()
                    self.item_state_changed.emit()
                    event.accept()
                    return
        super().mousePressEvent(event)


class BranchCleanupDialog(QDialog):
    """快捷批量清理本地不用分支（可按全局或单行选择是否同步删除对应远端分支）."""

    def __init__(
        self,
        current_branch: str,
        local_branches: List[BranchInfo],
        remote_branches: List[BranchInfo],
        merged_names: Optional[Set[str]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("快捷清理本地不用分支")
        self.setMinimumSize(780, 580)
        self.resize(900, 680)

        self._current_branch = current_branch
        self._scope_filter: str = "ALL"  # ALL | MERGED | HAS_REMOTE
        self.result_plan: Optional[BranchCleanupPlan] = None

        remote_set = {rb.name for rb in remote_branches}
        merged_set = merged_names or set()

        self._targets: List[BranchDeleteTarget] = []
        for b in local_branches:
            if b.is_current or b.name == current_branch:
                continue
            rem = resolve_matching_remote_ref(b, remote_set)
            self._targets.append(
                BranchDeleteTarget(
                    branch_name=b.name,
                    remote_ref=rem,
                    delete_remote=False,
                    is_merged=(b.name in merged_set),
                    is_protected=is_protected_branch_name(b.name),
                    short_oid=b.short_oid,
                    subject=b.subject,
                    checked=False,
                )
            )

        # 排序：非保护分支优先，已合并优先，按分支名字母序
        self._targets.sort(key=lambda t: (t.is_protected, not t.is_merged, t.branch_name.lower()))

        th = get_theme()
        is_light = th["name"] == "light"
        icons = build_toolbar_icons(th["name"])

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ================== 顶部标题信息条 ==================
        header_bar = QFrame(self)
        header_bar.setObjectName("CleanupHeaderBar")
        hdr_bg = "#F3F6FA" if is_light else "#23252A"
        hdr_bd = "#D8DEE4" if is_light else "#343841"
        header_bar.setStyleSheet(
            f"""
            QFrame#CleanupHeaderBar {{
                background-color: {hdr_bg};
                border-bottom: 1px solid {hdr_bd};
            }}
            QFrame#CleanupHeaderBar QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        hdr_row = QHBoxLayout(header_bar)
        hdr_row.setContentsMargins(20, 12, 20, 12)
        hdr_row.setSpacing(10)

        ic_lbl = QLabel(header_bar)
        ic_lbl.setFixedSize(22, 22)
        ic_lbl.setPixmap(icons["cleanup"].pixmap(20, 20))
        hdr_row.addWidget(ic_lbl)

        title_lbl = QLabel("快捷清理本地不用分支", header_bar)
        title_lbl.setStyleSheet(f"color: {th['text_strong']}; font-size: 13.5px; font-weight: 600;")
        hdr_row.addWidget(title_lbl)

        cur_pill = QLabel(f"当前分支(受保护): {current_branch}", header_bar)
        cp_fg = "#1A7F37" if is_light else "#56D364"
        cp_bg = "#DAFBE1" if is_light else "#163822"
        cp_bd = "#82E09B" if is_light else "#26643A"
        cur_pill.setStyleSheet(
            f"QLabel {{ background:{cp_bg}; color:{cp_fg}; border:1px solid {cp_bd}; "
            f"border-radius: 11px; padding: 2px 11px; font-size: 11.5px; font-weight: bold; }}"
        )
        hdr_row.addWidget(cur_pill)
        hdr_row.addStretch(1)

        self.lbl_total_pill = QLabel(f"共 {len(self._targets)} 个可清理分支", header_bar)
        cnt_fg = "#57606A" if is_light else "#9DA5B4"
        cnt_bg = "#EAEFF4" if is_light else "#2A2E36"
        cnt_bd = "#D0D7DE" if is_light else "#3B404C"
        self.lbl_total_pill.setStyleSheet(
            f"QLabel {{ background:{cnt_bg}; color:{cnt_fg}; border:1px solid {cnt_bd}; "
            f"border-radius: 10px; padding: 2px 10px; font-size: 11.5px; font-weight: bold; }}"
        )
        hdr_row.addWidget(self.lbl_total_pill)
        root.addWidget(header_bar)

        # ================== 中间内容区 ==================
        body = QWidget(self)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(20, 14, 20, 14)
        body_layout.setSpacing(10)

        # 搜索 + 筛选胶囊 + 批量勾选快捷按钮
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)

        self.search_edit = QLineEdit(body)
        self.search_edit.setFixedHeight(32)
        self.search_edit.setPlaceholderText("输入分支关键词筛选（例如 liya / bugfix / feature）...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._populate_list)
        ctrl_row.addWidget(self.search_edit, 1)

        self._scope_group = QButtonGroup(self)
        self._scope_group.setExclusive(True)
        for key, lbl_txt in [("ALL", "全部"), ("MERGED", "已合并"), ("HAS_REMOTE", "有远端")]:
            bp = QPushButton(lbl_txt, body)
            bp.setObjectName("FilterPill")
            bp.setCheckable(True)
            bp.setFixedHeight(30)
            bp.setCursor(Qt.PointingHandCursor)
            if key == "ALL":
                bp.setChecked(True)
            bp.clicked.connect(lambda _chk=False, k=key: self._set_scope(k))
            self._scope_group.addButton(bp)
            ctrl_row.addWidget(bp)

        btn_sel_vis = QPushButton("全选当前", body)
        btn_sel_vis.setFixedHeight(30)
        btn_sel_vis.setCursor(Qt.PointingHandCursor)
        btn_sel_vis.setToolTip("勾选当前筛选列表中的所有非主干分支")
        btn_sel_vis.clicked.connect(lambda: self._check_visible(True))
        ctrl_row.addWidget(btn_sel_vis)

        btn_clr_vis = QPushButton("取消全选", body)
        btn_clr_vis.setFixedHeight(30)
        btn_clr_vis.setCursor(Qt.PointingHandCursor)
        btn_clr_vis.clicked.connect(lambda: self._check_visible(False))
        ctrl_row.addWidget(btn_clr_vis)

        body_layout.addLayout(ctrl_row)

        # 列表
        self.branch_list = _CleanupBranchListWidget(body)
        self.branch_list.item_state_changed.connect(self._update_summary)
        list_bd = "#D8DEE4" if is_light else "#343841"
        self.branch_list.setStyleSheet(
            f"QListWidget {{ background-color: {th['graph_row_bg']}; border: 1px solid {list_bd}; "
            f"border-radius: 6px; outline: none; }}"
        )
        body_layout.addWidget(self.branch_list, 1)

        # 选项卡片
        opts_card = QFrame(body)
        opts_card.setObjectName("CleanupOptsCard")
        opts_card.setStyleSheet(
            f"""
            QFrame#CleanupOptsCard {{
                background-color: {hdr_bg};
                border: 1px solid {hdr_bd};
                border-radius: 6px;
            }}
            QFrame#CleanupOptsCard QCheckBox, QFrame#CleanupOptsCard QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        oc_lay = QHBoxLayout(opts_card)
        oc_lay.setContentsMargins(12, 10, 12, 10)
        oc_lay.setSpacing(20)

        self.chk_sync_remote = QCheckBox("同步删除对应的远端分支（也可在每行右侧单独开关）", opts_card)
        self.chk_sync_remote.setChecked(False)
        self.chk_sync_remote.toggled.connect(self._on_global_remote_toggled)
        oc_lay.addWidget(self.chk_sync_remote)

        self.chk_force_local = QCheckBox("强制删除未合并的本地分支 (-D)", opts_card)
        self.chk_force_local.setChecked(False)
        self.chk_force_local.setToolTip("未勾选时使用安全删除 (-d)，遇到含未合并提交的分支会被 Git 拦截保护")
        oc_lay.addWidget(self.chk_force_local)
        oc_lay.addStretch(1)
        body_layout.addWidget(opts_card)

        root.addWidget(body, 1)

        # ================== 底部全宽色带操作栏 ==================
        footer = QFrame(self)
        footer.setObjectName("CleanupFooter")
        footer.setStyleSheet(
            f"""
            QFrame#CleanupFooter {{
                background-color: {hdr_bg};
                border-top: 1px solid {hdr_bd};
            }}
            QFrame#CleanupFooter QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        f_row = QHBoxLayout(footer)
        f_row.setContentsMargins(20, 12, 20, 12)
        f_row.setSpacing(10)

        self.lbl_summary = QLabel("请勾选要删除的本地分支", footer)
        self.lbl_summary.setStyleSheet(f"color: {th['text_muted']}; font-size: 12.5px;")
        f_row.addWidget(self.lbl_summary, 1)

        btn_cancel = QPushButton("取消", footer)
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.setFixedHeight(32)
        btn_cancel.setMinimumWidth(82)
        btn_cancel.setAutoDefault(False)
        btn_cancel.clicked.connect(self.reject)
        f_row.addWidget(btn_cancel)

        self.btn_delete = QPushButton("删除选中的分支", footer)
        self.btn_delete.setCursor(Qt.PointingHandCursor)
        self.btn_delete.setFixedHeight(32)
        self.btn_delete.setMinimumWidth(148)
        self.btn_delete.setStyleSheet(
            "QPushButton { background-color: #C93737; border: 1px solid #E05252; color: #FFFFFF; "
            "font-size: 12.5px; font-weight: 600; border-radius: 6px; padding: 5px 16px; }"
            "QPushButton:hover { background-color: #DC4545; border-color: #FF6B6B; }"
            "QPushButton:pressed { background-color: #A82828; }"
            "QPushButton:disabled { background-color: #3A3D45; border-color: #4A4E58; color: #8A919E; }"
        )
        self.btn_delete.clicked.connect(self._on_confirm_delete)
        f_row.addWidget(self.btn_delete)

        root.addWidget(footer)

        self._populate_list()
        self._update_summary()
        self.search_edit.setFocus()

    def _set_scope(self, key: str) -> None:
        self._scope_filter = key
        self._populate_list()

    def _match_filter(self, t: BranchDeleteTarget, kw: str) -> bool:
        if self._scope_filter == "MERGED" and not t.is_merged:
            return False
        if self._scope_filter == "HAS_REMOTE" and not t.remote_ref:
            return False
        if kw and (kw not in t.branch_name.lower()) and (kw not in t.subject.lower()):
            return False
        return True

    def _populate_list(self, _text: str = "") -> None:
        kw = self.search_edit.text().strip().lower()
        self.branch_list.clear()
        matched = [t for t in self._targets if self._match_filter(t, kw)]
        for t in matched:
            it = QListWidgetItem(t.branch_name)
            it.setData(ROLE_ITEM_DATA, t)
            rem_tip = f"\n对应远端: {t.remote_ref}（点击右侧胶囊可单独开关同步删远端）" if t.remote_ref else "\n仅本地分支（无对应远端）"
            it.setToolTip(f"{t.branch_name} [{t.short_oid}]\n{t.subject}{rem_tip}")
            self.branch_list.addItem(it)
        self.lbl_total_pill.setText(f"显示 {len(matched)} / {len(self._targets)} 个分支")

    def _check_visible(self, checked: bool) -> None:
        sync_rem = self.chk_sync_remote.isChecked()
        for i in range(self.branch_list.count()):
            it = self.branch_list.item(i)
            t: Optional[BranchDeleteTarget] = it.data(ROLE_ITEM_DATA)
            if t is None:
                continue
            # 「全选当前」默认跳过主干/发布保护分支，防止误删公共分支
            if checked and t.is_protected:
                continue
            t.checked = checked
            if checked and t.remote_ref and sync_rem:
                t.delete_remote = True
            elif not checked:
                t.delete_remote = False
        self.branch_list.viewport().update()
        self._update_summary()

    def _on_global_remote_toggled(self, enabled: bool) -> None:
        for t in self._targets:
            if t.remote_ref:
                # 仅对已勾选（或全部有远端分支）同步默认开关
                t.delete_remote = enabled
        self.branch_list.viewport().update()
        self._update_summary()

    def _update_summary(self) -> None:
        sel = [t for t in self._targets if t.checked]
        rem_cnt = sum(1 for t in sel if t.remote_ref and t.delete_remote)
        th = get_theme()
        is_light = th["name"] == "light"
        if not sel:
            self.lbl_summary.setText("请点击分支行勾选要删除的本地分支（有远端时可点击行右侧胶囊单独开关）")
            self.lbl_summary.setStyleSheet(f"color: {th['text_muted']}; font-size: 12px;")
            self.btn_delete.setText("删除选中的分支")
            self.btn_delete.setEnabled(False)
        else:
            red = "#CF222E" if is_light else "#FF7B72"
            extra = f"  ，其中 <b style='color:{red};'>{rem_cnt}</b> 个将同步删除远端分支" if rem_cnt else "  （仅删本地，不动远端）"
            self.lbl_summary.setText(f"已选 <b>{len(sel)}</b> 个本地分支{extra}")
            self.lbl_summary.setStyleSheet(f"color: {th['text_primary']}; font-size: 12.5px;")
            self.btn_delete.setText(f"删除选中分支 ({len(sel)})")
            self.btn_delete.setEnabled(True)

    def _on_confirm_delete(self) -> None:
        sel = [t for t in self._targets if t.checked]
        if not sel:
            show_info(self, "未选择分支", "请先勾选要删除的分支", kind="info")
            return

        rem_list = [t for t in sel if t.remote_ref and t.delete_remote]
        detail_lines = []
        for t in sel[:16]:
            if t.remote_ref and t.delete_remote:
                detail_lines.append(f"• {t.branch_name}  (+ 同步删远端 {t.remote_ref})")
            else:
                detail_lines.append(f"• {t.branch_name}")
        if len(sel) > 16:
            detail_lines.append(f"... 等共 {len(sel)} 个分支")

        force_txt = "将使用强制删除 (-D)" if self.chk_force_local.isChecked() else "使用安全删除 (-d，未合并分支将被跳过并提示)"
        rem_txt = f"同时会从远端服务器永久删除 {len(rem_list)} 个对应分支！" if rem_list else "不会影响远端服务器上的分支。"
        if not ask_confirm(
            self,
            "确认清理分支",
            f"确定要删除选中的 {len(sel)} 个本地分支吗？",
            body=f"{force_txt}。{rem_txt}",
            detail_text="\n".join(detail_lines),
            kind="danger",
            confirm_text="确认删除",
            danger=True,
        ):
            return

        self.result_plan = BranchCleanupPlan(
            targets=sel,
            force_local=self.chk_force_local.isChecked(),
        )
        self.accept()
