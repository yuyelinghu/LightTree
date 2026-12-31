"""提交历史与分支拓扑详情面板（Sourcetree Log/History 视图）."""

from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..models import CommitDetail, CommitNode, DiffResult
from ..theme import get_theme
from .commit_graph import CommitGraphView
from .diff_viewer import DiffViewer
from .file_item_delegate import FileListItemDelegate, ROLE_FILE_PATH, ROLE_FILE_STATUS


class HistoryPanel(QWidget):
    """上半部为虚拟化分支拓扑提交列表，下半部左侧为提交元信息+变更文件，右侧为该文件 Diff."""

    filter_changed = Signal(bool, str, int)      # (all_branches, search_query, max_count)
    commit_clicked = Signal(str)                 # commit_oid
    commit_file_clicked = Signal(str, str)       # (commit_oid, file_path)
    create_branch_at_commit = Signal(str)        # commit_oid
    checkout_commit_requested = Signal(str)      # commit_oid
    merge_commit_requested = Signal(str)         # commit_oid

    def __init__(self, initial_max_count: int = 500, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._max_count = initial_max_count
        self._current_commit_oid: str = ""
        self._current_file_path: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- 顶部过滤搜索栏 ----------------
        self.filter_bar = QWidget(self)
        fb_layout = QHBoxLayout(self.filter_bar)
        fb_layout.setContentsMargins(8, 5, 8, 5)
        fb_layout.setSpacing(8)

        self.all_branches_chk = QCheckBox("显示所有分支与标签")
        self.all_branches_chk.setChecked(False)
        self.all_branches_chk.setToolTip("默认仅加载当前分支及上游关联分支（大仓库更快）；勾选后加载本地与远端全部分支拓扑")
        self.all_branches_chk.toggled.connect(self._emit_filter)
        fb_layout.addWidget(self.all_branches_chk)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索提交说明（按回车过滤，清空后回车恢复）...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self._emit_filter)
        fb_layout.addWidget(self.search_edit, 1)

        self.count_label = QLabel("0 条提交")
        fb_layout.addWidget(self.count_label)

        self.more_btn = QPushButton("加载更多 (+500)")
        self.more_btn.clicked.connect(self._on_load_more)
        fb_layout.addWidget(self.more_btn)

        root.addWidget(self.filter_bar)

        # ---------------- 主上下分栏 ----------------
        v_split = QSplitter(Qt.Vertical, self)

        self.graph_view = CommitGraphView(self)
        self.graph_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.graph_view.customContextMenuRequested.connect(self._on_commit_context_menu)
        self.graph_view.commit_selected.connect(self._on_commit_selected)
        v_split.addWidget(self.graph_view)

        # 下半部左右分栏：左侧（提交详情 + 文件清单），右侧（DiffViewer）
        h_split = QSplitter(Qt.Horizontal, self)

        left_detail = QWidget(self)
        ld_layout = QVBoxLayout(left_detail)
        ld_layout.setContentsMargins(4, 4, 4, 4)
        ld_layout.setSpacing(4)

        self.meta_box = QPlainTextEdit(self)
        self.meta_box.setReadOnly(True)
        self.meta_box.setMaximumHeight(115)
        self.meta_box.setPlaceholderText("选择上方提交查看详细说明...")
        ld_layout.addWidget(self.meta_box)

        files_hdr_row = QHBoxLayout()
        files_hdr_row.setSpacing(6)
        self.files_header = QLabel("变更文件")
        self.files_header.setObjectName("SectionTitle")
        files_hdr_row.addWidget(self.files_header)
        self.files_count_pill = QLabel("0")
        self.files_count_pill.setAlignment(Qt.AlignCenter)
        files_hdr_row.addWidget(self.files_count_pill)
        files_hdr_row.addStretch(1)
        ld_layout.addLayout(files_hdr_row)

        self.files_list = QListWidget(self)
        self.files_list.setMouseTracking(True)
        self.files_list.setItemDelegate(FileListItemDelegate(self.files_list))
        self.files_list.currentItemChanged.connect(self._on_file_item_changed)
        self.files_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.files_list.customContextMenuRequested.connect(self._on_file_context_menu)
        ld_layout.addWidget(self.files_list, 1)

        h_split.addWidget(left_detail)

        self.diff_viewer = DiffViewer(self)
        self.diff_viewer.load_full_diff_requested.connect(self._on_reload_full_diff)
        h_split.addWidget(self.diff_viewer)
        h_split.setStretchFactor(0, 3)
        h_split.setStretchFactor(1, 7)

        v_split.addWidget(h_split)
        v_split.setStretchFactor(0, 5)
        v_split.setStretchFactor(1, 5)
        root.addWidget(v_split, 1)

        self.apply_theme()

    def apply_theme(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        self.filter_bar.setStyleSheet(
            f"QWidget {{ background-color: {th['surface_bar']}; border-bottom: 1px solid {th['border_bar']}; }}"
            "QCheckBox { background: transparent; border: none; }"
        )
        p_fg = "#57606A" if is_light else "#9DA5B4"
        p_bg = "#EAEFF4" if is_light else "#2A2E36"
        p_bd = "#D0D7DE" if is_light else "#3B404C"
        pill_qss = (
            f"QLabel {{ background:{p_bg}; color:{p_fg}; border:1px solid {p_bd}; border-radius:9px; "
            f"padding:1px 8px; font-size:11px; font-weight:bold; }}"
        )
        self.count_label.setStyleSheet(pill_qss)
        self.files_count_pill.setStyleSheet(pill_qss)
        self.graph_view.viewport().update()
        self.files_list.viewport().update()
        self.diff_viewer.apply_theme()

    # ------------------------------------------------------------------
    # 数据填充接口
    # ------------------------------------------------------------------

    def current_filter_params(self):
        return (
            self.all_branches_chk.isChecked(),
            self.search_edit.text().strip(),
            self._max_count,
        )

    def set_commits(self, commits: List[CommitNode]) -> None:
        self.count_label.setText(f"已加载 {len(commits)} 条")
        self.graph_view.set_commits(commits)
        if not commits:
            self.meta_box.setPlainText("")
            self.files_count_pill.setText("0")
            self.files_list.clear()
            self.diff_viewer.clear_diff("当前筛选条件下没有提交记录")

    def jump_to_ref(self, ref_name: str) -> None:
        self.graph_view.jump_to_ref(ref_name)

    def set_commit_detail(self, detail: CommitDetail) -> None:
        if detail.oid != self._current_commit_oid:
            return
        parents_s = ", ".join(p[:8] for p in detail.parents) or "(根提交)"
        meta_txt = (
            f"提交: {detail.oid}\n"
            f"作者: {detail.author_name} <{detail.author_email}>    时间: {detail.date_str}    父节点: {parents_s}\n"
            f"────────────────────────────────────────\n"
            f"{detail.full_message}"
        )
        self.meta_box.setPlainText(meta_txt)
        self.files_count_pill.setText(str(len(detail.files)))

        self.files_list.blockSignals(True)
        self.files_list.clear()
        badges = get_theme()["status_badges"]
        default_fg = get_theme()["text_primary"]
        for st, path in detail.files:
            _fg, _bg, desc = badges.get(st, (default_fg, "#333333", st))
            it = QListWidgetItem(path)
            it.setData(Qt.UserRole, path)
            it.setData(ROLE_FILE_STATUS, st)
            it.setData(ROLE_FILE_PATH, path)
            it.setToolTip(f"{desc}: {path}")
            self.files_list.addItem(it)
        self.files_list.blockSignals(False)

        if self.files_list.count() > 0:
            self.files_list.setCurrentRow(0)
        else:
            self.diff_viewer.clear_diff("该次提交无文件变更（例如空 Merge 提交）")

    def set_file_diff(self, commit_oid: str, diff: DiffResult) -> None:
        if commit_oid != self._current_commit_oid:
            return
        self.diff_viewer.set_diff(diff, mode="readonly")

    def release_inactive_cache(self) -> None:
        """当窗口长期最小化且处于非历史页时，释放提交节点与大 Diff HTML 缓存."""
        self._current_commit_oid = ""
        self._current_file_path = ""
        self.count_label.setText("0 条提交")
        self.graph_view.set_commits([])
        self.meta_box.clear()
        self.files_count_pill.setText("0")
        self.files_list.clear()
        self.diff_viewer.clear_diff("切换到历史视图后自动加载")

    # ------------------------------------------------------------------
    # 交互回调
    # ------------------------------------------------------------------

    def _emit_filter(self) -> None:
        self.filter_changed.emit(*self.current_filter_params())

    def _on_load_more(self) -> None:
        self._max_count += 500
        self._emit_filter()

    def _on_commit_selected(self, commit: CommitNode) -> None:
        self._current_commit_oid = commit.oid
        self._current_file_path = ""
        self.diff_viewer.clear_diff("正在读取提交变更...")
        self.commit_clicked.emit(commit.oid)

    def _on_file_item_changed(self, current: Optional[QListWidgetItem], _prev: Optional[QListWidgetItem]) -> None:
        if not current or not self._current_commit_oid:
            return
        path = current.data(Qt.UserRole)
        self._current_file_path = path
        self.commit_file_clicked.emit(self._current_commit_oid, path)

    def _on_reload_full_diff(self) -> None:
        if self._current_commit_oid and self._current_file_path:
            # 用特殊标记请求不截断加载
            self.commit_file_clicked.emit(self._current_commit_oid, f"__FULL__:{self._current_file_path}")

    def _on_commit_context_menu(self, pos) -> None:
        idx = self.graph_view.indexAt(pos)
        if not idx.isValid():
            return
        commit = self.graph_view.model_obj.get_commit(idx.row())
        if not commit:
            return

        menu = QMenu(self)
        act_copy_sha = menu.addAction(f"复制完整哈希 ({commit.short_oid}...)")
        act_copy_msg = menu.addAction("复制提交标题")
        menu.addSeparator()
        act_merge = menu.addAction(f"🔀 合并此提交 ({commit.short_oid}) 到当前分支...")
        act_branch = menu.addAction("在此提交上新建分支...")
        act_checkout = menu.addAction("检出此提交 (游离 HEAD)...")

        chosen = menu.exec(self.graph_view.viewport().mapToGlobal(pos))
        if chosen == act_copy_sha:
            QGuiApplication.clipboard().setText(commit.oid)
        elif chosen == act_copy_msg:
            QGuiApplication.clipboard().setText(commit.subject)
        elif chosen == act_merge:
            self.merge_commit_requested.emit(commit.oid)
        elif chosen == act_branch:
            self.create_branch_at_commit.emit(commit.oid)
        elif chosen == act_checkout:
            self.checkout_commit_requested.emit(commit.oid)

    def _on_file_context_menu(self, pos) -> None:
        it = self.files_list.itemAt(pos)
        if not it:
            return
        path = it.data(Qt.UserRole)
        menu = QMenu(self)
        act_copy = menu.addAction("复制文件相对路径")
        chosen = menu.exec(self.files_list.viewport().mapToGlobal(pos))
        if chosen == act_copy:
            QGuiApplication.clipboard().setText(path)
