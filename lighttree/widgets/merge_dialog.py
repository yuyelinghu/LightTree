"""分支合并（Merge）选择与参数配置对话框.

支持按仓库记忆近期 Merge 分支记录：
- 打开弹窗时，上次合并过的分支自动置顶并默认高亮选中，无需重复搜索，直接点击「开始合并」或回车即可；
- 顶部提供「最近合并」快捷胶囊条，一键切换常用上游分支；
- 采用宽敞双行自绘分支卡片列表（上行：来源胶囊 + 分层分支名 + 短哈希；下行：最新提交说明），彻底消除横向溢出与拥挤感。
"""

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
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
from .confirm_dialog import show_info

ROLE_BRANCH_OBJ = Qt.UserRole
ROLE_RECENT_RANK = Qt.UserRole + 1


@dataclass
class MergeOptions:
    target_ref: str
    is_remote: bool
    fetch_remote_first: bool
    no_ff: bool
    no_commit: bool
    custom_message: str


class _MergeBranchDelegate(QStyledItemDelegate):
    """自绘双行合并目标分支卡片：上行（胶囊标签 + 分层分支名 + 右侧短哈希），下行（提交说明）."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(420, 52)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        b: Optional[BranchInfo] = index.data(ROLE_BRANCH_OBJ)
        rank = index.data(ROLE_RECENT_RANK)
        if b is None:
            return

        th = get_theme()
        is_light = th["name"] == "light"
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hover = bool(option.state & QStyle.State_MouseOver)

        rect: QRect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1. 行背景 + 底部分隔细线 + 选中左指示条
        if is_selected:
            painter.fillRect(rect, QColor(th["repo_row_active"]))
            painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), QColor(th["repo_active_bar"]))
        elif is_hover:
            painter.fillRect(rect, QColor(th["repo_row_hover"]))
        elif rank == 0:
            painter.fillRect(rect, QColor("#FFFBEB" if is_light else "#262319"))
        else:
            painter.fillRect(rect, QColor(th["graph_row_bg"]))

        painter.setPen(QPen(QColor(th["repo_sep_child"]), 1.0))
        painter.drawLine(rect.left() + 8, rect.bottom(), rect.right() - 8, rect.bottom())

        top_cy = float(rect.top() + 17)
        bot_y = float(rect.top() + 29)
        left_x = float(rect.left() + 12)
        right_x = float(rect.right() - 12)

        badge_font = QFont("Microsoft YaHei UI", 8)
        badge_font.setBold(True)
        fm_badge = QFontMetrics(badge_font)

        def _draw_pill(x: float, cy: float, txt: str, fg_h: str, bg_h: str, bd_h: str) -> float:
            tw = fm_badge.horizontalAdvance(txt)
            pw = tw + 12.0
            ph = 18.0
            prect = QRectF(x, cy - ph * 0.5, pw, ph)
            painter.setPen(QPen(QColor(bd_h), 1.0))
            painter.setBrush(QBrush(QColor(bg_h)))
            painter.drawRoundedRect(prect, 4.5, 4.5)
            painter.setFont(badge_font)
            painter.setPen(QColor(fg_h))
            painter.drawText(prect, Qt.AlignCenter, txt)
            return x + pw + 6.0

        # 2. 上行左侧标签：上次合并 / 近期 + 本地/远端
        if rank == 0:
            left_x = _draw_pill(
                left_x,
                top_cy,
                "上次合并",
                "#9A6700" if is_light else "#F2C777",
                "#FFF8C5" if is_light else "#3B2E16",
                "#E3B341" if is_light else "#7A5B22",
            )
        elif rank is not None:
            left_x = _draw_pill(
                left_x,
                top_cy,
                "近期",
                "#9A6700" if is_light else "#E0B66A",
                "#FFF8C5" if is_light else "#332917",
                "#E3B341" if is_light else "#5F4A21",
            )

        if b.is_remote:
            left_x = _draw_pill(
                left_x,
                top_cy,
                "远端",
                "#0969DA" if is_light else "#79C0FF",
                "#DDF4FF" if is_light else "#183B5E",
                "#80CCFF" if is_light else "#2F6CA3",
            )
        else:
            left_x = _draw_pill(
                left_x,
                top_cy,
                "本地",
                "#1A7F37" if is_light else "#56D364",
                "#DAFBE1" if is_light else "#163822",
                "#82E09B" if is_light else "#26643A",
            )

        # 3. 上行右侧：短提交哈希胶囊
        if b.short_oid:
            oid_font = QFont("Consolas", 8)
            fm_oid = QFontMetrics(oid_font)
            oid_txt = b.short_oid[:9]
            ow = fm_oid.horizontalAdvance(oid_txt) + 12.0
            oh = 18.0
            ox = right_x - ow
            orect = QRectF(ox, top_cy - oh * 0.5, ow, oh)
            o_bg = "#EAEFF4" if is_light else "#272B33"
            o_bd = "#D0D7DE" if is_light else "#3A404D"
            o_fg = "#57606A" if is_light else "#9DA5B4"
            painter.setPen(QPen(QColor(o_bd), 1.0))
            painter.setBrush(QBrush(QColor(o_bg)))
            painter.drawRoundedRect(orect, 4.5, 4.5)
            painter.setFont(oid_font)
            painter.setPen(QColor(o_fg))
            painter.drawText(orect, Qt.AlignCenter, oid_txt)
            right_x = ox - 8.0

        # 4. 上行中间：分支名（路径前缀弱化 + 末端分支名加粗高亮）
        name_font = QFont("Microsoft YaHei UI", 9)
        name_font.setBold(True)
        fm_name = QFontMetrics(name_font)
        avail_name_w = max(30, int(right_x - left_x))
        elided_name = fm_name.elidedText(b.name, Qt.ElideRight, avail_name_w)

        if is_selected:
            main_fg = QColor(th["repo_title_active"])
            pref_fg = QColor("#4A6A8A" if is_light else "#9EC4E8")
        elif rank == 0:
            main_fg = QColor("#9A6700" if is_light else "#FFD580")
            pref_fg = QColor("#B0883C" if is_light else "#BFA065")
        else:
            main_fg = QColor(th["text_primary"])
            pref_fg = QColor("#6E7781" if is_light else "#848E9C")

        painter.setFont(name_font)
        if "/" in elided_name:
            idx_slash = elided_name.rfind("/")
            p_part = elided_name[: idx_slash + 1]
            l_part = elided_name[idx_slash + 1 :]
            pw = fm_name.horizontalAdvance(p_part)
            painter.setPen(pref_fg)
            painter.drawText(QRectF(left_x, top_cy - 9.0, float(pw + 2), 18.0), Qt.AlignVCenter | Qt.AlignLeft, p_part)
            painter.setPen(main_fg)
            painter.drawText(
                QRectF(left_x + pw, top_cy - 9.0, float(max(10, avail_name_w - pw)), 18.0),
                Qt.AlignVCenter | Qt.AlignLeft,
                l_part,
            )
        else:
            painter.setPen(main_fg)
            painter.drawText(QRectF(left_x, top_cy - 9.0, float(avail_name_w), 18.0), Qt.AlignVCenter | Qt.AlignLeft, elided_name)

        # 5. 下行：最新提交说明
        sub_font = QFont("Microsoft YaHei UI", 8)
        fm_sub = QFontMetrics(sub_font)
        sub_left = float(rect.left() + 14)
        sub_w = max(30, int(rect.right() - sub_left - 14))
        sub_txt = b.subject or "(无提交说明)"
        elided_sub = fm_sub.elidedText(sub_txt, Qt.ElideRight, sub_w)
        sub_fg = QColor("#4A6A8A" if (is_selected and is_light) else ("#B8D4EE" if is_selected else th["text_muted"]))
        painter.setFont(sub_font)
        painter.setPen(sub_fg)
        painter.drawText(QRectF(sub_left, bot_y, float(sub_w), 18.0), Qt.AlignVCenter | Qt.AlignLeft, elided_sub)

        painter.restore()


class MergeBranchDialog(QDialog):
    """选择要合并进当前分支的目标分支与合并策略（宽敞双行卡片 + 近期合并置顶）."""

    def __init__(
        self,
        current_branch: str,
        local_branches: List[BranchInfo],
        remote_branches: List[BranchInfo],
        recent_refs: Optional[List[str]] = None,
        preselect_ref: str = "",
        on_clear_recent: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"合并分支到 {current_branch}")
        self.setMinimumSize(760, 580)
        self.resize(880, 680)

        self._current_branch = current_branch
        self._preselect_ref = preselect_ref
        self._on_clear_recent = on_clear_recent
        self._scope_filter: str = "ALL"  # ALL | LOCAL | REMOTE

        self._all_items: List[BranchInfo] = []
        self._by_name: Dict[str, BranchInfo] = {}
        for b in local_branches:
            if not b.is_current and b.name != current_branch:
                self._all_items.append(b)
                self._by_name[b.name] = b
        for rb in remote_branches:
            if rb.name != current_branch:
                self._all_items.append(rb)
                self._by_name[rb.name] = rb

        self._recent_refs: List[str] = [
            r for r in (recent_refs or []) if r in self._by_name
        ]

        self.result_options: Optional[MergeOptions] = None

        th = get_theme()
        is_light = th["name"] == "light"
        icons = build_toolbar_icons(th["name"])

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ================== 顶部标题信息条 ==================
        header_bar = QFrame(self)
        header_bar.setObjectName("MergeHeaderBar")
        hdr_bg = "#F3F6FA" if is_light else "#23252A"
        hdr_bd = "#D8DEE4" if is_light else "#343841"
        header_bar.setStyleSheet(
            f"""
            QFrame#MergeHeaderBar {{
                background-color: {hdr_bg};
                border-bottom: 1px solid {hdr_bd};
            }}
            QFrame#MergeHeaderBar QLabel {{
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
        ic_lbl.setPixmap(icons["merge"].pixmap(20, 20))
        hdr_row.addWidget(ic_lbl)

        title_lbl = QLabel("合并到当前分支", header_bar)
        title_lbl.setStyleSheet(f"color: {th['text_strong']}; font-size: 13.5px; font-weight: 600;")
        hdr_row.addWidget(title_lbl)

        cur_pill = QLabel(current_branch, header_bar)
        cp_fg = "#0969DA" if is_light else "#79C0FF"
        cp_bg = "#DDF4FF" if is_light else "#183B5E"
        cp_bd = "#80CCFF" if is_light else "#2F6CA3"
        cur_pill.setStyleSheet(
            f"QLabel {{ background:{cp_bg}; color:{cp_fg}; border:1px solid {cp_bd}; "
            f"border-radius: 11px; padding: 2px 11px; font-size: 12px; font-weight: bold; }}"
        )
        hdr_row.addWidget(cur_pill)
        hdr_row.addStretch(1)

        self.lbl_count = QLabel("", header_bar)
        cnt_fg = "#57606A" if is_light else "#9DA5B4"
        cnt_bg = "#EAEFF4" if is_light else "#2A2E36"
        cnt_bd = "#D0D7DE" if is_light else "#3B404C"
        self.lbl_count.setStyleSheet(
            f"QLabel {{ background:{cnt_bg}; color:{cnt_fg}; border:1px solid {cnt_bd}; "
            f"border-radius: 10px; padding: 2px 10px; font-size: 11.5px; font-weight: bold; }}"
        )
        hdr_row.addWidget(self.lbl_count)
        root.addWidget(header_bar)

        # ================== 中间主内容区 ==================
        body = QWidget(self)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(20, 14, 20, 14)
        body_layout.setSpacing(12)

        # 最近合并快捷胶囊条
        self.recent_bar = QFrame(body)
        self.recent_bar.setObjectName("RecentMergeBar")
        self.recent_bar_layout = QHBoxLayout(self.recent_bar)
        self.recent_bar_layout.setContentsMargins(10, 7, 10, 7)
        self.recent_bar_layout.setSpacing(8)
        self.recent_bar.setStyleSheet(
            f"QFrame#RecentMergeBar {{ background-color: {th['recent_bar_bg']}; "
            f"border: 1px solid {th['recent_bar_border']}; border-radius: 6px; }}"
        )
        body_layout.addWidget(self.recent_bar)
        self._rebuild_recent_bar()

        # 搜索框 + 本地/远端范围筛选胶囊
        search_row = QHBoxLayout()
        search_row.setSpacing(8)

        self.search_edit = QLineEdit(body)
        self.search_edit.setFixedHeight(32)
        self.search_edit.setPlaceholderText("搜索分支名或最新提交说明（留空时最近合并的分支自动置顶）...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._populate_list)
        search_row.addWidget(self.search_edit, 1)

        self._scope_group = QButtonGroup(self)
        self._scope_group.setExclusive(True)
        self._scope_btns: Dict[str, QPushButton] = {}
        for key, lbl_txt in [("ALL", "全部"), ("LOCAL", "本地"), ("REMOTE", "远端")]:
            b_pill = QPushButton(lbl_txt, body)
            b_pill.setObjectName("FilterPill")
            b_pill.setCheckable(True)
            b_pill.setFixedHeight(30)
            b_pill.setCursor(Qt.PointingHandCursor)
            if key == "ALL":
                b_pill.setChecked(True)
            b_pill.clicked.connect(lambda _chk=False, k=key: self._set_scope_filter(k))
            self._scope_group.addButton(b_pill)
            self._scope_btns[key] = b_pill
            search_row.addWidget(b_pill)

        body_layout.addLayout(search_row)

        # 双行自绘分支卡片列表
        self.branch_list = QListWidget(body)
        self.branch_list.setMouseTracking(True)
        self.branch_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.branch_list.setItemDelegate(_MergeBranchDelegate(self.branch_list))
        self.branch_list.itemDoubleClicked.connect(lambda _it: self._on_accept())
        list_bd = "#D8DEE4" if is_light else "#343841"
        self.branch_list.setStyleSheet(
            f"QListWidget {{ background-color: {th['graph_row_bg']}; border: 1px solid {list_bd}; "
            f"border-radius: 6px; outline: none; }}"
        )
        body_layout.addWidget(self.branch_list, 1)

        # 合并参数选项卡片
        opts_card = QFrame(body)
        opts_card.setObjectName("MergeOptionsCard")
        card_bg = "#F3F6FA" if is_light else "#23252A"
        card_bd = "#D8DEE4" if is_light else "#343841"
        opts_card.setStyleSheet(
            f"""
            QFrame#MergeOptionsCard {{
                background-color: {card_bg};
                border: 1px solid {card_bd};
                border-radius: 6px;
            }}
            QFrame#MergeOptionsCard QCheckBox {{
                background: transparent;
                border: none;
            }}
            """
        )
        oc_layout = QVBoxLayout(opts_card)
        oc_layout.setContentsMargins(12, 10, 12, 10)
        oc_layout.setSpacing(8)

        self.chk_fetch_first = QCheckBox("若选择「远端」分支，合并前先自动 Fetch 该分支远端最新状态（推荐）", opts_card)
        self.chk_fetch_first.setChecked(True)
        oc_layout.addWidget(self.chk_fetch_first)

        opts_row = QHBoxLayout()
        opts_row.setSpacing(18)
        self.chk_no_ff = QCheckBox("始终生成合并提交节点 (--no-ff)", opts_card)
        opts_row.addWidget(self.chk_no_ff)

        self.chk_no_commit = QCheckBox("合并后暂不自动提交 (--no-commit，留在工作区检查后再提交)", opts_card)
        self.chk_no_commit.toggled.connect(self._on_no_commit_toggled)
        opts_row.addWidget(self.chk_no_commit)
        opts_row.addStretch(1)
        oc_layout.addLayout(opts_row)

        self.msg_edit = QLineEdit(opts_card)
        self.msg_edit.setFixedHeight(30)
        self.msg_edit.setPlaceholderText("可选：自定义合并提交说明（留空则使用 Git 标准合并说明）")
        oc_layout.addWidget(self.msg_edit)

        body_layout.addWidget(opts_card)
        root.addWidget(body, 1)

        # ================== 底部全宽色带操作栏 ==================
        footer = QFrame(self)
        footer.setObjectName("MergeFooter")
        footer.setStyleSheet(
            f"""
            QFrame#MergeFooter {{
                background-color: {hdr_bg};
                border-top: 1px solid {hdr_bd};
            }}
            QFrame#MergeFooter QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        btn_row = QHBoxLayout(footer)
        btn_row.setContentsMargins(20, 12, 20, 12)
        btn_row.setSpacing(10)

        tip_lbl = QLabel("提示：双击分支条目或按回车即可直接开始合并", footer)
        tip_lbl.setStyleSheet(f"color: {th['text_muted']}; font-size: 12px;")
        btn_row.addWidget(tip_lbl)
        btn_row.addStretch(1)

        btn_cancel = QPushButton("取消", footer)
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.setFixedHeight(32)
        btn_cancel.setMinimumWidth(82)
        btn_cancel.setAutoDefault(False)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        self.btn_ok = QPushButton("开始合并 (Merge)", footer)
        self.btn_ok.setObjectName("PrimaryButton")
        self.btn_ok.setCursor(Qt.PointingHandCursor)
        self.btn_ok.setFixedHeight(32)
        self.btn_ok.setMinimumWidth(156)
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._on_accept)
        btn_row.addWidget(self.btn_ok)

        root.addWidget(footer)

        if preselect_ref:
            self.search_edit.setText(preselect_ref)
        else:
            self._populate_list()

        if self._recent_refs and not preselect_ref:
            self.branch_list.setFocus()
        else:
            self.search_edit.setFocus()

    def _set_scope_filter(self, key: str) -> None:
        self._scope_filter = key
        self._populate_list()

    def _rebuild_recent_bar(self) -> None:
        while self.recent_bar_layout.count():
            item = self.recent_bar_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not self._recent_refs:
            self.recent_bar.setVisible(False)
            return

        th = get_theme()
        icons = build_toolbar_icons(th["name"])
        self.recent_bar.setVisible(True)

        ic = QLabel(self.recent_bar)
        ic.setFixedSize(16, 16)
        ic.setPixmap(icons["history"].pixmap(15, 15))
        ic.setStyleSheet("background: transparent; border: none;")
        self.recent_bar_layout.addWidget(ic)

        lbl = QLabel("最近合并：", self.recent_bar)
        lbl.setStyleSheet(f"color: {th['recent_lbl']}; font-weight: 600; font-size: 12px; border: none; background: transparent;")
        self.recent_bar_layout.addWidget(lbl)

        bg0, bd0, fg0, hv0 = th["recent_btn0"]
        bgN, bdN, fgN, hvN = th["recent_btnN"]
        for idx, ref_name in enumerate(self._recent_refs[:4]):
            prefix = "★ 上次: " if idx == 0 else ""
            btn = QPushButton(f"{prefix}{ref_name}", self.recent_bar)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setAutoDefault(False)
            btn.setToolTip(f"点击选中 {ref_name}（双击列表项可直接合并）")
            if idx == 0:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {bg0}; border: 1px solid {bd0}; "
                    f"color: {fg0}; font-weight: bold; font-size: 12px; padding: 3px 10px; border-radius: 5px; }}"
                    f"QPushButton:hover {{ background-color: {hv0}; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {bgN}; border: 1px solid {bdN}; "
                    f"color: {fgN}; font-size: 12px; padding: 3px 9px; border-radius: 5px; }}"
                    f"QPushButton:hover {{ background-color: {hvN}; }}"
                )
            btn.clicked.connect(lambda _chk=False, r=ref_name: self._pick_recent_ref(r))
            self.recent_bar_layout.addWidget(btn)

        self.recent_bar_layout.addStretch(1)

        if self._on_clear_recent is not None:
            btn_clr = QPushButton("清空记录", self.recent_bar)
            btn_clr.setCursor(Qt.PointingHandCursor)
            btn_clr.setAutoDefault(False)
            btn_clr.setStyleSheet(
                "QPushButton { background: transparent; border: none; color: #8B949E; font-size: 12px; padding: 2px 6px; }"
                "QPushButton:hover { color: #F48771; }"
            )
            btn_clr.clicked.connect(self._handle_clear_recent)
            self.recent_bar_layout.addWidget(btn_clr)

    def _pick_recent_ref(self, ref_name: str) -> None:
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._scope_filter = "ALL"
        self._scope_btns["ALL"].setChecked(True)
        self._preselect_ref = ref_name
        self._populate_list()
        self.branch_list.setFocus()

    def _handle_clear_recent(self) -> None:
        if self._on_clear_recent:
            self._on_clear_recent()
        self._recent_refs.clear()
        self._preselect_ref = ""
        self._rebuild_recent_bar()
        self._populate_list()

    def _on_no_commit_toggled(self, checked: bool) -> None:
        self.msg_edit.setEnabled(not checked)

    def _match_scope(self, b: BranchInfo) -> bool:
        if self._scope_filter == "LOCAL":
            return not b.is_remote
        if self._scope_filter == "REMOTE":
            return b.is_remote
        return True

    def _populate_list(self, _text: str = "") -> None:
        kw = self.search_edit.text().strip().lower()
        self.branch_list.clear()

        recent_set = set(self._recent_refs)
        ordered_items: List[tuple] = []

        if not kw and self._recent_refs:
            for rank, r_name in enumerate(self._recent_refs):
                b = self._by_name.get(r_name)
                if b and self._match_scope(b):
                    ordered_items.append((b, rank))
            for b in self._all_items:
                if b.name not in recent_set and self._match_scope(b):
                    ordered_items.append((b, None))
        else:
            for b in self._all_items:
                if not self._match_scope(b):
                    continue
                if (not kw) or (kw in b.name.lower()) or (kw in b.subject.lower()):
                    rank = self._recent_refs.index(b.name) if b.name in recent_set else None
                    ordered_items.append((b, rank))

        self.lbl_count.setText(f"匹配 {len(ordered_items)} / {len(self._all_items)} 个分支")

        select_row = 0
        target_exact = self._preselect_ref or self.search_edit.text().strip()

        for idx, (b, rank) in enumerate(ordered_items):
            tag = "远端" if b.is_remote else "本地"
            it = QListWidgetItem(b.name)
            it.setData(ROLE_BRANCH_OBJ, b)
            it.setData(ROLE_RECENT_RANK, rank)
            it.setToolTip(f"[{tag}] {b.name}\n最新提交: {b.short_oid}\n提交标题: {b.subject}")
            self.branch_list.addItem(it)
            if target_exact and b.name.lower() == target_exact.lower():
                select_row = idx

        if self.branch_list.count() > 0:
            self.branch_list.setCurrentRow(select_row)

    def _on_accept(self) -> None:
        cur = self.branch_list.currentItem()
        if not cur:
            show_info(self, "未选择分支", "请选择目标分支", "请先从列表中选择一个要合并进当前分支的目标分支。", kind="info")
            return
        b: BranchInfo = cur.data(ROLE_BRANCH_OBJ)
        self.result_options = MergeOptions(
            target_ref=b.name,
            is_remote=b.is_remote,
            fetch_remote_first=self.chk_fetch_first.isChecked(),
            no_ff=self.chk_no_ff.isChecked(),
            no_commit=self.chk_no_commit.isChecked(),
            custom_message=self.msg_edit.text().strip(),
        )
        self.accept()
