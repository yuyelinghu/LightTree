"""工作区未提交更改面板（Sourcetree 风格：左上已暂存 + 左中未暂存 + 左下提交框 + 右侧 Hunk Diff）."""

from collections import Counter
import os
from typing import List, Optional

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..models import DiffResult, FileChange, RepoStatus
from ..theme import get_theme
from .confirm_dialog import ask_confirm, show_info
from .diff_viewer import DiffViewer
from .file_item_delegate import FileListItemDelegate, ROLE_FILE_PATH, ROLE_FILE_STATUS


class ModernComboBox(QComboBox):
    """自绘高清抗锯齿 ⌄ 下拉箭头并消除 Windows 原生弹出容器白边的现代下拉框."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setView(QListView())
        self.setCursor(Qt.PointingHandCursor)

    def showPopup(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        bg = "#FFFFFF" if is_light else "#23262D"
        bd = "#CFD7DF" if is_light else "#454C59"
        popup = self.view().window()
        if popup is not None:
            popup.setStyleSheet(
                f"QFrame {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 6px; }}"
            )
        super().showPopup()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        th = get_theme()
        is_light = th["name"] == "light"
        col = QColor("#57606A" if is_light else "#9DA5B4")
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(col, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        cx = float(self.width() - 13)
        cy = float(self.height() * 0.5)
        p.drawLine(QPointF(cx - 3.6, cy - 1.6), QPointF(cx, cy + 2.2))
        p.drawLine(QPointF(cx, cy + 2.2), QPointF(cx + 3.6, cy - 1.6))
        p.end()


class WorkspacePanel(QWidget):
    """工作区暂存、丢弃、Hunk 操作与 Commit 提交面板."""

    stage_files_requested = Signal(list)          # List[str]
    unstage_files_requested = Signal(list)        # List[str]
    discard_files_requested = Signal(list)        # List[FileChange]
    file_diff_requested = Signal(str, bool, bool, bool)  # (path, staged, is_untracked, full_diff)
    hunk_action_requested = Signal(str, bytes, object)   # (action, header_bytes, DiffHunk)
    commit_requested = Signal(str, bool, bool)    # (message, amend, push_after)
    amend_toggled_for_last_msg = Signal()
    reveal_in_explorer_requested = Signal(str)    # relative file path
    resolve_conflict_requested = Signal(str, str) # (file_path, strategy)
    merge_abort_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._staged_all: List[FileChange] = []
        self._unstaged_all: List[FileChange] = []
        self._status_filter: str = "ALL"  # ALL | M | NEW | D
        self._ext_filter: str = "ALL"     # ALL | ".cpp" | ".meta" | ...
        self._exclude_meta: bool = False
        self._sort_mode: str = "path"     # path | ext | name | status
        self._is_merging: bool = False

        # 当前正在右侧预览的目标: (path, is_staged, is_untracked)
        self._active_diff_target: Optional[tuple] = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        h_split = QSplitter(Qt.Horizontal, self)

        # ================== 左侧：暂存区 / 未暂存区 / 提交区 ==================
        left_col = QWidget(self)
        left_layout = QVBoxLayout(left_col)
        left_layout.setContentsMargins(6, 6, 6, 6)
        left_layout.setSpacing(6)

        # 合并进行中提示横幅（仅在存在 .git/MERGE_HEAD 时显示）
        self.merge_banner = QWidget(left_col)
        self.merge_banner.setVisible(False)
        mb_layout = QHBoxLayout(self.merge_banner)
        mb_layout.setContentsMargins(10, 6, 8, 6)
        mb_layout.setSpacing(8)
        self.lbl_merge_state = QLabel("")
        self.lbl_merge_state.setWordWrap(True)
        mb_layout.addWidget(self.lbl_merge_state, 1)
        self.btn_abort_merge = QPushButton("中止合并 (Abort)")
        self.btn_abort_merge.setObjectName("DangerButton")
        self.btn_abort_merge.clicked.connect(self._on_abort_merge_clicked)
        mb_layout.addWidget(self.btn_abort_merge)
        left_layout.addWidget(self.merge_banner)

        # 顶部文件名快速筛选
        self.path_filter_edit = QLineEdit()
        self.path_filter_edit.setPlaceholderText("按文件名或路径过滤工作区变更...")
        self.path_filter_edit.setClearButtonEnabled(True)
        self.path_filter_edit.textChanged.connect(self._refresh_lists_view)
        left_layout.addWidget(self.path_filter_edit)

        lists_split = QSplitter(Qt.Vertical, left_col)

        # ---------- 1) 已暂存文件 ----------
        staged_box = QWidget()
        st_layout = QVBoxLayout(staged_box)
        st_layout.setContentsMargins(0, 0, 0, 0)
        st_layout.setSpacing(4)

        st_hdr = QHBoxLayout()
        st_hdr.setSpacing(6)
        self.staged_title = QLabel("已暂存文件")
        self.staged_title.setObjectName("SectionTitle")
        st_hdr.addWidget(self.staged_title)

        self.staged_count_pill = QLabel("0")
        self.staged_count_pill.setAlignment(Qt.AlignCenter)
        st_hdr.addWidget(self.staged_count_pill)
        st_hdr.addStretch(1)

        self.btn_unstage_sel = QPushButton("取消暂存选中")
        self.btn_unstage_sel.setFixedHeight(25)
        self.btn_unstage_sel.clicked.connect(self._unstage_selected)
        st_hdr.addWidget(self.btn_unstage_sel)

        self.btn_unstage_all = QPushButton("全部取消暂存")
        self.btn_unstage_all.setFixedHeight(25)
        self.btn_unstage_all.clicked.connect(self._unstage_all)
        st_hdr.addWidget(self.btn_unstage_all)
        st_layout.addLayout(st_hdr)

        self.staged_list = QListWidget()
        self.staged_list.setMouseTracking(True)
        self.staged_list.setItemDelegate(FileListItemDelegate(self.staged_list))
        self.staged_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.staged_list.setToolTip("单击查看暂存区 Diff，双击快速取消暂存")
        self.staged_list.itemClicked.connect(self._on_staged_item_clicked)
        self.staged_list.itemDoubleClicked.connect(self._on_staged_item_double_clicked)
        self.staged_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.staged_list.customContextMenuRequested.connect(self._on_staged_context_menu)
        st_layout.addWidget(self.staged_list, 1)

        lists_split.addWidget(staged_box)

        # ---------- 2) 未暂存文件 ----------
        unstaged_box = QWidget()
        un_layout = QVBoxLayout(unstaged_box)
        un_layout.setContentsMargins(0, 4, 0, 0)
        un_layout.setSpacing(4)

        un_hdr = QHBoxLayout()
        un_hdr.setSpacing(6)
        self.unstaged_title = QLabel("未暂存文件")
        self.unstaged_title.setObjectName("SectionTitle")
        un_hdr.addWidget(self.unstaged_title)

        self.unstaged_count_pill = QLabel("0")
        self.unstaged_count_pill.setAlignment(Qt.AlignCenter)
        un_hdr.addWidget(self.unstaged_count_pill)
        un_hdr.addStretch(1)

        self.btn_discard_sel = QPushButton("丢弃选中")
        self.btn_discard_sel.setObjectName("DangerButton")
        self.btn_discard_sel.setFixedHeight(25)
        self.btn_discard_sel.setToolTip("还原选中已跟踪文件的修改，或删除选中的未跟踪文件")
        self.btn_discard_sel.clicked.connect(self._discard_selected)
        un_hdr.addWidget(self.btn_discard_sel)

        self.btn_stage_sel = QPushButton("暂存选中")
        self.btn_stage_sel.setFixedHeight(25)
        self.btn_stage_sel.clicked.connect(self._stage_selected)
        un_hdr.addWidget(self.btn_stage_sel)

        self.btn_stage_non_del = QPushButton("暂存非删项")
        self.btn_stage_non_del.setFixedHeight(25)
        self.btn_stage_non_del.setToolTip("暂存当前列表中的所有修改与新增文件，自动跳过已删除(D)条目，防止误扫入提交")
        self.btn_stage_non_del.clicked.connect(self._stage_all_non_deleted)
        un_hdr.addWidget(self.btn_stage_non_del)
        un_layout.addLayout(un_hdr)

        # 状态分类胶囊过滤条
        pill_bar = QHBoxLayout()
        pill_bar.setSpacing(4)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        self._pill_buttons = {}
        for key, title in [("ALL", "全部"), ("M", "修改 M"), ("NEW", "新增 ?"), ("D", "删除 D")]:
            btn = QPushButton(title)
            btn.setObjectName("FilterPill")
            btn.setCheckable(True)
            if key == "ALL":
                btn.setChecked(True)
            btn.clicked.connect(lambda _chk, k=key: self._set_status_filter(k))
            self._filter_group.addButton(btn)
            self._pill_buttons[key] = btn
            pill_bar.addWidget(btn)
        pill_bar.addStretch(1)
        un_layout.addLayout(pill_bar)

        # 文件类型筛选 + 排序工具条（卡片化浅层背景，下拉框自动按内容适配宽度不截断）
        self.filter_sort_bar = QFrame()
        self.filter_sort_bar.setObjectName("FilterSortBar")
        sort_bar = QHBoxLayout(self.filter_sort_bar)
        sort_bar.setContentsMargins(7, 4, 7, 4)
        sort_bar.setSpacing(6)

        self.lbl_ext_tag = QLabel("类型")
        sort_bar.addWidget(self.lbl_ext_tag)

        self.ext_filter_combo = ModernComboBox()
        self.ext_filter_combo.setFixedHeight(26)
        self.ext_filter_combo.setMinimumWidth(142)
        self.ext_filter_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.ext_filter_combo.setToolTip("按文件扩展名筛选未暂存文件（自动按数量降序排列）")
        self.ext_filter_combo.addItem("全部类型", "ALL")
        self.ext_filter_combo.currentIndexChanged.connect(self._on_ext_filter_changed)
        sort_bar.addWidget(self.ext_filter_combo)

        self.btn_exclude_meta = QPushButton("排除 .meta")
        self.btn_exclude_meta.setObjectName("FilterPill")
        self.btn_exclude_meta.setCursor(Qt.PointingHandCursor)
        self.btn_exclude_meta.setCheckable(True)
        self.btn_exclude_meta.setFixedHeight(26)
        self.btn_exclude_meta.setToolTip("一键隐藏所有 .meta 伴生文件，只看真实资源与源码变更")
        self.btn_exclude_meta.toggled.connect(self._on_exclude_meta_toggled)
        self.btn_exclude_meta.setVisible(False)
        sort_bar.addWidget(self.btn_exclude_meta)

        sort_bar.addStretch(1)

        self.lbl_sort_tag = QLabel("排序")
        sort_bar.addWidget(self.lbl_sort_tag)

        self.sort_combo = ModernComboBox()
        self.sort_combo.setFixedHeight(26)
        self.sort_combo.setMinimumWidth(104)
        self.sort_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.sort_combo.setToolTip("切换已暂存与未暂存文件列表的排列方式")
        self.sort_combo.addItem("按路径", "path")
        self.sort_combo.addItem("按文件类型", "ext")
        self.sort_combo.addItem("按文件名", "name")
        self.sort_combo.addItem("按状态", "status")
        self.sort_combo.currentIndexChanged.connect(self._on_sort_mode_changed)
        sort_bar.addWidget(self.sort_combo)

        un_layout.addWidget(self.filter_sort_bar)

        self.unstaged_list = QListWidget()
        self.unstaged_list.setMouseTracking(True)
        self.unstaged_list.setItemDelegate(FileListItemDelegate(self.unstaged_list))
        self.unstaged_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.unstaged_list.setToolTip("单击查看工作区 Diff 与 Hunk 操作，双击快速暂存该文件")
        self.unstaged_list.itemClicked.connect(self._on_unstaged_item_clicked)
        self.unstaged_list.itemDoubleClicked.connect(self._on_unstaged_item_double_clicked)
        self.unstaged_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.unstaged_list.customContextMenuRequested.connect(self._on_unstaged_context_menu)
        un_layout.addWidget(self.unstaged_list, 1)

        lists_split.addWidget(unstaged_box)
        lists_split.setStretchFactor(0, 4)
        lists_split.setStretchFactor(1, 6)
        left_layout.addWidget(lists_split, 1)

        # ---------- 3) 提交说明与提交按钮（卡片化容器） ----------
        self.commit_card = QFrame()
        self.commit_card.setObjectName("CommitCard")
        cb_layout = QVBoxLayout(self.commit_card)
        cb_layout.setContentsMargins(8, 7, 8, 7)
        cb_layout.setSpacing(6)

        cb_hdr = QHBoxLayout()
        cb_lbl = QLabel("提交说明")
        cb_lbl.setObjectName("SectionTitle")
        cb_hdr.addWidget(cb_lbl)

        self.history_combo = ModernComboBox()
        self.history_combo.setMinimumWidth(140)
        self.history_combo.addItem("历史提交消息...")
        self.history_combo.activated.connect(self._on_history_msg_picked)
        cb_hdr.addWidget(self.history_combo, 1)

        self.amend_chk = QCheckBox("修正上次提交 (Amend)")
        self.amend_chk.toggled.connect(self._on_amend_toggled)
        cb_hdr.addWidget(self.amend_chk)
        cb_layout.addLayout(cb_hdr)

        self.commit_edit = QPlainTextEdit()
        self.commit_edit.setPlaceholderText("输入提交说明（建议中文描述，按 Ctrl+Enter 快速提交）...")
        self.commit_edit.setFixedHeight(84)
        self.commit_edit.textChanged.connect(self._update_commit_btn_state)
        cb_layout.addWidget(self.commit_edit)

        cb_btns = QHBoxLayout()
        cb_btns.setSpacing(6)
        cb_btns.addStretch(1)

        self.btn_commit = QPushButton("提交 (Commit)")
        self.btn_commit.setObjectName("PrimaryButton")
        self.btn_commit.setMinimumHeight(30)
        self.btn_commit.clicked.connect(lambda: self._trigger_commit(push_after=False))
        cb_btns.addWidget(self.btn_commit)

        self.btn_commit_push = QPushButton("提交并推送")
        self.btn_commit_push.setMinimumHeight(30)
        self.btn_commit_push.clicked.connect(lambda: self._trigger_commit(push_after=True))
        cb_btns.addWidget(self.btn_commit_push)

        cb_layout.addLayout(cb_btns)
        left_layout.addWidget(self.commit_card)

        h_split.addWidget(left_col)

        # ================== 右侧：可交互 Hunk Diff 预览 ==================
        self.diff_viewer = DiffViewer(self)
        self.diff_viewer.hunk_action_requested.connect(self._on_hunk_action)
        self.diff_viewer.load_full_diff_requested.connect(self._on_load_full_diff)
        h_split.addWidget(self.diff_viewer)

        h_split.setStretchFactor(0, 4)
        h_split.setStretchFactor(1, 7)
        root.addWidget(h_split, 1)

        # Ctrl+Enter 快捷提交
        sc = QShortcut(QKeySequence("Ctrl+Return"), self.commit_edit)
        sc.activated.connect(lambda: self._trigger_commit(push_after=False))

        self._apply_workspace_chrome_theme()
        self._update_commit_btn_state()

    # ------------------------------------------------------------------
    # 状态更新与渲染
    # ------------------------------------------------------------------

    def set_commit_history_messages(self, messages: List[str]) -> None:
        self.history_combo.blockSignals(True)
        self.history_combo.clear()
        self.history_combo.addItem("历史提交消息...")
        for m in messages:
            first_line = m.splitlines()[0][:55]
            self.history_combo.addItem(first_line, m)
        self.history_combo.blockSignals(False)

    def fill_commit_message_if_empty(self, msg: str) -> None:
        if not self.commit_edit.toPlainText().strip() and msg:
            self.commit_edit.setPlainText(msg)

    def clear_after_commit(self) -> None:
        self.commit_edit.clear()
        self.amend_chk.blockSignals(True)
        self.amend_chk.setChecked(False)
        self.amend_chk.blockSignals(False)
        self._update_commit_btn_state()

    def update_status(self, status: RepoStatus) -> None:
        self._staged_all = status.staged
        self._unstaged_all = status.unstaged
        self._is_merging = status.is_merging

        conflict_cnt = sum(1 for f in self._unstaged_all if f.is_conflicted)
        self._apply_merge_banner_style(status.is_merging, conflict_cnt, status.merge_head_short)
        if status.is_merging and status.merge_msg and not self.commit_edit.toPlainText().strip():
            self.commit_edit.setPlainText(status.merge_msg)

        # 更新各状态胶囊计数
        c_m = sum(1 for f in self._unstaged_all if f.worktree_status == "M" or f.is_conflicted)
        c_new = sum(1 for f in self._unstaged_all if f.is_untracked)
        c_d = sum(1 for f in self._unstaged_all if f.worktree_status == "D")
        self._pill_buttons["ALL"].setText(f"全部 ({len(self._unstaged_all)})")
        self._pill_buttons["M"].setText(f"修改 M ({c_m})")
        self._pill_buttons["NEW"].setText(f"新增 ? ({c_new})")
        self._pill_buttons["D"].setText(f"删除 D ({c_d})")

        self._rebuild_ext_filter_options()
        self._refresh_lists_view()
        self._update_commit_btn_state()

    def set_diff_result(self, diff: DiffResult, staged: bool, preserve_scroll: bool = True) -> None:
        if not self._active_diff_target:
            return
        cur_path, cur_staged, _ = self._active_diff_target
        if cur_path != diff.path or cur_staged != staged:
            return
        self.diff_viewer.set_diff(
            diff,
            mode="staged" if staged else "unstaged",
            preserve_scroll=preserve_scroll,
        )

    @staticmethod
    def _file_ext_key(fc: FileChange) -> str:
        raw = fc.path.rstrip("/\\")
        if fc.path.endswith(("/", "\\")):
            return "(目录)"
        ext = os.path.splitext(raw)[1].lower()
        return ext if ext else "(无后缀)"

    def _rebuild_ext_filter_options(self) -> None:
        counts = Counter(self._file_ext_key(f) for f in self._unstaged_all)
        meta_cnt = counts.get(".meta", 0)
        self.btn_exclude_meta.setVisible(meta_cnt > 0)
        if meta_cnt > 0:
            self.btn_exclude_meta.setText(f"排除 .meta ({meta_cnt})")
        elif self._exclude_meta:
            self._exclude_meta = False
            self.btn_exclude_meta.blockSignals(True)
            self.btn_exclude_meta.setChecked(False)
            self.btn_exclude_meta.blockSignals(False)

        prev_ext = self._ext_filter
        self.ext_filter_combo.blockSignals(True)
        self.ext_filter_combo.clear()
        self.ext_filter_combo.addItem(f"全部类型 ({len(self._unstaged_all)})", "ALL")
        for ext, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            self.ext_filter_combo.addItem(f"{ext} ({cnt})", ext)

        restored_idx = 0
        for i in range(self.ext_filter_combo.count()):
            if self.ext_filter_combo.itemData(i) == prev_ext:
                restored_idx = i
                break
        self.ext_filter_combo.setCurrentIndex(restored_idx)
        self._ext_filter = self.ext_filter_combo.currentData() or "ALL"
        self.ext_filter_combo.blockSignals(False)

    def _on_ext_filter_changed(self, _idx: int) -> None:
        self._ext_filter = self.ext_filter_combo.currentData() or "ALL"
        # 显式选择了 .meta 时自动关闭「排除 .meta」避免结果为空
        if self._ext_filter == ".meta" and self._exclude_meta:
            self._exclude_meta = False
            self.btn_exclude_meta.blockSignals(True)
            self.btn_exclude_meta.setChecked(False)
            self.btn_exclude_meta.blockSignals(False)
        self._refresh_lists_view()

    def _on_exclude_meta_toggled(self, checked: bool) -> None:
        self._exclude_meta = checked
        if checked and self._ext_filter == ".meta":
            self._ext_filter = "ALL"
            self.ext_filter_combo.blockSignals(True)
            self.ext_filter_combo.setCurrentIndex(0)
            self.ext_filter_combo.blockSignals(False)
        self._refresh_lists_view()

    def _on_sort_mode_changed(self, _idx: int) -> None:
        self._sort_mode = self.sort_combo.currentData() or "path"
        self._refresh_lists_view()

    def _sort_file_changes(self, items: List[FileChange], staged: bool) -> List[FileChange]:
        mode = self._sort_mode
        if mode == "ext":
            return sorted(
                items,
                key=lambda f: (
                    self._file_ext_key(f),
                    os.path.basename(f.path.rstrip("/\\")).lower(),
                    f.display_path.lower(),
                ),
            )
        if mode == "name":
            return sorted(
                items,
                key=lambda f: (
                    os.path.basename(f.path.rstrip("/\\")).lower(),
                    f.display_path.lower(),
                ),
            )
        if mode == "status":
            order = {"U": 0, "M": 1, "A": 2, "?": 3, "R": 4, "C": 4, "D": 5}
            def _st_key(f: FileChange):
                if f.is_conflicted:
                    code = "U"
                elif staged:
                    code = f.index_status
                else:
                    code = "?" if f.is_untracked else f.worktree_status
                return (order.get(code, 9), self._file_ext_key(f), f.display_path.lower())
            return sorted(items, key=_st_key)
        return sorted(items, key=lambda f: f.display_path.lower())

    def _set_status_filter(self, key: str) -> None:
        self._status_filter = key
        self._refresh_lists_view()

    def _match_unstaged_filter(self, fc: FileChange, text_kw: str) -> bool:
        if text_kw and text_kw not in fc.display_path.lower():
            return False
        ext_key = self._file_ext_key(fc)
        if self._exclude_meta and ext_key == ".meta":
            return False
        if self._ext_filter != "ALL" and ext_key != self._ext_filter:
            return False
        if self._status_filter == "M":
            return fc.worktree_status == "M" or fc.is_conflicted
        elif self._status_filter == "NEW":
            return fc.is_untracked
        elif self._status_filter == "D":
            return fc.worktree_status == "D"
        return True

    def _apply_merge_banner_style(self, is_merging: bool, conflict_cnt: int, head_short: str) -> None:
        self._last_merge_head_short = head_short
        if not is_merging:
            self.merge_banner.setVisible(False)
            return
        th = get_theme()
        self.merge_banner.setVisible(True)
        if conflict_cnt > 0:
            bg, bd, fg = th["merge_conflict_bar"]
            self.merge_banner.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {bd}; border-radius: 5px;"
            )
            self.lbl_merge_state.setStyleSheet(f"color: {fg}; font-weight: bold; border: none; background: transparent;")
            self.lbl_merge_state.setText(
                f"🔀 合并进行中 ({head_short})：还有 {conflict_cnt} 个冲突文件 [U] 待解决"
            )
        else:
            bg, bd, fg = th["merge_ready_bar"]
            self.merge_banner.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {bd}; border-radius: 5px;"
            )
            self.lbl_merge_state.setStyleSheet(f"color: {fg}; font-weight: bold; border: none; background: transparent;")
            self.lbl_merge_state.setText(
                f"✅ 合并冲突已全部解决 ({head_short})，点击下方「提交」即可完成合并"
            )

    def _apply_workspace_chrome_theme(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        card_bg = "#F3F6FA" if is_light else "#23252A"
        card_bd = "#D8DEE4" if is_light else "#343841"
        self.commit_card.setStyleSheet(
            f"""
            QFrame#CommitCard {{
                background-color: {card_bg};
                border: 1px solid {card_bd};
                border-radius: 6px;
            }}
            QFrame#CommitCard QLabel, QFrame#CommitCard QCheckBox {{
                background: transparent;
                border: none;
            }}
            """
        )
        self.filter_sort_bar.setStyleSheet(
            f"""
            QFrame#FilterSortBar {{
                background-color: {card_bg};
                border: 1px solid {card_bd};
                border-radius: 6px;
            }}
            QFrame#FilterSortBar QLabel {{
                background: transparent;
                border: none;
                color: {th['text_muted']};
                font-size: 11.5px;
            }}
            """
        )
        self._update_count_pills_style()

    def _update_count_pills_style(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        st_cnt = len(self._staged_all)
        un_cnt = len(self._unstaged_all)

        if st_cnt > 0:
            s_fg = "#1A7F37" if is_light else "#56D364"
            s_bg = "#DAFBE1" if is_light else "#163822"
            s_bd = "#82E09B" if is_light else "#26643A"
        else:
            s_fg = "#57606A" if is_light else "#9DA5B4"
            s_bg = "#EAEFF4" if is_light else "#2A2E36"
            s_bd = "#D0D7DE" if is_light else "#3B404C"
        self.staged_count_pill.setStyleSheet(
            f"QLabel {{ background:{s_bg}; color:{s_fg}; border:1px solid {s_bd}; border-radius:9px; "
            f"padding:0px 7px; font-size:11px; font-weight:bold; }}"
        )

        if un_cnt > 0:
            u_fg, u_bg, u_bd = th["repo_pill_dirty"]
        else:
            u_fg = "#57606A" if is_light else "#9DA5B4"
            u_bg = "#EAEFF4" if is_light else "#2A2E36"
            u_bd = "#D0D7DE" if is_light else "#3B404C"
        self.unstaged_count_pill.setStyleSheet(
            f"QLabel {{ background:{u_bg}; color:{u_fg}; border:1px solid {u_bd}; border-radius:9px; "
            f"padding:0px 7px; font-size:11px; font-weight:bold; }}"
        )

    def apply_theme(self) -> None:
        conflict_cnt = sum(1 for f in self._unstaged_all if f.is_conflicted)
        self._apply_merge_banner_style(
            self._is_merging, conflict_cnt, getattr(self, "_last_merge_head_short", "")
        )
        self._apply_workspace_chrome_theme()
        self._refresh_lists_view()
        self.diff_viewer.apply_theme()

    def _refresh_lists_view(self) -> None:
        kw = self.path_filter_edit.text().strip().lower()
        th = get_theme()
        badges = th["status_badges"]
        default_fg = th["text_primary"]

        # 1. 填充暂存列表
        staged_filtered = self._sort_file_changes(
            [f for f in self._staged_all if not kw or kw in f.display_path.lower()],
            staged=True,
        )
        self.staged_count_pill.setText(str(len(self._staged_all)))
        self.staged_list.blockSignals(True)
        self.staged_list.clear()
        for fc in staged_filtered:
            code = "U" if fc.is_conflicted else fc.index_status
            _fg, _bg, desc = badges.get(code, (default_fg, "#333333", code))
            it = QListWidgetItem(fc.display_path)
            it.setData(Qt.UserRole, fc)
            it.setData(ROLE_FILE_STATUS, code)
            it.setData(ROLE_FILE_PATH, fc.display_path)
            it.setToolTip(f"已暂存 ({desc}): {fc.display_path}\n双击取消暂存")
            self.staged_list.addItem(it)
        self.staged_list.blockSignals(False)

        # 2. 填充未暂存列表
        unstaged_filtered = self._sort_file_changes(
            [f for f in self._unstaged_all if self._match_unstaged_filter(f, kw)],
            staged=False,
        )
        if len(unstaged_filtered) != len(self._unstaged_all):
            self.unstaged_count_pill.setText(f"{len(unstaged_filtered)}/{len(self._unstaged_all)}")
        else:
            self.unstaged_count_pill.setText(str(len(self._unstaged_all)))
        self._update_count_pills_style()
        self.unstaged_list.blockSignals(True)
        self.unstaged_list.clear()
        for fc in unstaged_filtered:
            code = "U" if fc.is_conflicted else ("?" if fc.is_untracked else fc.worktree_status)
            _fg, _bg, desc = badges.get(code, (default_fg, "#333333", code))
            it = QListWidgetItem(fc.display_path)
            it.setData(Qt.UserRole, fc)
            it.setData(ROLE_FILE_STATUS, code)
            it.setData(ROLE_FILE_PATH, fc.display_path)
            it.setToolTip(f"未暂存 ({desc}): {fc.display_path}\n双击暂存该文件")
            self.unstaged_list.addItem(it)
        self.unstaged_list.blockSignals(False)

        # 3. 保持当前选中文件的 Diff 联动刷新（若该文件仍在对应区则继续显示最新 Diff，否则自动回退）
        if self._active_diff_target:
            t_path, t_staged, _ = self._active_diff_target
            target_list = self.staged_list if t_staged else self.unstaged_list
            reselected = False
            for i in range(target_list.count()):
                it = target_list.item(i)
                fc: FileChange = it.data(Qt.UserRole)
                if fc.path == t_path:
                    target_list.setCurrentItem(it)
                    self._request_diff(fc, staged=t_staged, full_diff=False)
                    reselected = True
                    break
            if not reselected:
                self._auto_select_first_available()
        else:
            self._auto_select_first_available()

    def _auto_select_first_available(self) -> None:
        if self.unstaged_list.count() > 0:
            self.unstaged_list.setCurrentRow(0)
            fc: FileChange = self.unstaged_list.item(0).data(Qt.UserRole)
            self._active_diff_target = (fc.path, False, fc.is_untracked)
            self._request_diff(fc, staged=False, full_diff=False)
        elif self.staged_list.count() > 0:
            self.staged_list.setCurrentRow(0)
            fc: FileChange = self.staged_list.item(0).data(Qt.UserRole)
            self._active_diff_target = (fc.path, True, False)
            self._request_diff(fc, staged=True, full_diff=False)
        else:
            self._active_diff_target = None
            self.diff_viewer.clear_diff("工作区干净，没有未提交的更改")

    def _request_diff(self, fc: FileChange, staged: bool, full_diff: bool) -> None:
        self._active_diff_target = (fc.path, staged, fc.is_untracked)
        self.file_diff_requested.emit(fc.path, staged, fc.is_untracked, full_diff)

    # ------------------------------------------------------------------
    # 交互动作
    # ------------------------------------------------------------------

    def _on_staged_item_clicked(self, item: QListWidgetItem) -> None:
        self.unstaged_list.clearSelection()
        fc: FileChange = item.data(Qt.UserRole)
        self._request_diff(fc, staged=True, full_diff=False)

    def _on_staged_item_double_clicked(self, item: QListWidgetItem) -> None:
        fc: FileChange = item.data(Qt.UserRole)
        self.unstage_files_requested.emit([fc.path])

    def _on_unstaged_item_clicked(self, item: QListWidgetItem) -> None:
        self.staged_list.clearSelection()
        fc: FileChange = item.data(Qt.UserRole)
        self._request_diff(fc, staged=False, full_diff=False)

    def _on_unstaged_item_double_clicked(self, item: QListWidgetItem) -> None:
        fc: FileChange = item.data(Qt.UserRole)
        self.stage_files_requested.emit([fc.path])

    def _stage_selected(self) -> None:
        items = self.unstaged_list.selectedItems()
        paths = [it.data(Qt.UserRole).path for it in items]
        if paths:
            self.stage_files_requested.emit(paths)

    def _stage_all_non_deleted(self) -> None:
        paths = []
        for i in range(self.unstaged_list.count()):
            fc: FileChange = self.unstaged_list.item(i).data(Qt.UserRole)
            if fc.worktree_status != "D":
                paths.append(fc.path)
        if paths:
            self.stage_files_requested.emit(paths)

    def _unstage_selected(self) -> None:
        items = self.staged_list.selectedItems()
        paths = [it.data(Qt.UserRole).path for it in items]
        if paths:
            self.unstage_files_requested.emit(paths)

    def _unstage_all(self) -> None:
        paths = [f.path for f in self._staged_all]
        if paths:
            self.unstage_files_requested.emit(paths)

    def _discard_selected(self) -> None:
        items = self.unstaged_list.selectedItems()
        if not items:
            return
        changes: List[FileChange] = [it.data(Qt.UserRole) for it in items]
        preview = "\n".join(f"• {c.display_path}" for c in changes[:12])
        if len(changes) > 12:
            preview += f"\n... 等共 {len(changes)} 个文件"
        if ask_confirm(
            self,
            "丢弃工作区更改",
            f"确定要永久丢弃选中的 {len(changes)} 个文件更改吗？",
            body="已跟踪文件将还原为上次提交内容，未跟踪文件将被直接删除，此操作不可撤销。",
            detail_text=preview,
            kind="danger",
            confirm_text="确认丢弃",
            danger=True,
        ):
            self.discard_files_requested.emit(changes)

    def _on_hunk_action(self, action: str, header_bytes: bytes, hunk_obj: object) -> None:
        if action == "discard":
            if not ask_confirm(
                self,
                "丢弃代码块",
                "确定要在工作区丢弃这一个代码块（Hunk）的修改吗？",
                body="丢弃后该处修改将不可恢复。",
                kind="danger",
                confirm_text="确认丢弃",
                danger=True,
            ):
                return
        self.hunk_action_requested.emit(action, header_bytes, hunk_obj)

    def _on_load_full_diff(self) -> None:
        if not self._active_diff_target:
            return
        path, staged, is_untracked = self._active_diff_target
        self.file_diff_requested.emit(path, staged, is_untracked, True)

    def _on_staged_context_menu(self, pos) -> None:
        items = self.staged_list.selectedItems()
        if not items:
            it = self.staged_list.itemAt(pos)
            if not it:
                return
            it.setSelected(True)
            items = [it]

        fcs: List[FileChange] = [i.data(Qt.UserRole) for i in items]
        menu = QMenu(self)
        act_unstage = menu.addAction(f"取消暂存 ({len(fcs)})")
        menu.addSeparator()
        act_copy = menu.addAction("复制相对路径")
        act_reveal = menu.addAction("在资源管理器中定位")
        act_reveal.setEnabled(len(fcs) == 1)

        chosen = menu.exec(self.staged_list.viewport().mapToGlobal(pos))
        if chosen == act_unstage:
            self.unstage_files_requested.emit([f.path for f in fcs])
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText("\n".join(f.path for f in fcs))
        elif chosen == act_reveal:
            self.reveal_in_explorer_requested.emit(fcs[0].path)

    def _on_unstaged_context_menu(self, pos) -> None:
        items = self.unstaged_list.selectedItems()
        if not items:
            it = self.unstaged_list.itemAt(pos)
            if not it:
                return
            it.setSelected(True)
            items = [it]

        fcs: List[FileChange] = [i.data(Qt.UserRole) for i in items]
        menu = QMenu(self)

        # 若选中的是单条冲突文件 [U]，优先提供一键冲突解决菜单
        act_rst_head = act_ours = act_theirs = act_resolved = None
        if len(fcs) == 1 and fcs[0].is_conflicted:
            act_rst_head = menu.addAction("⚡ 冲突处理：重置为当前分支 HEAD 状态（清除冲突索引）")
            act_ours = menu.addAction("⚡ 冲突处理：保留当前分支版本 (Ours)")
            act_theirs = menu.addAction("⚡ 冲突处理：采用传入/贮藏版本 (Theirs)")
            act_resolved = menu.addAction("⚡ 冲突处理：标记当前工作区文件为已解决 (git add)")
            menu.addSeparator()

        act_stage = menu.addAction(f"暂存选中文件 ({len(fcs)})")
        act_discard = menu.addAction(f"丢弃更改 ({len(fcs)})...")
        menu.addSeparator()
        act_copy = menu.addAction("复制相对路径")
        act_reveal = menu.addAction("在资源管理器中定位")
        act_reveal.setEnabled(len(fcs) == 1)

        chosen = menu.exec(self.unstaged_list.viewport().mapToGlobal(pos))
        if not chosen:
            return
        if chosen == act_rst_head:
            self.resolve_conflict_requested.emit(fcs[0].path, "reset_head")
        elif chosen == act_ours:
            self.resolve_conflict_requested.emit(fcs[0].path, "ours")
        elif chosen == act_theirs:
            self.resolve_conflict_requested.emit(fcs[0].path, "theirs")
        elif chosen == act_resolved:
            self.resolve_conflict_requested.emit(fcs[0].path, "mark_resolved")
        elif chosen == act_stage:
            self.stage_files_requested.emit([f.path for f in fcs])
        elif chosen == act_discard:
            self._discard_selected()
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText("\n".join(f.path for f in fcs))
        elif chosen == act_reveal:
            self.reveal_in_explorer_requested.emit(fcs[0].path)

    def _on_history_msg_picked(self, index: int) -> None:
        if index <= 0:
            return
        full_msg = self.history_combo.itemData(index)
        if full_msg:
            self.commit_edit.setPlainText(full_msg)
        self.history_combo.setCurrentIndex(0)

    def _on_amend_toggled(self, checked: bool) -> None:
        if checked:
            self.amend_toggled_for_last_msg.emit()
        self._update_commit_btn_state()

    def _on_abort_merge_clicked(self) -> None:
        if ask_confirm(
            self,
            "中止合并",
            "确定要中止本次分支合并（git merge --abort）吗？",
            body="工作区与暂存区将无损回退到开始合并前的状态。",
            kind="danger",
            confirm_text="中止合并",
            danger=True,
        ):
            self.merge_abort_requested.emit()

    def _update_commit_btn_state(self) -> None:
        has_msg = bool(self.commit_edit.toPlainText().strip())
        has_conflicts = any(f.is_conflicted for f in self._unstaged_all)
        can_commit = (
            has_msg
            and (not has_conflicts)
            and (len(self._staged_all) > 0 or self.amend_chk.isChecked() or self._is_merging)
        )
        self.btn_commit.setEnabled(can_commit)
        self.btn_commit_push.setEnabled(can_commit)

    def _trigger_commit(self, push_after: bool) -> None:
        msg = self.commit_edit.toPlainText().strip()
        amend = self.amend_chk.isChecked()
        if not msg:
            return
        if any(f.is_conflicted for f in self._unstaged_all):
            show_info(self, "存在未解决冲突", "当前仍有未解决的冲突文件", "请先处理所有标红的 [U] 冲突文件并标记解决后再提交。", kind="warning")
            return
        if not self._staged_all and not amend and not self._is_merging:
            show_info(self, "没有已暂存文件", "暂存区为空，无法提交", "请先在上方暂存需要提交的文件或代码块。", kind="info")
            return
        self.commit_requested.emit(msg, amend, push_after)
