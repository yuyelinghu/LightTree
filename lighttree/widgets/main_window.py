"""LightTree 主窗口：统筹多仓库切换、顶部远端/分支工具栏、异步 Git 刷新与错误处理."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import gc
import os
import subprocess
import time
from typing import List, Optional

from PySide6.QtCore import QEvent, QSize, QTimer, Qt
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QToolBar,
    QWidget,
)

from ..git_client import GitClient
from ..icons import build_toolbar_icons
from ..models import BranchInfo, RepoStatus
from ..settings import AppConfig
from ..theme import get_app_stylesheet, get_theme_name, set_theme
from ..worker import AsyncTaskManager
from .batch_dialog import BatchItemResult, BatchResultDialog
from .branch_cleanup_dialog import (
    BranchCleanupDialog,
    BranchCleanupPlan,
    resolve_matching_remote_ref,
)
from .confirm_dialog import ModernDialog, ask_choice, ask_confirm, show_info
from .history_panel import HistoryPanel
from .merge_dialog import MergeBranchDialog
from .remote_dialog import RemoteManagerDialog
from .repo_sidebar import RepoSidebar
from .stash_panel import StashPanel
from .toast_banner import CommandLogDialog, GitErrorDialog, ToastBanner, summarize_git_output
from .workspace_panel import WorkspacePanel


class MainWindow(QMainWindow):
    """LightTree 主应用窗口."""

    def __init__(self, initial_repo: Optional[str] = None):
        super().__init__()
        self.cfg = AppConfig.load()
        set_theme(self.cfg.theme)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_app_stylesheet(self.cfg.theme))
        self.git = GitClient()
        self.tasks = AsyncTaskManager(self)

        self._current_status: Optional[RepoStatus] = None
        self._local_branches: List[BranchInfo] = []
        self._remote_branches: List[BranchInfo] = []
        self._last_auto_refresh_ts: float = 0.0
        self._is_busy: bool = False
        self._log_dirty: bool = True
        self._selected_history_ref: str = ""

        self.setWindowTitle("LightTree — 轻量级 Git 客户端")
        self._build_toolbar()
        self._build_central_ui()
        self._build_statusbar()
        self._apply_safe_window_geometry()

        self.cmd_log_dialog = CommandLogDialog(self)
        self.toast = ToastBanner(self)
        self.toast.view_detail_requested.connect(self._show_command_log)

        self.tasks.busy_changed.connect(self._on_busy_changed)

        # 最小化后台闲置 90 秒后自动释放隐藏面板的大 Diff/历史 DOM 缓存并触发 GC
        self._idle_gc_timer = QTimer(self)
        self._idle_gc_timer.setSingleShot(True)
        self._idle_gc_timer.timeout.connect(self._on_minimized_idle_trim)

        # 首次启动自动探测常用仓库（如传入目录或 F:\MiniGame_universe\Source 及其子仓库）
        self._bootstrap_initial_repos(initial_repo)

    # ------------------------------------------------------------------
    # UI 组装
    # ------------------------------------------------------------------

    def _build_toolbar(self) -> None:
        tb = QToolBar("主工具栏", self)
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(22, 22))
        self.addToolBar(Qt.TopToolBarArea, tb)

        self.act_refresh = QAction("刷新", self)
        self.act_refresh.setToolTip("刷新当前仓库状态与分支 (F5)")
        self.act_refresh.setShortcut(QKeySequence("F5"))
        self.act_refresh.triggered.connect(self.refresh_active_repo)
        tb.addAction(self.act_refresh)

        tb.addSeparator()

        self.act_view_ws = QAction("工作区", self)
        self.act_view_ws.setCheckable(True)
        self.act_view_ws.setChecked(True)
        self.act_view_ws.setToolTip("切换到工作区未提交更改 (Ctrl+1)")
        self.act_view_ws.setShortcut(QKeySequence("Ctrl+1"))
        self.act_view_ws.triggered.connect(lambda: self.switch_center_view("workspace"))
        tb.addAction(self.act_view_ws)

        self.act_view_hist = QAction("历史", self)
        self.act_view_hist.setCheckable(True)
        self.act_view_hist.setToolTip("切换到提交历史与分支拓扑图 (Ctrl+2)")
        self.act_view_hist.setShortcut(QKeySequence("Ctrl+2"))
        self.act_view_hist.triggered.connect(lambda: self.switch_center_view("history"))
        tb.addAction(self.act_view_hist)

        tb.addSeparator()

        self.act_pull = QAction("Pull", self)
        self.act_pull.setToolTip("从远端拉取最新更新 (git pull)")
        self.act_pull.triggered.connect(self._on_pull)
        tb.addAction(self.act_pull)

        self.act_push = QAction("Push", self)
        self.act_push.setToolTip("推送本地提交到远端 (git push)")
        self.act_push.triggered.connect(self._on_push)
        tb.addAction(self.act_push)

        self.act_fetch = QAction("Fetch", self)
        self.act_fetch.setToolTip("获取远端最新分支引用状态 (git fetch --all --prune)")
        self.act_fetch.triggered.connect(self._on_fetch)
        tb.addAction(self.act_fetch)

        self.act_remote = QAction("远端", self)
        self.act_remote.setToolTip("管理远端仓库配置（查看/增删改 URL、在浏览器打开 GitLab/GitHub 网页与发起 MR）")
        self.act_remote.triggered.connect(self._on_manage_remotes)
        tb.addAction(self.act_remote)

        tb.addSeparator()

        self.act_new_branch = QAction("分支", self)
        self.act_new_branch.setToolTip("基于当前 HEAD 新建并切换本地分支")
        self.act_new_branch.triggered.connect(lambda: self._on_create_branch(""))
        tb.addAction(self.act_new_branch)

        self.act_cleanup_branches = QAction("清理分支", self)
        self.act_cleanup_branches.setToolTip("快捷批量清理本地不用分支（可按全局或单行选择是否同步删除远端分支）")
        self.act_cleanup_branches.triggered.connect(self._on_cleanup_branches)
        tb.addAction(self.act_cleanup_branches)

        self.act_merge = QAction("合并", self)
        self.act_merge.setToolTip("选择本地或远端分支合并到当前分支 (Merge)")
        self.act_merge.triggered.connect(lambda: self._on_open_merge_dialog(""))
        tb.addAction(self.act_merge)

        self.act_stash = QAction("贮藏", self)
        self.act_stash.setToolTip("贮藏当前工作区更改 (git stash push)")
        self.act_stash.triggered.connect(self._on_stash_push)
        tb.addAction(self.act_stash)

        # 弹性空白占位，将辅助工具推向工具栏右侧，形成呼吸感与清晰分区
        spacer = QWidget(tb)
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        spacer.setStyleSheet("background: transparent;")
        tb.addWidget(spacer)

        self.act_uall = QAction("-uall", self)
        self.act_uall.setCheckable(True)
        self.act_uall.setChecked(self.cfg.show_all_untracked)
        self.act_uall.setToolTip("展开未跟踪目录 (-uall)：关闭时按目录聚合（超大仓库极速）；开启后列出未跟踪文件夹内的每个文件")
        self.act_uall.toggled.connect(self._on_toggle_uall)
        tb.addAction(self.act_uall)

        tb.addSeparator()

        self.act_terminal = QAction("终端", self)
        self.act_terminal.setToolTip("在当前仓库目录打开 PowerShell 终端")
        self.act_terminal.triggered.connect(lambda: self._open_terminal(self.cfg.active_repo))
        tb.addAction(self.act_terminal)

        self.act_explorer = QAction("目录", self)
        self.act_explorer.setToolTip("在资源管理器中打开当前仓库目录")
        self.act_explorer.triggered.connect(lambda: self._open_explorer(self.cfg.active_repo))
        tb.addAction(self.act_explorer)

        self.act_cmd_log = QAction("日志", self)
        self.act_cmd_log.setToolTip("查看近期 Pull / Push / Fetch / Merge / Commit 等操作的详细 Git 输出")
        self.act_cmd_log.triggered.connect(self._show_command_log)
        tb.addAction(self.act_cmd_log)

        tb.addSeparator()

        self.act_theme = QAction("", self)
        self.act_theme.setToolTip("一键切换浅色/深色主题（立即生效并自动记住）")
        self.act_theme.triggered.connect(self._on_toggle_theme)
        tb.addAction(self.act_theme)

        self._apply_toolbar_icons()
        self._update_theme_action_label()

    def _apply_toolbar_icons(self) -> None:
        icons = build_toolbar_icons()
        self.act_refresh.setIcon(icons["refresh"])
        self.act_view_ws.setIcon(icons["workspace"])
        self.act_view_hist.setIcon(icons["history"])
        self.act_pull.setIcon(icons["pull"])
        self.act_push.setIcon(icons["push"])
        self.act_fetch.setIcon(icons["fetch"])
        self.act_remote.setIcon(icons["remote"])
        self.act_new_branch.setIcon(icons["branch"])
        self.act_cleanup_branches.setIcon(icons["cleanup"])
        self.act_merge.setIcon(icons["merge"])
        self.act_stash.setIcon(icons["stash"])
        self.act_uall.setIcon(icons["uall"])
        self.act_terminal.setIcon(icons["terminal"])
        self.act_explorer.setIcon(icons["explorer"])
        self.act_cmd_log.setIcon(icons["log"])
        self.act_theme.setIcon(
            icons["theme_to_dark"] if get_theme_name() == "light" else icons["theme_to_light"]
        )

    def _build_central_ui(self) -> None:
        main_split = QSplitter(Qt.Horizontal, self)

        self.sidebar = RepoSidebar(self)
        self.sidebar.repo_selected.connect(self._on_repo_selected)
        self.sidebar.add_repo_requested.connect(self._on_add_repo_dialog)
        self.sidebar.scan_related_requested.connect(self._on_scan_related_repos)
        self.sidebar.remove_repo_requested.connect(self._on_remove_repo)
        self.sidebar.remove_repo_tree_requested.connect(self._on_remove_repo_tree)
        self.sidebar.open_explorer_requested.connect(self._open_explorer)
        self.sidebar.open_terminal_requested.connect(self._open_terminal)
        self.sidebar.view_mode_requested.connect(self.switch_center_view)
        self.sidebar.checkout_branch_requested.connect(self._on_checkout_branch)
        self.sidebar.create_branch_from_requested.connect(self._on_create_branch)
        self.sidebar.delete_branch_requested.connect(self._on_delete_branch)
        self.sidebar.delete_remote_branch_requested.connect(self._on_delete_remote_branch)
        self.sidebar.cleanup_branches_requested.connect(self._on_cleanup_branches)
        self.sidebar.merge_branch_requested.connect(self._on_open_merge_dialog)
        self.sidebar.manage_remotes_requested.connect(self._on_manage_remotes)
        self.sidebar.open_remote_web_requested.connect(self._on_open_remote_web)
        self.sidebar.fetch_remote_requested.connect(self._on_fetch_specific_remote)
        self.sidebar.batch_action_requested.connect(self._on_batch_action)
        self.sidebar.stash_preview_requested.connect(self._on_stash_preview_requested)
        self.sidebar.stash_action_requested.connect(self._on_stash_action)
        main_split.addWidget(self.sidebar)

        self.stack = QStackedWidget(self)

        self.workspace_panel = WorkspacePanel(self)
        self.workspace_panel.set_commit_history_messages(self.cfg.commit_history)
        self.workspace_panel.stage_files_requested.connect(self._on_stage_files)
        self.workspace_panel.unstage_files_requested.connect(self._on_unstage_files)
        self.workspace_panel.discard_files_requested.connect(self._on_discard_files)
        self.workspace_panel.file_diff_requested.connect(self._on_workspace_diff_requested)
        self.workspace_panel.hunk_action_requested.connect(self._on_hunk_action)
        self.workspace_panel.commit_requested.connect(self._on_commit)
        self.workspace_panel.amend_toggled_for_last_msg.connect(self._on_fill_amend_msg)
        self.workspace_panel.reveal_in_explorer_requested.connect(self._reveal_file_in_explorer)
        self.workspace_panel.resolve_conflict_requested.connect(self._on_resolve_conflict)
        self.workspace_panel.merge_abort_requested.connect(self._on_merge_abort)
        self.stack.addWidget(self.workspace_panel)

        self.history_panel = HistoryPanel(initial_max_count=self.cfg.log_max_count, parent=self)
        self.history_panel.filter_changed.connect(lambda _a, _q, _m: self._reload_commit_log())
        self.history_panel.commit_clicked.connect(self._on_history_commit_clicked)
        self.history_panel.commit_file_clicked.connect(self._on_history_file_clicked)
        self.history_panel.create_branch_at_commit.connect(self._on_create_branch)
        self.history_panel.checkout_commit_requested.connect(self._on_checkout_detached)
        self.history_panel.merge_commit_requested.connect(self._on_merge_commit)
        self.stack.addWidget(self.history_panel)

        self.stash_panel = StashPanel(self)
        self.stash_panel.stash_file_clicked.connect(self._on_stash_file_clicked)
        self.stash_panel.stash_action_requested.connect(self._on_stash_action)
        self.stash_panel.extract_files_requested.connect(self._on_extract_stash_files)
        self.stack.addWidget(self.stash_panel)

        self.sidebar.setMinimumWidth(220)
        self.stack.setMinimumWidth(0)
        main_split.addWidget(self.stack)
        main_split.setStretchFactor(0, 2)
        main_split.setStretchFactor(1, 9)
        main_split.setSizes([295, 985])

        self.setCentralWidget(main_split)

    def _build_statusbar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        self.lbl_repo_info = QLabel("未打开仓库")
        self.lbl_repo_info.setMinimumWidth(0)
        self.lbl_repo_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        self.lbl_last_op = QLabel("")
        self.lbl_last_op.setStyleSheet("font-weight: bold; color: #FFFFFF;")
        self.lbl_last_op.setMinimumWidth(0)
        self.lbl_last_op.setMaximumWidth(420)
        self.lbl_last_op.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)

        self.lbl_perf_info = QLabel("就绪")
        sb.addWidget(self.lbl_repo_info, 1)
        sb.addPermanentWidget(self.lbl_last_op)
        sb.addPermanentWidget(self.lbl_perf_info)

    def _apply_safe_window_geometry(self) -> None:
        """确保启动窗口尺寸绝不超过当前屏幕可用工作区，避免横向溢出屏幕."""
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            max_w = max(960, avail.width() - 40)
            max_h = max(620, avail.height() - 40)
            w = min(max(self.cfg.window_width, 1080), max_w)
            h = min(max(self.cfg.window_height, 680), max_h)
            self.resize(w, h)
            x = avail.left() + max(0, (avail.width() - w) // 2)
            y = avail.top() + max(0, (avail.height() - h) // 2)
            self.move(x, y)
        else:
            self.resize(min(self.cfg.window_width, 1360), min(self.cfg.window_height, 840))

    # ------------------------------------------------------------------
    # 启动初始化与自动刷新
    # ------------------------------------------------------------------

    def _bootstrap_initial_repos(self, initial_repo: Optional[str]) -> None:
        ignored_lower = {p.lower() for p in self.cfg.ignored_repos}

        if initial_repo:
            root = self.git.resolve_repo_root(initial_repo)
            if root:
                self.cfg.add_repo(root, make_active=True, unignore=True)

        if not self.cfg.repos:
            for default_guess in [r"F:\MiniGame_universe\Source", r"F:\MiniGame_universe", os.getcwd()]:
                if os.path.isdir(default_guess):
                    root = self.git.resolve_repo_root(default_guess)
                    if root:
                        self.cfg.add_repo(root, make_active=True, unignore=False)
                        break

        # 已有仓库立即显示界面，后台异步扫描补齐父仓库与多级嵌套子仓库（不阻塞窗口秒开）
        if self.cfg.repos and not self.cfg.active_repo:
            self.cfg.active_repo = self.cfg.repos[0]
        self.cfg.sort_and_dedup_repos()
        self.cfg.save()

        self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
        if self.cfg.active_repo:
            self.refresh_active_repo()
            self._refresh_background_repo_summaries()
            self._async_auto_discover_all_roots(list(self.cfg.repos), ignored_lower)

    def _async_auto_discover_all_roots(self, seed_repos: List[str], ignored_lower: set) -> None:
        # 仅挑选顶层种子路径扫描，避免已被外层覆盖的子仓重复扫描磁盘
        sorted_seeds = sorted(seed_repos, key=lambda p: len(p))
        top_seeds: List[str] = []
        for s in sorted_seeds:
            sl = os.path.normpath(s).lower()
            if not any(sl.startswith(os.path.normpath(t).lower().rstrip("\\/") + "\\") for t in top_seeds):
                top_seeds.append(s)

        def _scan():
            found_all: List[str] = []
            for seed in top_seeds:
                for p in self.git.discover_related_repos(seed):
                    found_all.append(p)
            return found_all

        def _merge(related: List[str]):
            added_any = False
            for rel in related:
                if rel.lower() not in ignored_lower:
                    if self.cfg.add_repo(rel, make_active=False, unignore=False):
                        added_any = True
            if added_any:
                self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
                self._refresh_background_repo_summaries()

        self.tasks.submit(_scan, on_success=_merge, priority=-1)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            if self.isMinimized():
                self._idle_gc_timer.start(90_000)
            else:
                self._idle_gc_timer.stop()
        # 从外部编辑器切回窗口时轻量刷新工作区状态（间隔 >= 4s 且空闲且无模态弹窗时触发）
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self._idle_gc_timer.stop()
            if QApplication.activeModalWidget() is not None:
                return
            now = time.monotonic()
            if (not self._is_busy) and self.cfg.active_repo and (now - self._last_auto_refresh_ts > 4.0):
                self._last_auto_refresh_ts = now
                self._reload_status_only()

    def _on_minimized_idle_trim(self) -> None:
        if not self.isMinimized() or self._is_busy:
            return
        cur = self.stack.currentWidget()
        if cur is not self.history_panel:
            self.history_panel.release_inactive_cache()
            self._log_dirty = True
        if cur is not self.stash_panel:
            self.stash_panel.diff_viewer.clear_diff("选择左侧贮藏文件查看变更")
        gc.collect()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast.reposition()

    def closeEvent(self, event) -> None:
        self.cfg.window_width = self.width()
        self.cfg.window_height = self.height()
        self.cfg.save()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # 核心异步刷新管线
    # ------------------------------------------------------------------

    def switch_center_view(self, mode: str, target_ref: str = "") -> None:
        if mode == "workspace":
            self.stack.setCurrentWidget(self.workspace_panel)
            self.sidebar.select_nav_mode("workspace")
            self.act_view_ws.setChecked(True)
            self.act_view_hist.setChecked(False)
        elif mode == "history":
            self.stack.setCurrentWidget(self.history_panel)
            self.sidebar.select_nav_mode("history")
            self.act_view_ws.setChecked(False)
            self.act_view_hist.setChecked(True)
            need_reload = self._log_dirty
            if target_ref and target_ref != self._selected_history_ref:
                self._selected_history_ref = target_ref
                if not self.history_panel.all_branches_chk.isChecked():
                    need_reload = True
            if need_reload:
                self._reload_commit_log(jump_ref=target_ref)
            elif target_ref:
                self.history_panel.jump_to_ref(target_ref)

    def refresh_active_repo(self) -> None:
        repo = self.cfg.active_repo
        if not repo or not os.path.isdir(repo):
            self.lbl_repo_info.setText("请先在左上角「＋ 添加」一个本地 Git 仓库")
            return

        self._last_auto_refresh_ts = time.monotonic()
        self.setWindowTitle(f"LightTree — {os.path.basename(repo)}  [{repo}]")
        self._log_dirty = True
        self._reload_status_only()
        self._reload_refs_and_stashes()
        if self.stack.currentWidget() == self.history_panel:
            self._reload_commit_log()

    def _reload_status_only(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        uall = self.cfg.show_all_untracked

        def _work():
            return self.git.get_status(repo, show_all_untracked=uall)

        def _done(res):
            if repo != self.cfg.active_repo:
                return
            status, ms = res
            self._current_status = status
            self.workspace_panel.update_status(status)
            self.sidebar.update_workspace_count(len(status.staged), len(status.unstaged))

            # 同步左侧仓库卡片摘要与顶部 Pull/Push 待同步数提示
            from ..models import RepoSummary
            base = os.path.basename(repo)
            parent = os.path.basename(os.path.dirname(repo))
            self.sidebar.update_repo_summary(
                RepoSummary(
                    path=repo,
                    name=f"{base} ({parent})" if parent else base,
                    branch=status.branch,
                    upstream=status.upstream,
                    ahead=status.ahead,
                    behind=status.behind,
                    staged_count=len(status.staged),
                    unstaged_count=len(status.unstaged),
                )
            )
            self.act_pull.setText(f"Pull (↓{status.behind})" if status.behind else "Pull")
            self.act_push.setText(f"Push (↑{status.ahead})" if status.ahead else "Push")
            up_txt = f" → {status.upstream}" if status.upstream else " (未关联远端分支)"
            self.lbl_repo_info.setText(
                f"仓库: {repo}   |   分支: {status.branch}{up_txt}   |   "
                f"已暂存: {len(status.staged)}   未暂存: {len(status.unstaged)}"
            )
            self.lbl_perf_info.setText(f"status 耗时 {ms:.0f} ms")

        self.tasks.submit(
            _work,
            on_success=_done,
            on_error=self._show_git_error,
            channel="status",
            description="正在扫描工作区状态...",
        )

    def _reload_refs_and_stashes(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return

        def _work():
            loc, rem = self.git.get_branches(repo)
            stashes = self.git.get_stashes(repo)
            return loc, rem, stashes

        def _done(res):
            if repo != self.cfg.active_repo:
                return
            loc, rem, stashes = res
            self._local_branches = loc
            self._remote_branches = rem
            self.sidebar.update_branches_and_stashes(loc, rem, stashes)

        self.tasks.submit(_work, on_success=_done, channel="refs")

    def _reload_commit_log(self, jump_ref: str = "") -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self._log_dirty = False
        all_b, query, max_cnt = self.history_panel.current_filter_params()
        extra = self._selected_history_ref

        def _work():
            return self.git.get_commit_log(
                repo,
                max_count=max_cnt,
                all_branches=all_b,
                search_query=query,
                extra_ref=extra,
            )

        def _done(res):
            if repo != self.cfg.active_repo:
                return
            commits, ms = res
            self.history_panel.set_commits(commits)
            if jump_ref:
                self.history_panel.jump_to_ref(jump_ref)
            self.lbl_perf_info.setText(f"log ({len(commits)} 条) 耗时 {ms:.0f} ms")

        self.tasks.submit(
            _work,
            on_success=_done,
            on_error=self._show_git_error,
            channel="log",
            description="正在读取提交拓扑历史...",
        )

    def _refresh_background_repo_summaries(self) -> None:
        others = [r for r in self.cfg.repos if r.lower() != self.cfg.active_repo.lower()]
        for rp in others:
            self.tasks.submit(
                lambda p=rp: self.git.get_repo_summary(p),
                on_success=self.sidebar.update_repo_summary,
                channel=f"bg_sum:{rp.lower()}",
                priority=-1,
            )

    # ------------------------------------------------------------------
    # 多仓库操作
    # ------------------------------------------------------------------

    def _on_repo_selected(self, path: str) -> None:
        self.cfg.active_repo = path
        self.cfg.save()
        self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
        if self.stack.currentWidget() == self.stash_panel:
            self.switch_center_view("workspace")
        self.refresh_active_repo()

    def _on_add_repo_dialog(self) -> None:
        start_dir = os.path.dirname(self.cfg.active_repo) if self.cfg.active_repo else "F:\\"
        folder = QFileDialog.getExistingDirectory(self, "选择本地 Git 仓库或工程总目录", start_dir)
        if not folder:
            return
        norm_folder = os.path.normpath(folder)
        root = self.git.resolve_repo_root(norm_folder)

        if root:
            # 1) 所选目录本身是（或位于）Git 仓库：立即添加并激活，同时后台自动递归扫出它下面的所有嵌套子仓库
            self.cfg.add_repo(root, make_active=True, unignore=True)
            self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
            self.refresh_active_repo()

            def _scan_sub():
                return self.git.discover_related_repos(norm_folder)

            def _on_sub_found(related: List[str]):
                sub_added = 0
                for r in related:
                    if self.cfg.add_repo(r, make_active=False, unignore=True):
                        sub_added += 1
                self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
                self._refresh_background_repo_summaries()
                if sub_added > 0:
                    self.toast.show_toast(
                        kind="success",
                        title=f"✅ 已添加仓库并自动识别 {sub_added} 个嵌套子仓库",
                        detail=f"根目录: {root}",
                        duration_ms=4500,
                        has_output=False,
                    )

            self.tasks.submit(_scan_sub, on_success=_on_sub_found, priority=5)
        else:
            # 2) 所选目录自身没有 .git，但它可能是包含多个 Git 子仓库的工程总目录：自动向下扫描
            related = self.git.discover_related_repos(norm_folder)
            if not related:
                show_info(
                    self,
                    "未发现 Git 仓库",
                    "所选目录下未检测到有效的 Git 仓库",
                    f"已递归扫描以下目录及其子目录：\n{norm_folder}",
                    kind="warning",
                )
                return
            for idx, r in enumerate(related):
                self.cfg.add_repo(r, make_active=(idx == 0), unignore=True)
            self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
            self.refresh_active_repo()
            self._refresh_background_repo_summaries()
            self.toast.show_toast(
                kind="success",
                title=f"✅ 已从目录中批量导入 {len(related)} 个 Git 仓库",
                detail=norm_folder,
                duration_ms=4500,
                has_output=False,
            )

    def _on_scan_related_repos(self, base_repo: str) -> None:
        def _scan():
            return self.git.discover_related_repos(base_repo)

        def _done(related: List[str]):
            existing_lower = {r.lower() for r in self.cfg.repos}
            new_ones = [r for r in related if r.lower() not in existing_lower]
            if not new_ones:
                self.toast.show_toast(
                    kind="success",
                    title="✅ 子仓库扫描完成",
                    detail="当前工程层级下的所有父/子仓库均已在列表中",
                    duration_ms=3500,
                    has_output=False,
                )
                return
            for r in new_ones:
                self.cfg.add_repo(r, make_active=False, unignore=True)
            self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
            self._refresh_background_repo_summaries()
            self.toast.show_toast(
                kind="success",
                title=f"✅ 已补齐 {len(new_ones)} 个嵌套关联仓库",
                detail="、".join(os.path.basename(p) for p in new_ones[:5]),
                duration_ms=4500,
                has_output=False,
            )

        self.tasks.submit(_scan, on_success=_done, priority=5)

    def _get_nested_children_in_config(self, parent_path: str) -> List[str]:
        prefix = os.path.normpath(parent_path).lower().rstrip("\\/") + "\\"
        return [r for r in self.cfg.repos if os.path.normpath(r).lower().startswith(prefix)]

    def _on_remove_repo(self, path: str) -> None:
        if not path:
            return
        norm_p = os.path.normpath(path)
        children = self._get_nested_children_in_config(norm_p)

        if children:
            choice = ask_choice(
                self,
                "移除仓库",
                f"确定移除 '{os.path.basename(norm_p)}' 及其下 {len(children)} 个子仓库吗？",
                body="仅从 LightTree 仓库列表移除，不会删除本地磁盘上的任何文件。",
                kind="question",
                buttons=[
                    ("cancel", "取消", "secondary"),
                    ("single", "仅移除此顶层项", "secondary"),
                    ("all", f"一并移除全部 (共 {len(children) + 1} 个)", "danger"),
                ],
                default_key="all",
            )
            if choice not in ("all", "single"):
                return
            targets = [norm_p] + children if choice == "all" else [norm_p]
        else:
            if not ask_confirm(
                self,
                "移除仓库",
                f"确定从列表中移除仓库 '{os.path.basename(norm_p)}' 吗？",
                body=f"路径：{norm_p}\n仅从列表移除，不会删除本地磁盘文件。",
                kind="question",
                confirm_text="确认移除",
            ):
                return
            targets = [norm_p]

        self._apply_remove_repos(targets)

    def _on_remove_repo_tree(self, path: str) -> None:
        if not path:
            return
        norm_p = os.path.normpath(path)
        children = self._get_nested_children_in_config(norm_p)
        targets = [norm_p] + children
        if ask_confirm(
            self,
            "整组移除仓库",
            f"确定从列表中一并移除 '{os.path.basename(norm_p)}' 及全部子仓库（共 {len(targets)} 个）吗？",
            body="仅从列表移除，不会删除本地磁盘文件。",
            kind="danger",
            confirm_text="全部移除",
            danger=True,
        ):
            self._apply_remove_repos(targets)

    def _apply_remove_repos(self, targets: List[str]) -> None:
        prev_active = self.cfg.active_repo
        self.cfg.remove_repos(targets)
        self.sidebar.set_repos(self.cfg.repos, self.cfg.active_repo)
        if not self.cfg.active_repo:
            self._current_status = None
            self.workspace_panel.diff_viewer.clear_diff("尚未打开任何仓库，请点击左上角「＋ 添加」")
            self.lbl_repo_info.setText("未打开仓库")
        elif self.cfg.active_repo.lower() != prev_active.lower():
            self.refresh_active_repo()

    # ------------------------------------------------------------------
    # 工作区文件与 Hunk 操作
    # ------------------------------------------------------------------

    def _on_workspace_diff_requested(self, path: str, staged: bool, is_untracked: bool, full_diff: bool) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        max_ln = 0 if full_diff else 2500

        def _work():
            return self.git.get_file_diff(
                repo, path, staged=staged, is_untracked=is_untracked, max_lines=max_ln
            )

        self.tasks.submit(
            _work,
            on_success=lambda d: self.workspace_panel.set_diff_result(d, staged=staged, preserve_scroll=True),
            on_error=self._show_git_error,
            channel="ws_diff",
        )

    def _on_stage_files(self, paths: List[str]) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self.tasks.submit(
            lambda: self.git.stage_files(repo, paths),
            on_success=lambda _: self._reload_status_only(),
            on_error=self._show_git_error,
            description="正在暂存文件...",
        )

    def _on_unstage_files(self, paths: List[str]) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self.tasks.submit(
            lambda: self.git.unstage_files(repo, paths),
            on_success=lambda _: self._reload_status_only(),
            on_error=self._show_git_error,
            description="正在取消暂存...",
        )

    def _on_discard_files(self, changes: list) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self.tasks.submit(
            lambda: self.git.discard_files(repo, changes),
            on_success=lambda _: self._reload_status_only(),
            on_error=self._show_git_error,
            description="正在还原丢弃更改...",
        )

    def _on_hunk_action(self, action: str, header_bytes: bytes, hunk_obj: object) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self.tasks.submit(
            lambda: self.git.apply_hunk(repo, header_bytes, hunk_obj, action),
            on_success=lambda _: self._reload_status_only(),
            on_error=self._show_git_error,
            description="正在应用代码块补丁...",
        )

    def _on_resolve_conflict(self, file_path: str, strategy: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        title_map = {
            "reset_head": f"重置冲突文件为 HEAD ({os.path.basename(file_path)})",
            "ours": f"采用当前分支版本 ({os.path.basename(file_path)})",
            "theirs": f"采用传入版本 ({os.path.basename(file_path)})",
            "mark_resolved": f"标记冲突已解决 ({os.path.basename(file_path)})",
        }
        self._run_notified_action(
            title_map.get(strategy, "处理冲突"),
            "conflict",
            lambda: self.git.resolve_conflict(repo, file_path, strategy),
        )

    def _on_fill_amend_msg(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self.tasks.submit(
            lambda: self.git.get_last_commit_message(repo),
            on_success=self.workspace_panel.fill_commit_message_if_empty,
        )

    def _on_commit(self, message: str, amend: bool, push_after: bool) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return

        def _work():
            out = self.git.commit(repo, message, amend=amend)
            if push_after:
                st = self._current_status
                up_branch = ""
                if st and not st.upstream and st.branch and not st.branch.startswith("("):
                    up_branch = st.branch
                push_out = self.git.push(repo, set_upstream_branch=up_branch)
                return f"{out}\n\n{push_out}"
            return out

        op_title = "提交并推送" if push_after else "提交 (Commit)"
        action_kind = "push" if push_after else "commit"

        def _after_commit():
            self.cfg.record_commit_message(message)
            self.workspace_panel.set_commit_history_messages(self.cfg.commit_history)
            self.workspace_panel.clear_after_commit()

        self._run_notified_action(op_title, action_kind, _work, on_after_ok=_after_commit)

    # ------------------------------------------------------------------
    # 历史详情联动
    # ------------------------------------------------------------------

    def _on_history_commit_clicked(self, oid: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self.tasks.submit(
            lambda: self.git.get_commit_detail(repo, oid),
            on_success=self.history_panel.set_commit_detail,
            on_error=self._show_git_error,
            channel="hist_detail",
        )

    def _on_history_file_clicked(self, oid: str, file_path: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        max_ln = 3000
        real_path = file_path
        if file_path.startswith("__FULL__:"):
            real_path = file_path[len("__FULL__:"):]
            max_ln = 0
        self.tasks.submit(
            lambda: self.git.get_commit_file_diff(repo, oid, real_path, max_lines=max_ln),
            on_success=lambda d: self.history_panel.set_file_diff(oid, d),
            on_error=self._show_git_error,
            channel="hist_diff",
        )

    # ------------------------------------------------------------------
    # 带醒目悬浮横幅提示 + 操作日志记录的命令执行包装器
    # ------------------------------------------------------------------

    def _run_notified_action(
        self,
        title: str,
        action_kind: str,
        work_fn,
        on_after_ok=None,
        custom_error_handler=None,
    ) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        repo_name = os.path.basename(os.path.normpath(repo)) or repo
        ts_start = time.perf_counter()

        self.toast.show_toast(
            kind="running",
            title=f"⏳ 正在执行：{title}  [{repo_name}]",
            detail="请稍候，正在等待 Git 命令返回...",
            duration_ms=0,
            has_output=False,
        )

        def _ok(raw_out):
            elapsed_s = time.perf_counter() - ts_start
            out_str = str(raw_out or "").strip()

            # 识别 Stash 或 Merge 产生代码行合并冲突（已写入工作区但需用户处理冲突标记）
            if out_str.startswith("__STASH_CONFLICT__\n") or out_str.startswith("__MERGE_CONFLICT__\n"):
                is_merge = out_str.startswith("__MERGE_CONFLICT__\n")
                tag_len = len("__MERGE_CONFLICT__\n") if is_merge else len("__STASH_CONFLICT__\n")
                clean_msg = out_str[tag_len:]
                self.cmd_log_dialog.add_record(repo_name, f"{title} [有冲突需处理]", False, clean_msg)
                self.toast.show_toast(
                    kind="error",
                    title=f"⚠️ {title}：存在冲突文件需在「工作区」处理",
                    detail="请在工作区解决标红的 [U] 冲突文件后提交（或点击「中止合并」退回）"
                    if is_merge
                    else "贮藏记录已安全保留，请在「工作区」查看标红的 [U] 冲突文件",
                    duration_ms=9000,
                    has_output=True,
                )
                self.switch_center_view("workspace")
                self.refresh_active_repo()
                dlg = GitErrorDialog(
                    title="分支合并产生冲突" if is_merge else "贮藏应用产生合并冲突",
                    raw_message=clean_msg,
                    repo_name=repo_name,
                    is_warning=True,
                    on_open_log=self._show_command_log,
                    parent=self,
                )
                dlg.exec()
                return

            self.cmd_log_dialog.add_record(repo_name, f"{title} ({elapsed_s:.1f}s)", True, out_str)
            summary = summarize_git_output(action_kind, out_str)
            self.toast.show_toast(
                kind="success",
                title=f"✅ {title}成功  [{repo_name}]  ({elapsed_s:.1f}s)",
                detail=summary,
                duration_ms=5500,
                has_output=True,
            )
            now_hm = time.strftime("%H:%M:%S")
            self.lbl_last_op.setText(f"上次操作: ✅ [{now_hm}] {title} — {summary[:48]}")
            if on_after_ok:
                on_after_ok()
            self.refresh_active_repo()

        def _err(err_msg: str, tb: str):
            elapsed_s = time.perf_counter() - ts_start
            self.cmd_log_dialog.add_record(repo_name, f"{title} ({elapsed_s:.1f}s)", False, err_msg)
            first_line = (err_msg.strip().splitlines() or ["命令执行失败"])[0][:110]
            self.toast.show_toast(
                kind="error",
                title=f"❌ {title}失败  [{repo_name}]",
                detail=first_line,
                duration_ms=8000,
                has_output=True,
            )
            now_hm = time.strftime("%H:%M:%S")
            self.lbl_last_op.setText(f"上次操作: ❌ [{now_hm}] {title}失败")
            if custom_error_handler:
                custom_error_handler(err_msg, tb)
            else:
                self._show_git_error(err_msg, tb, op_title=f"{title} 失败", repo_name=repo_name)

        self.tasks.submit(
            work_fn,
            on_success=_ok,
            on_error=_err,
            description=f"正在执行 {title}...",
            priority=10,
        )

    def _show_command_log(self) -> None:
        self.cmd_log_dialog.show()
        self.cmd_log_dialog.raise_()
        self.cmd_log_dialog.activateWindow()

    # ------------------------------------------------------------------
    # 分支、远端与 Stash 操作
    # ------------------------------------------------------------------

    def _on_fetch(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self._run_notified_action("获取远端 (Fetch)", "fetch", lambda: self.git.fetch(repo))

    def _on_fetch_specific_remote(self, remote_name: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        if not remote_name:
            self._on_fetch()
            return
        self._run_notified_action(
            f"获取远端 {remote_name} (Fetch)",
            "fetch",
            lambda: self.git.fetch_remote(repo, remote_name),
        )

    def _on_batch_action(self, action: str, repo_paths: List[str]) -> None:
        if not repo_paths:
            return
        op_map = {
            "fetch": "批量获取远端 (Fetch)",
            "pull": "批量拉取更新 (Pull)",
            "push": "批量推送到远端 (Push)",
        }
        op_title = op_map.get(action, f"批量 {action}")

        # 批量 Push 属于写入远端操作，执行前列出勾选仓库清单让用户二次确认
        if action == "push":
            lines = []
            for p in repo_paths:
                name = os.path.basename(os.path.normpath(p)) or p
                s = self.sidebar._summaries.get(os.path.normpath(p).lower())
                if s and s.is_valid:
                    ab = f"↑{s.ahead}" if s.ahead > 0 else ("未设上游" if not s.upstream else "无待推提交，将自动跳过")
                    lines.append(f"  • {name}  [{s.branch}]  ({ab})")
                else:
                    lines.append(f"  • {name}")
            detail_txt = "\n".join(lines[:15]) + ("\n..." if len(lines) > 15 else "")
            if not ask_confirm(
                self,
                "确认批量推送 (Batch Push)",
                f"确定对已勾选的 {len(repo_paths)} 个仓库执行批量推送吗？",
                body="无待推送提交的仓库会自动跳过。",
                detail_text=detail_txt,
                kind="question",
                confirm_text="开始批量推送",
            ):
                return

        t_all = time.perf_counter()
        self.toast.show_toast(
            kind="running",
            title=f"⏳ 正在执行：{op_title}  (共 {len(repo_paths)} 个仓库)",
            detail="后台并发执行中，单仓异常不会中断其余仓库，请稍候...",
            duration_ms=0,
            has_output=False,
        )

        def _exec_one(repo_path: str) -> BatchItemResult:
            name = os.path.basename(os.path.normpath(repo_path)) or repo_path
            t0 = time.perf_counter()
            try:
                if action == "fetch":
                    out = self.git.fetch(repo_path)
                    return BatchItemResult(
                        repo_path=repo_path,
                        repo_name=name,
                        success=True,
                        skipped=False,
                        elapsed_s=time.perf_counter() - t0,
                        summary=summarize_git_output("fetch", out),
                        raw_output=out,
                    )
                elif action == "pull":
                    out = self.git.pull(repo_path)
                    return BatchItemResult(
                        repo_path=repo_path,
                        repo_name=name,
                        success=True,
                        skipped=False,
                        elapsed_s=time.perf_counter() - t0,
                        summary=summarize_git_output("pull", out),
                        raw_output=out,
                    )
                elif action == "push":
                    st, _ = self.git.get_status(repo_path, show_all_untracked=False)
                    if st.upstream and st.ahead == 0:
                        return BatchItemResult(
                            repo_path=repo_path,
                            repo_name=name,
                            success=True,
                            skipped=True,
                            elapsed_s=time.perf_counter() - t0,
                            summary=f"分支 {st.branch} 无待推送提交，已自动跳过",
                            raw_output="Already up-to-date with upstream (ahead=0).",
                        )
                    up_b = "" if st.upstream else (st.branch if not st.branch.startswith("(") else "")
                    out = self.git.push(repo_path, set_upstream_branch=up_b)
                    return BatchItemResult(
                        repo_path=repo_path,
                        repo_name=name,
                        success=True,
                        skipped=False,
                        elapsed_s=time.perf_counter() - t0,
                        summary=summarize_git_output("push", out),
                        raw_output=out,
                    )
                raise ValueError(f"Unsupported batch action: {action}")
            except Exception as exc:
                err_txt = str(exc).strip()
                first_ln = (err_txt.splitlines() or ["执行失败"])[0][:100]
                return BatchItemResult(
                    repo_path=repo_path,
                    repo_name=name,
                    success=False,
                    skipped=False,
                    elapsed_s=time.perf_counter() - t0,
                    summary=first_ln,
                    raw_output=err_txt,
                )

        def _run_batch():
            by_path = {}
            max_workers = min(3, max(1, len(repo_paths)))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                fut_map = {pool.submit(_exec_one, p): p for p in repo_paths}
                for fut in as_completed(fut_map):
                    res = fut.result()
                    by_path[res.repo_path] = res
            return [by_path[p] for p in repo_paths]

        def _on_done(results: List[BatchItemResult]):
            total_s = time.perf_counter() - t_all
            ok_cnt = sum(1 for r in results if r.success and not r.skipped)
            skip_cnt = sum(1 for r in results if r.skipped)
            fail_cnt = sum(1 for r in results if not r.success)

            log_lines = [
                f"[{'跳过' if r.skipped else ('成功' if r.success else '失败')}] {r.repo_name} ({r.elapsed_s:.1f}s): {r.summary}"
                for r in results
            ]
            self.cmd_log_dialog.add_record(
                f"批量 {len(results)} 仓",
                f"{op_title} ({total_s:.1f}s)",
                fail_cnt == 0,
                "\n".join(log_lines),
            )

            status_summary = f"成功 {ok_cnt}"
            if skip_cnt:
                status_summary += f" / 跳过 {skip_cnt}"
            if fail_cnt:
                status_summary += f" / 失败 {fail_cnt}"

            self.toast.show_toast(
                kind="success" if fail_cnt == 0 else "error",
                title=f"{'✅' if fail_cnt == 0 else '⚠️'} {op_title}完成 ({total_s:.1f}s)",
                detail=status_summary,
                duration_ms=6500,
                has_output=True,
            )
            now_hm = time.strftime("%H:%M:%S")
            self.lbl_last_op.setText(f"上次操作: [{now_hm}] {op_title} ({status_summary})")

            # 刷新当前激活仓库与全部参与批量操作的仓库摘要
            self.refresh_active_repo()
            self._refresh_background_repo_summaries()

            dlg = BatchResultDialog(op_title, results, parent=self)
            dlg.exec()

        self.tasks.submit(
            _run_batch,
            on_success=_on_done,
            on_error=self._show_git_error,
            description=f"正在执行 {op_title}...",
            priority=10,
        )

    def _on_manage_remotes(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        cur_branch = self._current_status.branch if self._current_status else ""
        dlg = RemoteManagerDialog(self.git, repo, current_branch=cur_branch, parent=self)
        dlg.remotes_changed.connect(self.refresh_active_repo)
        dlg.fetch_remote_requested.connect(self._on_fetch_specific_remote)
        dlg.exec()

    def _on_open_remote_web(self, remote_name: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        remotes = self.git.get_remotes(repo)
        target = next((r for r in remotes if r.name == remote_name), remotes[0] if remotes else None)
        if not target:
            show_info(self, "未配置远端", "当前仓库尚未配置任何远端地址", "可点击顶部「🌐 远端」按钮添加远端仓库地址。", kind="info")
            return
        web_url = GitClient.remote_url_to_web_url(target.fetch_url)
        if web_url:
            import webbrowser
            webbrowser.open(web_url)
        else:
            show_info(self, "无法打开网页", "无法从远端地址解析网页链接", target.fetch_url, kind="warning")

    def _on_delete_remote_branch(self, remote_branch_full: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        if not ask_confirm(
            self,
            "删除远端分支",
            f"确定要从远端服务器永久删除 '{remote_branch_full}' 吗？",
            body="此操作会直接删除服务器上的远端分支，可能影响团队其他成员，请谨慎确认。",
            kind="danger",
            confirm_text="永久删除",
            danger=True,
        ):
            return
        self._run_notified_action(
            f"删除远端分支 ({remote_branch_full})",
            "push",
            lambda: self.git.delete_remote_branch(repo, remote_branch_full),
        )

    def _on_pull(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self._run_notified_action("拉取更新 (Pull)", "pull", lambda: self.git.pull(repo))

    def _on_push(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        up_branch = ""
        if self._current_status and not self._current_status.upstream:
            b = self._current_status.branch
            if b and not b.startswith("("):
                if not ask_confirm(
                    self,
                    "关联远端分支",
                    f"当前分支 '{b}' 尚未关联远端跟踪分支",
                    body=f"是否推送并自动将上游分支关联到 origin/{b}？",
                    kind="question",
                    confirm_text="推送并关联",
                ):
                    return
                up_branch = b

        self._run_notified_action(
            "推送到远端 (Push)",
            "push",
            lambda: self.git.push(repo, set_upstream_branch=up_branch),
        )

    def _on_checkout_branch(self, branch_name: str, is_remote: bool) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self._run_notified_action(
            f"切换分支 ({branch_name})",
            "checkout",
            lambda: self.git.checkout_branch(repo, branch_name, is_remote=is_remote),
        )

    def _on_open_merge_dialog(self, preselect_ref: str = "") -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        cur_branch = self._current_status.branch if self._current_status else "(当前分支)"
        if not self._local_branches and not self._remote_branches:
            loc, rem = self.git.get_branches(repo)
            self._local_branches, self._remote_branches = loc, rem

        recent = self.cfg.get_recent_merges(repo)
        if not recent:
            # 首次在某仓库打开 Merge 窗口时，自动从该仓近期 git log --merges 中识别曾合并过的分支
            recent = self.git.detect_recent_merged_refs(repo)

        dlg = MergeBranchDialog(
            current_branch=cur_branch,
            local_branches=self._local_branches,
            remote_branches=self._remote_branches,
            recent_refs=recent,
            preselect_ref=preselect_ref,
            on_clear_recent=lambda: self.cfg.clear_recent_merges(repo),
            parent=self,
        )
        if dlg.exec() != MergeBranchDialog.Accepted or not dlg.result_options:
            return

        opts = dlg.result_options
        # 立即记住本次选择的合并目标分支，下次打开自动置顶并默认选中
        self.cfg.record_merge_target(repo, opts.target_ref)
        self._run_notified_action(
            f"合并 {opts.target_ref} → {cur_branch}",
            "merge",
            lambda: self.git.merge_branch(
                repo,
                target_ref=opts.target_ref,
                is_remote=opts.is_remote,
                fetch_remote_first=opts.fetch_remote_first,
                no_ff=opts.no_ff,
                no_commit=opts.no_commit,
                custom_message=opts.custom_message,
            ),
            on_after_ok=(lambda: self.switch_center_view("workspace")) if opts.no_commit else None,
        )

    def _on_merge_commit(self, oid: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        cur_branch = self._current_status.branch if self._current_status else "当前分支"
        if not ask_confirm(
            self,
            "合并指定提交",
            f"确定要将提交 {oid[:10]} 合并到当前分支 '{cur_branch}' 吗？",
            body="若合并过程中产生冲突，将自动切到工作区提示处理。",
            kind="question",
            confirm_text="开始合并",
        ):
            return
        self._run_notified_action(
            f"合并提交 {oid[:8]} → {cur_branch}",
            "merge",
            lambda: self.git.merge_branch(repo, target_ref=oid, is_remote=False, fetch_remote_first=False),
        )

    def _on_merge_abort(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self._run_notified_action(
            "中止合并 (Abort Merge)",
            "merge",
            lambda: self.git.merge_abort(repo),
            on_after_ok=lambda: self.workspace_panel.clear_after_commit(),
        )

    def _on_checkout_detached(self, oid: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        if not ask_confirm(
            self,
            "检出历史提交",
            f"确定要检出提交 {oid[:10]} 吗？",
            body="检出历史提交后仓库将进入「游离 HEAD (Detached HEAD)」状态，可随时切换回任意本地分支。",
            kind="question",
            confirm_text="确认检出",
        ):
            return
        self._run_notified_action(
            f"检出提交 ({oid[:8]})",
            "checkout",
            lambda: self.git.checkout_branch(repo, oid, is_remote=False),
        )

    def _on_create_branch(self, start_point: str = "") -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        base_hint = f" (基于 {start_point[:12]})" if start_point else " (基于当前 HEAD)"
        name, ok = QInputDialog.getText(self, "新建并切换分支", f"输入新分支名称{base_hint}：")
        name = name.strip()
        if not ok or not name:
            return
        self._run_notified_action(
            f"新建分支 ({name})",
            "branch",
            lambda: self.git.create_branch(repo, name, checkout=True, start_point=start_point),
        )

    def _on_delete_branch(self, branch_name: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        remote_set = {rb.name for rb in self._remote_branches}
        b_obj = next((b for b in self._local_branches if b.name == branch_name), None)
        matched_remote = resolve_matching_remote_ref(b_obj, remote_set) if b_obj else ""

        delete_remote = False
        if matched_remote:
            choice = ask_choice(
                self,
                "删除分支",
                f"确定要删除分支 '{branch_name}' 吗？",
                body=(
                    f"检测到对应的远端分支 {matched_remote}。\n"
                    "请选择仅删除本地分支，或同时同步删除远端分支（若本地含未合并提交会先安全拦截）。"
                ),
                kind="danger",
                buttons=[
                    ("cancel", "取消", "secondary"),
                    ("local", "仅删本地", "primary"),
                    ("both", "同步删本地 + 远端", "danger"),
                ],
                default_key="cancel",
            )
            if choice not in ("local", "both"):
                return
            delete_remote = (choice == "both")
        else:
            if not ask_confirm(
                self,
                "删除本地分支",
                f"确定要删除本地分支 '{branch_name}' 吗？",
                body="如果该分支包含未合并的提交，Git 会先拦截并二次询问是否强制删除。",
                kind="danger",
                confirm_text="删除分支",
                danger=True,
            ):
                return

        def _do_delete(force_local: bool) -> str:
            logs = [self.git.delete_branch(repo, branch_name, force=force_local)]
            if delete_remote and matched_remote:
                logs.append(self.git.delete_remote_branch(repo, matched_remote))
            return "\n".join(x for x in logs if x)

        def _err_handler(err_msg: str, _tb: str) -> None:
            if "not fully merged" in err_msg:
                extra = f"（并同步删除远端 {matched_remote}）" if delete_remote else ""
                if ask_confirm(
                    self,
                    "分支包含未合并提交",
                    f"分支 '{branch_name}' 尚未完全合并，是否强制删除 (-D){extra}？",
                    body="强制删除后，仅在该分支上的独有提交将不再有分支指向。",
                    detail_text=err_msg,
                    kind="danger",
                    confirm_text="强制删除 (-D)",
                    danger=True,
                ):
                    self._run_notified_action(
                        f"强制删除分支 ({branch_name})" + (" + 远端" if delete_remote else ""),
                        "branch",
                        lambda: _do_delete(force_local=True),
                    )
            else:
                self._show_git_error(err_msg, _tb)

        self._run_notified_action(
            f"删除分支 ({branch_name})" + (" + 远端" if delete_remote else ""),
            "branch",
            lambda: _do_delete(force_local=False),
            custom_error_handler=_err_handler,
        )

    def _on_cleanup_branches(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        cur_branch = self._current_status.branch if self._current_status else ""
        non_cur = [b for b in self._local_branches if not b.is_current and b.name != cur_branch]
        if not non_cur:
            show_info(
                self,
                "无可清理分支",
                "当前仓库没有其他可清理的本地分支",
                body=f"当前仅存在正在使用的分支 {cur_branch}。",
                kind="info",
            )
            return

        merged_names = self.git.get_merged_local_branches(repo)
        dlg = BranchCleanupDialog(
            current_branch=cur_branch,
            local_branches=self._local_branches,
            remote_branches=self._remote_branches,
            merged_names=merged_names,
            parent=self,
        )
        if dlg.exec() != BranchCleanupDialog.Accepted or not dlg.result_plan:
            return

        plan: BranchCleanupPlan = dlg.result_plan
        t_start = time.perf_counter()

        def _exec_cleanup():
            ok_local = 0
            ok_remote = 0
            failures: List[str] = []
            logs: List[str] = []

            for t in plan.targets:
                # 1) 删除本地分支
                try:
                    out = self.git.delete_branch(repo, t.branch_name, force=plan.force_local)
                    ok_local += 1
                    logs.append(f"[本地已删] {t.branch_name}" + (f" ({out.strip()})" if out.strip() else ""))
                except Exception as exc:
                    msg = (str(exc).strip().splitlines() or ["删除失败"])[0]
                    if "not fully merged" in str(exc):
                        msg = "包含未合并提交（未勾选 -D 强制删除，已跳过）"
                    failures.append(f"• [本地] {t.branch_name}: {msg}")
                    logs.append(f"[本地失败] {t.branch_name}: {msg}")
                    # 本地未删成功时跳过对应远端删除，防止误删仍有未合并代码的远端分支
                    continue

                # 2) 可选同步删除远端分支
                if t.delete_remote and t.remote_ref:
                    try:
                        out_r = self.git.delete_remote_branch(repo, t.remote_ref)
                        ok_remote += 1
                        logs.append(f"[远端已删] {t.remote_ref}" + (f" ({out_r.strip()})" if out_r.strip() else ""))
                    except Exception as exc:
                        msg_r = (str(exc).strip().splitlines() or ["远端删除失败"])[0]
                        failures.append(f"• [远端] {t.remote_ref}: {msg_r}")
                        logs.append(f"[远端失败] {t.remote_ref}: {msg_r}")

            return ok_local, ok_remote, failures, "\n".join(logs)

        def _on_done(res):
            ok_local, ok_remote, failures, full_log = res
            elapsed = time.perf_counter() - t_start
            repo_name = os.path.basename(repo)
            summary = f"已删本地 {ok_local} 个" + (f" / 远端 {ok_remote} 个" if ok_remote else "")
            if failures:
                summary += f" / 失败 {len(failures)} 项"

            self.cmd_log_dialog.add_record(
                repo_name,
                f"清理分支 ({elapsed:.1f}s)",
                len(failures) == 0,
                full_log,
            )
            self.toast.show_toast(
                kind="success" if not failures else "error",
                title=f"{'✅' if not failures else '⚠️'} 清理分支完成 ({elapsed:.1f}s)",
                detail=summary,
                duration_ms=6000,
                has_output=True,
            )
            now_hm = time.strftime("%H:%M:%S")
            self.lbl_last_op.setText(f"上次操作: [{now_hm}] 清理分支 — {summary}")

            self.refresh_active_repo()
            self._refresh_background_repo_summaries()

            if failures:
                ModernDialog(
                    self,
                    "部分分支未能删除",
                    f"清理完成：{summary}",
                    body="以下分支删除失败或被安全拦截（若确认不需要未合并提交，可勾选「强制删除 (-D)」后重试）：",
                    detail_text="\n".join(failures),
                    kind="warning",
                    buttons=[("ok", "我知道了", "primary")],
                    default_key="ok",
                ).exec()

        self.tasks.submit(
            _exec_cleanup,
            on_success=_on_done,
            on_error=self._show_git_error,
            description=f"正在清理 {len(plan.targets)} 个分支...",
            priority=10,
        )

    def _on_stash_push(self) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout

        st = self._current_status
        untracked_cnt = sum(1 for f in (st.unstaged if st else []) if f.is_untracked)
        tracked_cnt = (len(st.staged) if st else 0) + sum(1 for f in (st.unstaged if st else []) if not f.is_untracked)

        dlg = QDialog(self)
        dlg.setWindowTitle("贮藏工作区更改 (Stash)")
        dlg.resize(480, 200)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        lbl_info = QLabel(
            f"当前已跟踪变更：<b>{tracked_cnt}</b> 个文件    |    未跟踪新文件：<b>{untracked_cnt}</b> 个"
        )
        lay.addWidget(lbl_info)

        msg_edit = QLineEdit(dlg)
        msg_edit.setPlaceholderText("可选：输入贮藏备注说明（便于日后区分多条贮藏）...")
        lay.addWidget(msg_edit)

        chk_untracked = QCheckBox(f"同时贮藏未跟踪的新文件 (-u，当前共 {untracked_cnt} 个)")
        chk_untracked.setChecked(False)
        chk_untracked.setToolTip(
            "默认关闭（与 Sourcetree 一致）：仅贮藏已跟踪文件的修改，避免把大型编译产物(.pdb/.dll/.dmp)或本地笔记误打包导致超时/占用失败。"
        )
        lay.addWidget(chk_untracked)

        if untracked_cnt > 10:
            from ..theme import get_theme
            lbl_warn = QLabel("提示：未跟踪文件较多（若含 .pdb / .dll 等大文件或正在被占用的文件，勾选 -u 容易超时或失败）。")
            lbl_warn.setWordWrap(True)
            lbl_warn.setStyleSheet(f"color: {get_theme()['dirty_accent']}; font-size: 12px;")
            lay.addWidget(lbl_warn)

        chk_keep_idx = QCheckBox("保留已暂存区内容不变 (--keep-index)")
        chk_keep_idx.setChecked(False)
        lay.addWidget(chk_keep_idx)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(dlg.reject)
        btn_row.addWidget(btn_cancel)
        btn_ok = QPushButton("开始贮藏 (Stash)")
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)

        # 打开弹窗前先刷新时间戳，避免关闭弹窗瞬间触发 ActivationChange 自动刷新与 stash 抢锁
        self._last_auto_refresh_ts = time.monotonic()
        accepted = (dlg.exec() == QDialog.Accepted)
        self._last_auto_refresh_ts = time.monotonic()
        if not accepted:
            return

        msg = msg_edit.text().strip()
        inc_u = chk_untracked.isChecked()
        keep_idx = chk_keep_idx.isChecked()
        self._run_notified_action(
            "贮藏工作区更改",
            "stash",
            lambda: self.git.stash_push(
                repo, message=msg, include_untracked=inc_u, keep_index=keep_idx
            ),
        )

    def _on_stash_action(self, action: str, ref: str) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        action_cn = {"drop": f"删除贮藏 {ref}", "pop": f"弹出贮藏 {ref}", "apply": f"应用贮藏 {ref}"}.get(
            action, f"Stash {action}"
        )
        if action == "drop":
            if not ask_confirm(
                self,
                "删除贮藏",
                f"确定要删除贮藏 {ref} 吗？",
                body="删除后该条贮藏记录及其保存的代码更改将不可恢复。",
                kind="danger",
                confirm_text="确认删除",
                danger=True,
            ):
                return
            fn = lambda: self.git.stash_drop(repo, ref)
            after_ok = lambda: self.switch_center_view("workspace") if self.stack.currentWidget() == self.stash_panel else None
        elif action == "pop":
            fn = lambda: self.git.stash_apply(repo, ref, pop=True)
            after_ok = lambda: self.switch_center_view("workspace")
        else:
            fn = lambda: self.git.stash_apply(repo, ref, pop=False)
            after_ok = lambda: self.switch_center_view("workspace")

        self._run_notified_action(action_cn, "stash", fn, on_after_ok=after_ok)

    def _on_stash_preview_requested(self, entry) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self.stack.setCurrentWidget(self.stash_panel)
        self.tasks.submit(
            lambda: self.git.get_stash_files(repo, entry.ref),
            on_success=lambda files: self.stash_panel.set_stash_entry(entry, files),
            on_error=self._show_git_error,
            channel="stash_files",
            priority=5,
        )

    def _on_stash_file_clicked(self, stash_ref: str, file_path: str, status_code: str, full_diff: bool) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        max_ln = 0 if full_diff else 3000
        self.tasks.submit(
            lambda: self.git.get_stash_file_diff(repo, stash_ref, file_path, status_code, max_lines=max_ln),
            on_success=lambda d: self.stash_panel.set_file_diff(stash_ref, d),
            on_error=self._show_git_error,
            channel="stash_diff",
            priority=5,
        )

    def _on_extract_stash_files(self, stash_ref: str, items: list) -> None:
        repo = self.cfg.active_repo
        if not repo:
            return
        self._run_notified_action(
            f"从 {stash_ref} 提取 {len(items)} 个文件",
            "stash",
            lambda: self.git.extract_stash_files_to_worktree(repo, stash_ref, items),
            on_after_ok=lambda: self.switch_center_view("workspace"),
        )

    def _on_toggle_uall(self, checked: bool) -> None:
        self.cfg.show_all_untracked = checked
        self.cfg.save()
        self._reload_status_only()

    def _update_theme_action_label(self) -> None:
        if get_theme_name() == "light":
            self.act_theme.setText("深色")
        else:
            self.act_theme.setText("浅色")

    def _on_toggle_theme(self) -> None:
        next_theme = "light" if get_theme_name() == "dark" else "dark"
        set_theme(next_theme)
        self.cfg.theme = next_theme
        self.cfg.save()

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_app_stylesheet(next_theme))

        self._apply_toolbar_icons()
        self._update_theme_action_label()
        self.sidebar.apply_theme()
        self.workspace_panel.apply_theme()
        self.history_panel.apply_theme()
        self.stash_panel.apply_theme()
        self.cmd_log_dialog.apply_theme()
        self.toast.show_toast(
            kind="success",
            title="☀️ 已切换为浅色主题" if next_theme == "light" else "🌙 已切换为深色主题",
            detail="主题偏好已保存，下次启动将自动沿用",
            duration_ms=2500,
            has_output=False,
        )

    # ------------------------------------------------------------------
    # 系统辅助动作与状态反馈
    # ------------------------------------------------------------------

    def _open_explorer(self, path: str) -> None:
        if path and os.path.exists(path):
            os.startfile(os.path.normpath(path))

    def _reveal_file_in_explorer(self, rel_path: str) -> None:
        if not self.cfg.active_repo:
            return
        full = os.path.normpath(os.path.join(self.cfg.active_repo, rel_path))
        if os.path.exists(full):
            subprocess.Popen(["explorer.exe", f"/select,{full}"])
        else:
            self._open_explorer(self.cfg.active_repo)

    def _open_terminal(self, path: str) -> None:
        if not path or not os.path.isdir(path):
            return
        subprocess.Popen(
            ["powershell.exe", "-NoExit"],
            cwd=os.path.normpath(path),
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )

    def _on_busy_changed(self, busy: bool, desc: str) -> None:
        self._is_busy = busy
        if busy and desc:
            self.lbl_perf_info.setText(f"⏳ {desc}")

    def _show_git_error(self, err_msg: str, _tb: str = "", op_title: str = "Git 操作失败", repo_name: str = "") -> None:
        self.lbl_perf_info.setText("⚠️ 操作失败")
        if not repo_name and self.cfg.active_repo:
            repo_name = os.path.basename(os.path.normpath(self.cfg.active_repo))
        dlg = GitErrorDialog(
            title=op_title,
            raw_message=err_msg,
            repo_name=repo_name,
            is_warning=False,
            on_open_log=self._show_command_log,
            parent=self,
        )
        dlg.exec()
