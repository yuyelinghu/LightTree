"""贮藏（Stash）详情预览与选择性恢复面板.

解决贮藏过多（全是 WIP on ...）分不清内容的问题：
- 单击左侧任意 stash@{n} 即可在主视图查看其备注、创建时间、所属分支及完整变更文件列表（含 -u 未跟踪新文件）；
- 单击文件即可在右侧查看具体 Diff 内容；
- 支持整条应用（Apply）、整条弹出（Pop）、删除（Drop），以及「仅提取选中文件到工作区」（绕开无关文件冲突）。
"""

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..icons import build_toolbar_icons
from ..models import DiffResult, StashEntry
from ..theme import get_theme
from .confirm_dialog import ask_confirm, show_info
from .diff_viewer import DiffViewer
from .file_item_delegate import FileListItemDelegate, ROLE_FILE_PATH, ROLE_FILE_STATUS


class StashPanel(QWidget):
    """查看单条 Stash 内的全部文件与 Diff，并执行整条或单文件恢复."""

    stash_file_clicked = Signal(str, str, str, bool)  # (stash_ref, file_path, status_code, full_diff)
    stash_action_requested = Signal(str, str)         # (action: 'apply'|'pop'|'drop', stash_ref)
    extract_files_requested = Signal(str, list)       # (stash_ref, List[Tuple[status, path]])

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._current_entry: Optional[StashEntry] = None
        self._active_file: Optional[Tuple[str, str]] = None  # (status_code, path)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- 顶部 Stash 信息与操作栏 ----------------
        self.top_bar = QWidget(self)
        tb_layout = QHBoxLayout(self.top_bar)
        tb_layout.setContentsMargins(12, 8, 12, 8)
        tb_layout.setSpacing(8)

        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(22, 22)
        self.lbl_icon.setAlignment(Qt.AlignCenter)
        tb_layout.addWidget(self.lbl_icon)

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self.lbl_title = QLabel("未选择贮藏")
        self.lbl_title.setMinimumWidth(0)
        self.lbl_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        info_col.addWidget(self.lbl_title)

        self.lbl_sub = QLabel("")
        self.lbl_sub.setMinimumWidth(0)
        self.lbl_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        info_col.addWidget(self.lbl_sub)
        tb_layout.addLayout(info_col, 1)

        self.btn_extract_sel = QPushButton("提取选中文件到工作区")
        self.btn_extract_sel.setToolTip(
            "仅将下方选中的文件覆盖提取到当前工作区（不改动其他文件，适合在 Pull 冲突或只想找回部分文件时使用）"
        )
        self.btn_extract_sel.clicked.connect(self._on_extract_selected)
        tb_layout.addWidget(self.btn_extract_sel)

        self.btn_apply = QPushButton("应用此贮藏 (保留记录)")
        self.btn_apply.setObjectName("PrimaryButton")
        self.btn_apply.clicked.connect(lambda: self._emit_action("apply"))
        tb_layout.addWidget(self.btn_apply)

        self.btn_pop = QPushButton("弹出此贮藏 (Pop)")
        self.btn_pop.clicked.connect(lambda: self._emit_action("pop"))
        tb_layout.addWidget(self.btn_pop)

        self.btn_drop = QPushButton("删除此贮藏")
        self.btn_drop.setObjectName("DangerButton")
        self.btn_drop.clicked.connect(lambda: self._emit_action("drop"))
        tb_layout.addWidget(self.btn_drop)

        root.addWidget(self.top_bar)

        # ---------------- 左右分栏：文件列表 + DiffViewer ----------------
        h_split = QSplitter(Qt.Horizontal, self)

        left_box = QWidget(self)
        l_layout = QVBoxLayout(left_box)
        l_layout.setContentsMargins(6, 6, 4, 6)
        l_layout.setSpacing(4)

        f_hdr = QHBoxLayout()
        f_hdr.setSpacing(6)
        self.lbl_files_hdr = QLabel("贮藏包含的文件")
        self.lbl_files_hdr.setObjectName("SectionTitle")
        f_hdr.addWidget(self.lbl_files_hdr)
        self.files_count_pill = QLabel("0")
        self.files_count_pill.setAlignment(Qt.AlignCenter)
        f_hdr.addWidget(self.files_count_pill)
        f_hdr.addStretch(1)
        l_layout.addLayout(f_hdr)

        self.files_list = QListWidget(self)
        self.files_list.setMouseTracking(True)
        self.files_list.setItemDelegate(FileListItemDelegate(self.files_list))
        self.files_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.files_list.setToolTip("单击预览文件更改；可多选后点击上方「提取选中文件到工作区」")
        self.files_list.currentItemChanged.connect(self._on_current_file_changed)
        self.files_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.files_list.customContextMenuRequested.connect(self._on_file_context_menu)
        l_layout.addWidget(self.files_list, 1)

        h_split.addWidget(left_box)

        self.diff_viewer = DiffViewer(self)
        self.diff_viewer.load_full_diff_requested.connect(self._on_load_full_diff)
        h_split.addWidget(self.diff_viewer)

        h_split.setStretchFactor(0, 3)
        h_split.setStretchFactor(1, 7)
        root.addWidget(h_split, 1)

        self.apply_theme()

    def apply_theme(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        icons = build_toolbar_icons(th["name"])
        self.lbl_icon.setPixmap(icons["stash"].pixmap(20, 20))
        self.top_bar.setStyleSheet(
            f"QWidget {{ background-color: {th['surface_bar']}; border-bottom: 1px solid {th['border_bar']}; }}"
        )
        self.lbl_icon.setStyleSheet("background: transparent; border: none;")
        self.lbl_title.setStyleSheet(f"color: {th['text_strong']}; font-weight: bold; font-size: 14px; background: transparent; border: none;")
        self.lbl_sub.setStyleSheet(f"color: {th['text_muted']}; font-size: 12px; background: transparent; border: none;")
        p_fg = "#57606A" if is_light else "#9DA5B4"
        p_bg = "#EAEFF4" if is_light else "#2A2E36"
        p_bd = "#D0D7DE" if is_light else "#3B404C"
        self.files_count_pill.setStyleSheet(
            f"QLabel {{ background:{p_bg}; color:{p_fg}; border:1px solid {p_bd}; border-radius:9px; "
            f"padding:0px 7px; font-size:11px; font-weight:bold; }}"
        )
        self.files_list.viewport().update()
        self.diff_viewer.apply_theme()

    def set_stash_entry(self, entry: StashEntry, files: List[Tuple[str, str]]) -> None:
        self._current_entry = entry
        self._active_file = None

        branch_txt = f"分支: {entry.branch}   |   " if entry.branch else ""
        self.lbl_title.setText(f"{entry.ref}  —  {entry.message}")
        self.lbl_sub.setText(f"{branch_txt}贮藏时间: {entry.date_str}   |   共 {len(files)} 个文件")
        self.files_count_pill.setText(str(len(files)))

        self.files_list.blockSignals(True)
        self.files_list.clear()
        th = get_theme()
        badges = th["status_badges"]
        for st, path in files:
            _fg, _bg, desc = badges.get(st, (th["text_primary"], "#333333", st))
            tag = "新文件 ?" if st == "?" else f"{desc} {st}"
            it = QListWidgetItem(path)
            it.setData(Qt.UserRole, (st, path))
            it.setData(ROLE_FILE_STATUS, st)
            it.setData(ROLE_FILE_PATH, path)
            it.setToolTip(f"{tag}: {path}")
            self.files_list.addItem(it)
        self.files_list.blockSignals(False)

        if self.files_list.count() > 0:
            self.files_list.setCurrentRow(0)
        else:
            self.diff_viewer.clear_diff("该贮藏条目内没有检测到文件差异")

    def set_file_diff(self, stash_ref: str, diff: DiffResult) -> None:
        if not self._current_entry or self._current_entry.ref != stash_ref:
            return
        self.diff_viewer.set_diff(diff, mode="readonly")

    def _on_current_file_changed(self, current: Optional[QListWidgetItem], _prev: Optional[QListWidgetItem]) -> None:
        if not current or not self._current_entry:
            return
        st, path = current.data(Qt.UserRole)
        self._active_file = (st, path)
        self.diff_viewer.clear_diff("正在读取贮藏文件内容...")
        self.stash_file_clicked.emit(self._current_entry.ref, path, st, False)

    def _on_load_full_diff(self) -> None:
        if self._current_entry and self._active_file:
            st, path = self._active_file
            self.stash_file_clicked.emit(self._current_entry.ref, path, st, True)

    def _emit_action(self, action: str) -> None:
        if self._current_entry:
            self.stash_action_requested.emit(action, self._current_entry.ref)

    def _on_extract_selected(self) -> None:
        if not self._current_entry:
            return
        items = self.files_list.selectedItems()
        if not items:
            show_info(self, "未选择文件", "请先选择要提取的文件", "请在左侧列表中选中一个或多个文件后再点击提取。", kind="info")
            return
        pairs: List[Tuple[str, str]] = [it.data(Qt.UserRole) for it in items]
        preview = "\n".join(f"• {p}" for _, p in pairs[:12])
        if len(pairs) > 12:
            preview += f"\n... 等共 {len(pairs)} 个文件"
        if ask_confirm(
            self,
            "提取贮藏文件",
            f"确定从 {self._current_entry.ref} 提取 {len(pairs)} 个文件到工作区吗？",
            body="将覆盖工作区对应路径的现有文件，贮藏记录本身会安全保留。",
            detail_text=preview,
            kind="question",
            confirm_text="确认提取",
        ):
            self.extract_files_requested.emit(self._current_entry.ref, pairs)

    def _on_file_context_menu(self, pos) -> None:
        items = self.files_list.selectedItems()
        if not items:
            it = self.files_list.itemAt(pos)
            if not it:
                return
            it.setSelected(True)
            items = [it]

        pairs: List[Tuple[str, str]] = [i.data(Qt.UserRole) for i in items]
        menu = QMenu(self)
        act_extract = menu.addAction(f"仅提取选中文件到工作区 ({len(pairs)})...")
        menu.addSeparator()
        act_copy = menu.addAction("复制文件相对路径")

        chosen = menu.exec(self.files_list.viewport().mapToGlobal(pos))
        if chosen == act_extract:
            self._on_extract_selected()
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText("\n".join(p for _, p in pairs))
