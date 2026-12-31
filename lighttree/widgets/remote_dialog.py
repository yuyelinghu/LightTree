"""远端仓库（Remote）管理对话框（Sourcetree 风格：查看/添加/编辑/删除远端 + 一键打开 GitLab/GitHub 网页与 MR）."""

import urllib.parse
import webbrowser
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..git_client import GitClient
from ..models import RemoteInfo
from ..theme import get_theme
from .confirm_dialog import ask_confirm, show_info
from .toast_banner import GitErrorDialog


class _RemoteEditDialog(QDialog):
    """添加或编辑单个远端名称与 URL 的子弹窗."""

    def __init__(
        self,
        title: str,
        name: str = "",
        fetch_url: str = "",
        push_url: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 180)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(name)
        self.name_edit.setPlaceholderText("例如 origin 或 upstream")
        form.addRow("远端名称：", self.name_edit)

        self.fetch_edit = QLineEdit(fetch_url)
        self.fetch_edit.setPlaceholderText("例如 http://gitlab.../group/repo.git 或 git@...")
        form.addRow("远端 URL (Fetch)：", self.fetch_edit)

        self.push_edit = QLineEdit(push_url if push_url != fetch_url else "")
        self.push_edit.setPlaceholderText("留空则与 Fetch URL 相同")
        form.addRow("推送 URL (可选)：", self.push_edit)

        layout.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_cancel)

        btn_ok = QPushButton("确定")
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.clicked.connect(self._on_ok)
        btns.addWidget(btn_ok)
        layout.addLayout(btns)

    def _on_ok(self) -> None:
        if not self.name_edit.text().strip() or not self.fetch_edit.text().strip():
            show_info(self, "输入不完整", "远端名称与 URL 均不能为空", "请填写远端名称（如 origin）及有效的 Git 仓库地址。", kind="warning")
            return
        self.accept()

    def values(self):
        return (
            self.name_edit.text().strip(),
            self.fetch_edit.text().strip(),
            self.push_edit.text().strip(),
        )


class RemoteManagerDialog(QDialog):
    """管理当前仓库的远端配置，支持一键浏览器打开仓库主页 / 新建 MR、Fetch、增删改."""

    remotes_changed = Signal()
    fetch_remote_requested = Signal(str)  # remote_name

    def __init__(
        self,
        git: GitClient,
        repo_path: str,
        current_branch: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.git = git
        self.repo_path = repo_path
        self.current_branch = current_branch
        self._remotes: List[RemoteInfo] = []

        self.setWindowTitle(f"远端仓库管理 — {repo_path}")
        self.resize(780, 400)

        th = get_theme()
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        tip = QLabel(
            f"当前仓库远端配置（双击或点击「在浏览器打开」可直达 GitLab/GitHub 网页）："
        )
        tip.setStyleSheet(f"color: {th['text_muted']}; font-size: 12px;")
        root.addWidget(tip)

        # 远端表格
        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["远端名称", "拉取地址 (Fetch URL)", "推送地址 (Push URL)"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemDoubleClicked.connect(lambda _it: self._on_open_web())
        root.addWidget(self.table, 1)

        # 底部操作按钮条
        row1 = QHBoxLayout()
        self.btn_open_web = QPushButton("🌐 在浏览器打开网页")
        self.btn_open_web.setObjectName("PrimaryButton")
        self.btn_open_web.clicked.connect(self._on_open_web)
        row1.addWidget(self.btn_open_web)

        self.btn_open_mr = QPushButton("🔀 在网页发起 MR / PR")
        self.btn_open_mr.setToolTip("在浏览器中打开当前分支的新建 Merge Request 页面")
        self.btn_open_mr.clicked.connect(self._on_open_mr)
        row1.addWidget(self.btn_open_mr)

        self.btn_fetch = QPushButton("📡 Fetch 此远端")
        self.btn_fetch.clicked.connect(self._on_fetch_selected)
        row1.addWidget(self.btn_fetch)

        self.btn_copy = QPushButton("复制 URL")
        self.btn_copy.clicked.connect(self._on_copy_url)
        row1.addWidget(self.btn_copy)

        row1.addStretch(1)
        root.addLayout(row1)

        row2 = QHBoxLayout()
        btn_add = QPushButton("＋ 添加远端")
        btn_add.clicked.connect(self._on_add)
        row2.addWidget(btn_add)

        btn_edit = QPushButton("✏️ 编辑选中")
        btn_edit.clicked.connect(self._on_edit)
        row2.addWidget(btn_edit)

        btn_del = QPushButton("－ 删除选中")
        btn_del.setObjectName("DangerButton")
        btn_del.clicked.connect(self._on_delete)
        row2.addWidget(btn_del)

        row2.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.accept)
        row2.addWidget(btn_close)
        root.addLayout(row2)

        self.reload_remotes()

    def reload_remotes(self) -> None:
        self._remotes = self.git.get_remotes(self.repo_path)
        self.table.setRowCount(len(self._remotes))
        for r_idx, info in enumerate(self._remotes):
            self.table.setItem(r_idx, 0, QTableWidgetItem(info.name))
            self.table.setItem(r_idx, 1, QTableWidgetItem(info.fetch_url))
            self.table.setItem(r_idx, 2, QTableWidgetItem(info.push_url))
        if self._remotes:
            self.table.selectRow(0)

    def _selected_remote(self) -> Optional[RemoteInfo]:
        row = self.table.currentRow()
        if 0 <= row < len(self._remotes):
            return self._remotes[row]
        return None

    def _on_open_web(self) -> None:
        info = self._selected_remote()
        if not info:
            return
        web_url = GitClient.remote_url_to_web_url(info.fetch_url)
        if not web_url:
            show_info(self, "无法打开网页", "无法从远端地址解析网页链接", info.fetch_url, kind="warning")
            return
        webbrowser.open(web_url)

    def _on_open_mr(self) -> None:
        info = self._selected_remote()
        if not info:
            return
        web_url = GitClient.remote_url_to_web_url(info.fetch_url)
        if not web_url:
            return
        if "github.com" in web_url.lower():
            if self.current_branch and not self.current_branch.startswith("("):
                target = f"{web_url}/compare/{urllib.parse.quote(self.current_branch, safe='')}?expand=1"
            else:
                target = f"{web_url}/pulls"
        else:
            # GitLab 新建 MR 快捷链接
            if self.current_branch and not self.current_branch.startswith("("):
                q = urllib.parse.quote(self.current_branch, safe="")
                target = f"{web_url}/-/merge_requests/new?merge_request%5Bsource_branch%5D={q}"
            else:
                target = f"{web_url}/-/merge_requests"
        webbrowser.open(target)

    def _on_copy_url(self) -> None:
        info = self._selected_remote()
        if info:
            QGuiApplication.clipboard().setText(info.fetch_url)

    def _on_fetch_selected(self) -> None:
        info = self._selected_remote()
        if info:
            self.fetch_remote_requested.emit(info.name)
            self.accept()

    def _on_add(self) -> None:
        dlg = _RemoteEditDialog("添加远端仓库", parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        name, fetch_url, push_url = dlg.values()
        try:
            self.git.add_remote(self.repo_path, name, fetch_url)
            if push_url and push_url != fetch_url:
                self.git.edit_remote(self.repo_path, name, name, fetch_url, push_url)
            self.reload_remotes()
            self.remotes_changed.emit()
        except Exception as exc:
            GitErrorDialog("添加远端失败", str(exc), parent=self).exec()

    def _on_edit(self) -> None:
        info = self._selected_remote()
        if not info:
            return
        dlg = _RemoteEditDialog(
            f"编辑远端 '{info.name}'",
            name=info.name,
            fetch_url=info.fetch_url,
            push_url=info.push_url,
            parent=self,
        )
        if dlg.exec() != QDialog.Accepted:
            return
        new_name, new_fetch, new_push = dlg.values()
        try:
            self.git.edit_remote(self.repo_path, info.name, new_name, new_fetch, new_push)
            self.reload_remotes()
            self.remotes_changed.emit()
        except Exception as exc:
            GitErrorDialog("修改远端失败", str(exc), parent=self).exec()

    def _on_delete(self) -> None:
        info = self._selected_remote()
        if not info:
            return
        if not ask_confirm(
            self,
            "删除远端配置",
            f"确定要删除远端 '{info.name}' 吗？",
            body=f"地址：{info.fetch_url}\n仅移除本地仓库的远端关联，不会影响服务器上的代码。",
            kind="danger",
            confirm_text="删除远端",
            danger=True,
        ):
            return
        try:
            self.git.remove_remote(self.repo_path, info.name)
            self.reload_remotes()
            self.remotes_changed.emit()
        except Exception as exc:
            GitErrorDialog("删除远端失败", str(exc), parent=self).exec()
