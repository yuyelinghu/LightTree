"""高性能 Diff & Hunk 交互查看组件.

支持三种模式：
- 'unstaged': 每个 Hunk 头部提供 [＋ 暂存此块] 与 [✕ 丢弃此块] 操作
- 'staged':   每个 Hunk 头部提供 [－ 取消暂存此块] 操作
- 'readonly': 历史提交文件 Diff 纯浏览模式

采用单 QTextBrowser + HTML 表格渲染：
- 几千行 Diff 毫秒级渲染，不产生海量 QWidget 开销；
- 原生支持跨行鼠标拖选文本与 Ctrl+C 复制；
- 操作单个 Hunk 后自动恢复滚动条位置，避免像原版 Sourcetree 那样跳回顶部。
"""

import html
from typing import Optional

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..models import DiffHunk, DiffResult
from ..theme import get_theme


class DiffViewer(QWidget):
    """文件 Diff 与 Hunk 操作面板."""

    # (action: 'stage' | 'unstage' | 'discard', file_header_bytes: bytes, hunk: DiffHunk)
    hunk_action_requested = Signal(str, bytes, object)
    # 请求取消行数截断重新加载完整 Diff
    load_full_diff_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._current_diff: Optional[DiffResult] = None
        self._mode: str = "readonly"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 顶部文件信息栏
        self.top_bar = QWidget(self)
        top_layout = QHBoxLayout(self.top_bar)
        top_layout.setContentsMargins(10, 6, 10, 6)
        top_layout.setSpacing(6)

        self.mode_pill = QLabel("")
        self.mode_pill.setVisible(False)
        top_layout.addWidget(self.mode_pill)

        self.file_label = QLabel("未选择文件")
        self.file_label.setTextFormat(Qt.RichText)
        self.file_label.setMinimumWidth(0)
        self.file_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top_layout.addWidget(self.file_label, 1)

        self.added_pill = QLabel("")
        self.added_pill.setVisible(False)
        top_layout.addWidget(self.added_pill)

        self.removed_pill = QLabel("")
        self.removed_pill.setVisible(False)
        top_layout.addWidget(self.removed_pill)

        self.stats_label = QLabel("")
        top_layout.addWidget(self.stats_label)

        self.wrap_chk = QCheckBox("自动换行")
        self.wrap_chk.setChecked(False)
        self.wrap_chk.setToolTip("关闭自动换行可保持代码与缩进横向严格对齐；长文本文件可勾选换行")
        self.wrap_chk.toggled.connect(self._on_wrap_toggled)
        top_layout.addWidget(self.wrap_chk)

        self.full_btn = QPushButton("加载完整 Diff")
        self.full_btn.setVisible(False)
        self.full_btn.clicked.connect(self.load_full_diff_requested.emit)
        top_layout.addWidget(self.full_btn)

        layout.addWidget(self.top_bar)

        # 核心文本与 Hunk 渲染区
        self.browser = QTextBrowser(self)
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.browser.setReadOnly(True)
        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.Monospace)
        self.browser.setFont(font)
        self.browser.anchorClicked.connect(self._on_anchor_clicked)
        layout.addWidget(self.browser, 1)

        self._last_placeholder: str = "选择左侧文件以查看更改内容"
        self.apply_theme()

    def apply_theme(self) -> None:
        th = get_theme()
        is_light = th["name"] == "light"
        self.top_bar.setStyleSheet(
            f"QWidget {{ background-color: {th['surface_bar']}; border-bottom: 1px solid {th['border_bar']}; }}"
            "QCheckBox { background: transparent; border: none; }"
        )
        self.file_label.setStyleSheet(f"color: {th['text_primary']}; background: transparent; border: none;")
        self.stats_label.setStyleSheet(f"color: {th['text_muted']}; font-size: 12px; background: transparent; border: none;")
        a_fg = "#1A7F37" if is_light else "#56D364"
        a_bg = "#DAFBE1" if is_light else "#163822"
        a_bd = "#82E09B" if is_light else "#26643A"
        self.added_pill.setStyleSheet(
            f"QLabel {{ background:{a_bg}; color:{a_fg}; border:1px solid {a_bd}; border-radius:9px; "
            f"padding:1px 7px; font-size:11px; font-weight:bold; }}"
        )
        r_fg = "#CF222E" if is_light else "#F85149"
        r_bg = "#FFEBE9" if is_light else "#441A1D"
        r_bd = "#FF8182" if is_light else "#7B2C30"
        self.removed_pill.setStyleSheet(
            f"QLabel {{ background:{r_bg}; color:{r_fg}; border:1px solid {r_bd}; border-radius:9px; "
            f"padding:1px 7px; font-size:11px; font-weight:bold; }}"
        )
        self.browser.setStyleSheet(
            f"QTextBrowser {{ background-color: {th['diff_bg']}; border: none; padding: 0px; }}"
        )
        if self._current_diff is not None:
            self.set_diff(self._current_diff, mode=self._mode, preserve_scroll=True)
        else:
            self.clear_diff(self._last_placeholder)

    def clear_diff(self, placeholder: str = "选择左侧文件以查看更改内容") -> None:
        self._current_diff = None
        self._last_placeholder = placeholder
        self.mode_pill.setVisible(False)
        self.added_pill.setVisible(False)
        self.removed_pill.setVisible(False)
        self.file_label.setText(html.escape("未选择文件"))
        self.stats_label.setText("")
        self.full_btn.setVisible(False)
        th = get_theme()
        self.browser.setHtml(
            f"<div style='padding:28px; color:{th['text_subtle']}; font-family:\"Microsoft YaHei UI\";'>"
            f"{html.escape(placeholder)}</div>"
        )

    def _on_wrap_toggled(self, _checked: bool) -> None:
        if self._current_diff is not None:
            self.set_diff(self._current_diff, mode=self._mode, preserve_scroll=True)

    def set_diff(self, diff: DiffResult, mode: str = "readonly", preserve_scroll: bool = False) -> None:
        same_file = (self._current_diff is not None and self._current_diff.path == diff.path and self._mode == mode)
        old_vscroll = self.browser.verticalScrollBar().value() if (preserve_scroll and same_file) else 0
        self._current_diff = diff
        self._mode = mode

        th = get_theme()
        is_light = th["name"] == "light"
        mode_meta = {
            "unstaged": ("未暂存", *th["repo_pill_dirty"]),
            "staged": (
                "已暂存",
                "#1A7F37" if is_light else "#56D364",
                "#DAFBE1" if is_light else "#163822",
                "#82E09B" if is_light else "#26643A",
            ),
            "readonly": (
                "提交变更",
                "#0969DA" if is_light else "#79C0FF",
                "#DDF4FF" if is_light else "#183B5E",
                "#80CCFF" if is_light else "#2F6CA3",
            ),
        }.get(mode)
        if mode_meta:
            m_txt, m_fg, m_bg, m_bd = mode_meta
            self.mode_pill.setText(m_txt)
            self.mode_pill.setStyleSheet(
                f"QLabel {{ background:{m_bg}; color:{m_fg}; border:1px solid {m_bd}; border-radius:9px; "
                f"padding:1px 8px; font-size:11px; font-weight:bold; }}"
            )
            self.mode_pill.setVisible(True)
        else:
            self.mode_pill.setVisible(False)

        norm_p = diff.path.replace("\\", "/")
        if "/" in norm_p:
            dir_p, name_p = norm_p.rsplit("/", 1)
            dir_col = "#6E7781" if is_light else "#848E9C"
            self.file_label.setText(
                f"<span style='color:{dir_col};'>{html.escape(dir_p)}/</span>"
                f"<b style='color:{th['text_primary']};'>{html.escape(name_p)}</b>"
            )
        else:
            self.file_label.setText(f"<b style='color:{th['text_primary']};'>{html.escape(norm_p)}</b>")
        self.full_btn.setVisible(diff.is_truncated)

        added = sum(1 for h in diff.hunks for ln in h.lines if ln.origin == "+")
        removed = sum(1 for h in diff.hunks for ln in h.lines if ln.origin == "-")
        self.added_pill.setText(f"+{added}")
        self.added_pill.setVisible(True)
        self.removed_pill.setText(f"-{removed}")
        self.removed_pill.setVisible(True)
        self.stats_label.setText(f"{len(diff.hunks)} 块")

        self.browser.setLineWrapMode(
            QTextBrowser.WidgetWidth if self.wrap_chk.isChecked() else QTextBrowser.NoWrap
        )
        self.browser.setHtml(self._render_html(diff, mode))
        # 切换新文件时复位横向与纵向滚动条，避免残留横向偏移导致内容不靠左
        self.browser.horizontalScrollBar().setValue(0)
        if preserve_scroll and same_file and old_vscroll > 0:
            sb = self.browser.verticalScrollBar()
            sb.setValue(min(old_vscroll, sb.maximum()))
        else:
            self.browser.verticalScrollBar().setValue(0)

    def _render_html(self, diff: DiffResult, mode: str) -> str:
        th = get_theme()
        if diff.is_binary:
            msg = diff.raw_preview_text or diff.header_text or "二进制文件已更改（不显示文本 Diff）"
            return (
                f"<div style='padding:20px; color:{th['dirty_accent']}; font-family:\"Microsoft YaHei UI\";'>"
                f"<b>二进制文件：</b><pre>{html.escape(msg)}</pre></div>"
            )

        if not diff.hunks:
            info = diff.raw_preview_text or diff.header_text or "无文本内容差异（可能是权限变更、空文件或重命名）"
            return (
                f"<div style='padding:20px; color:{th['text_muted']}; font-family:\"Microsoft YaHei UI\";'>"
                f"<pre style='white-space:pre-wrap;'>{html.escape(info)}</pre></div>"
            )

        wrap_css = "white-space:pre-wrap; word-break:break-all;" if self.wrap_chk.isChecked() else "white-space:pre;"
        parts = [
            "<html><head><style>"
            f"body {{ background-color:{th['diff_bg']}; color:{th['diff_fg']}; margin:0; padding:0; "
            "       font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei UI', monospace; font-size:13px; }"
            "a.btn-stage { color:#FFFFFF; background-color:#1F6FEB; text-decoration:none; "
            "              padding:2px 8px; font-family:'Microsoft YaHei UI'; font-size:12px; font-weight:bold; }"
            "a.btn-unstage { color:#FFFFFF; background-color:#6E40C9; text-decoration:none; "
            "                padding:2px 8px; font-family:'Microsoft YaHei UI'; font-size:12px; font-weight:bold; }"
            "a.btn-discard { color:#FFFFFF; background-color:#CF222E; text-decoration:none; "
            "                padding:2px 8px; font-family:'Microsoft YaHei UI'; font-size:12px; }"
            "</style></head><body>"
        ]

        if diff.is_truncated:
            parts.append(
                f"<div style='background:{th['diff_warn_bg']}; color:{th['diff_warn_fg']}; padding:6px 12px; "
                "font-family:\"Microsoft YaHei UI\"; font-size:12px;'>"
                f"提示：当前文件 Diff 共 {diff.total_lines} 行，为保持流畅仅预览前部内容；"
                "可点击右上角「加载完整 Diff」查看全部。</div>"
            )

        can_patch = (not diff.is_untracked) and bool(diff.raw_header_bytes)

        # 注意：在 Qt QTextDocument 引擎中，将 Hunk 头部单独成表、代码区单独成表，
        # 并给两列行号设置显式 HTML width="48"、代码列设置 width="100%"，
        # 才能彻底避免 <td colspan='3'> 导致行号列被拉宽、代码不从最左侧开始的问题。
        for h_idx, hunk in enumerate(diff.hunks):
            action_html = ""
            if can_patch and mode == "unstaged":
                action_html = (
                    f"<a class='btn-stage' href='stage:{h_idx}'>＋ 暂存此块</a>&nbsp;&nbsp;"
                    f"<a class='btn-discard' href='discard:{h_idx}'>✕ 丢弃此块</a>&nbsp;&nbsp;&nbsp;"
                )
            elif can_patch and mode == "staged":
                action_html = (
                    f"<a class='btn-unstage' href='unstage:{h_idx}'>－ 取消暂存此块</a>&nbsp;&nbsp;&nbsp;"
                )

            hunk_td_style = (
                f"background-color:{th['diff_hunk_bg']}; color:{th['diff_hunk_fg']}; "
                "padding:5px 10px; font-weight:bold; white-space:pre;"
            )
            parts.append(
                f"<table width='100%' cellspacing='0' cellpadding='0' border='0'><tr>"
                f"<td align='left' style='{hunk_td_style}'>{action_html}{html.escape(hunk.header)}</td>"
                f"</tr></table>"
            )

            parts.append("<table width='100%' cellspacing='0' cellpadding='0' border='0'>")
            for ln in hunk.lines:
                old_s = str(ln.old_lineno) if ln.old_lineno is not None else "&nbsp;"
                new_s = str(ln.new_lineno) if ln.new_lineno is not None else "&nbsp;"
                if ln.origin == "+":
                    ln_bg, ln_fg = th["diff_add_ln_bg"], th["diff_add_ln_fg"]
                    cd_bg, cd_fg = th["diff_add_bg"], th["diff_add_fg"]
                    prefix = "+"
                elif ln.origin == "-":
                    ln_bg, ln_fg = th["diff_del_ln_bg"], th["diff_del_ln_fg"]
                    cd_bg, cd_fg = th["diff_del_bg"], th["diff_del_fg"]
                    prefix = "-"
                elif ln.origin == "\\":
                    ln_bg, ln_fg = th["diff_ln_bg"], th["diff_ln_fg"]
                    cd_bg, cd_fg = th["diff_meta_bg"], th["diff_meta_fg"]
                    prefix = " "
                else:
                    ln_bg, ln_fg = th["diff_ln_bg"], th["diff_ln_fg"]
                    cd_bg, cd_fg = th["diff_bg"], th["diff_fg"]
                    prefix = " "

                escaped_code = (
                    html.escape(prefix + ln.text)
                    .replace("\t", "    ")
                    .replace("  ", "&nbsp;&nbsp;")
                )
                ln_style = (
                    f"background-color:{ln_bg}; color:{ln_fg}; text-align:right; "
                    "padding:2px 6px 2px 4px; font-size:12px;"
                )
                cd_style = (
                    f"background-color:{cd_bg}; color:{cd_fg}; text-align:left; "
                    f"padding:2px 10px; {wrap_css}"
                )
                parts.append(
                    f"<tr>"
                    f"<td width='48' align='right' style='{ln_style}'>{old_s}</td>"
                    f"<td width='48' align='right' style='{ln_style}'>{new_s}</td>"
                    f"<td width='100%' align='left' style='{cd_style}'>{escaped_code}</td>"
                    f"</tr>"
                )
            parts.append("</table>")

        parts.append("</body></html>")
        return "".join(parts)

    def _on_anchor_clicked(self, url: QUrl) -> None:
        if not self._current_diff:
            return
        spec = url.toString()
        if ":" not in spec:
            return
        action, idx_s = spec.split(":", 1)
        try:
            idx = int(idx_s)
        except ValueError:
            return
        if 0 <= idx < len(self._current_diff.hunks):
            hunk: DiffHunk = self._current_diff.hunks[idx]
            self.hunk_action_requested.emit(action, self._current_diff.raw_header_bytes, hunk)
