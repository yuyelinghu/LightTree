"""醒目的顶部悬浮通知横幅（Toast Banner）与 Git 命令输出日志查看器."""

import html
import re
import time
from dataclasses import dataclass
from typing import List, Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..theme import get_theme


@dataclass
class GitLogRecord:
    timestamp: str
    repo_name: str
    title: str
    success: bool
    output: str


class ToastBanner(QFrame):
    """悬浮在主窗口顶部中央的高辨识度操作状态与结果提示卡片."""

    view_detail_requested = Signal()

    STYLES = {
        "running": (
            "#15293E",  # 背景
            "#2B7CD3",  # 边框
            "#79C0FF",  # 标题色
            "#D0E4F7",  # 正文色
        ),
        "success": (
            "#163322",
            "#2EA043",
            "#7EE787",
            "#D2F4D8",
        ),
        "error": (
            "#3D1A1D",
            "#F85149",
            "#FF9492",
            "#FFDCD7",
        ),
    }

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("ToastBanner")
        self.setFixedWidth(560)
        self.setAttribute(Qt.WA_StyledBackground, True)

        self._opacity_eff = QGraphicsOpacityEffect(self)
        self._opacity_eff.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity_eff)

        self._fade_anim = QPropertyAnimation(self._opacity_eff, b"opacity", self)
        self._fade_anim.setDuration(350)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fade_anim.finished.connect(self._on_fade_finished)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._start_fade_out)

        self._pending_duration_ms = 0

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 11, 12, 11)
        root.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)

        self.lbl_title = QLabel("")
        t_font = QFont("Microsoft YaHei UI", 11)
        t_font.setBold(True)
        self.lbl_title.setFont(t_font)
        text_col.addWidget(self.lbl_title)

        self.lbl_detail = QLabel("")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setStyleSheet("font-size: 12px;")
        text_col.addWidget(self.lbl_detail)

        root.addLayout(text_col, 1)

        self.btn_detail = QPushButton("查看输出")
        self.btn_detail.setCursor(Qt.PointingHandCursor)
        self.btn_detail.setFixedHeight(26)
        self.btn_detail.clicked.connect(self.view_detail_requested.emit)
        root.addWidget(self.btn_detail)

        self.btn_close = QPushButton("✕")
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.clicked.connect(self.hide_immediately)
        root.addWidget(self.btn_close)

        self.hide()

    def show_toast(
        self,
        kind: str,
        title: str,
        detail: str = "",
        duration_ms: int = 5000,
        has_output: bool = True,
    ) -> None:
        self._hide_timer.stop()
        self._fade_anim.stop()
        self._opacity_eff.setOpacity(1.0)

        th = get_theme()
        toast_map = th["toast_styles"]
        bg, border, title_fg, body_fg = toast_map.get(kind, toast_map["running"])
        is_light = th["name"] == "light"
        btn_bg = "rgba(0, 0, 0, 0.06)" if is_light else "rgba(255, 255, 255, 0.10)"
        btn_bd = "rgba(0, 0, 0, 0.18)" if is_light else "rgba(255, 255, 255, 0.22)"
        btn_hv = "rgba(0, 0, 0, 0.12)" if is_light else "rgba(255, 255, 255, 0.22)"
        btn_fg = "#1F2328" if is_light else "#FFFFFF"
        self.setStyleSheet(
            f"""
            QFrame#ToastBanner {{
                background-color: {bg};
                border: 2px solid {border};
                border-radius: 8px;
            }}
            QPushButton {{
                background-color: {btn_bg};
                color: {btn_fg};
                border: 1px solid {btn_bd};
                border-radius: 4px;
                padding: 2px 8px;
            }}
            QPushButton:hover {{
                background-color: {btn_hv};
            }}
            """
        )
        self.lbl_title.setStyleSheet(f"color: {title_fg}; background: transparent; border: none;")
        self.lbl_detail.setStyleSheet(f"color: {body_fg}; background: transparent; border: none;")

        self.lbl_title.setText(title)
        self.lbl_detail.setText(detail)
        self.lbl_detail.setVisible(bool(detail))
        self.btn_detail.setVisible(has_output)
        self.btn_close.setVisible(kind != "running")

        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()

        self._pending_duration_ms = duration_ms
        if duration_ms > 0:
            self._hide_timer.start(duration_ms)

    def reposition(self) -> None:
        p = self.parentWidget()
        if not p:
            return
        w = min(580, max(380, p.width() - 80))
        self.setFixedWidth(w)
        self.adjustSize()
        x = (p.width() - self.width()) // 2
        y = 48
        self.move(max(12, x), y)

    def enterEvent(self, event) -> None:
        # 鼠标悬停时暂停自动消失
        if self._hide_timer.isActive():
            self._hide_timer.stop()
        if self._fade_anim.state() == QPropertyAnimation.Running:
            self._fade_anim.stop()
            self._opacity_eff.setOpacity(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._pending_duration_ms > 0 and self.isVisible():
            self._hide_timer.start(2200)
        super().leaveEvent(event)

    def hide_immediately(self) -> None:
        self._hide_timer.stop()
        self._fade_anim.stop()
        self.hide()

    def _start_fade_out(self) -> None:
        self._fade_anim.setStartValue(1.0)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _on_fade_finished(self) -> None:
        if self._opacity_eff.opacity() <= 0.05:
            self.hide()


_DIFFSTAT_RE = re.compile(r"^(.+?\s+\|\s+\d+\s+)(\+*)(-*)\s*$")


def _clean_console_lines(raw_text: str) -> List[str]:
    """清洗 Git 控制台输出中的 \\r 进度覆盖碎片与多余首尾空行，保持清爽整齐."""
    if not raw_text:
        return []
    cleaned: List[str] = []
    for raw_ln in raw_text.replace("\r\n", "\n").split("\n"):
        if "\r" in raw_ln:
            # 模拟终端回车覆盖，只保留最后一个非空段
            segs = [s for s in raw_ln.split("\r") if s.strip()]
            ln = segs[-1] if segs else ""
        else:
            ln = raw_ln
        cleaned.append(ln.rstrip())
    # 合并连续多余空行（最多保留 1 行）
    result: List[str] = []
    prev_empty = False
    for ln in cleaned:
        is_empty = (ln.strip() == "")
        if is_empty and prev_empty:
            continue
        result.append(ln)
        prev_empty = is_empty
    return result


class CommandLogDialog(QDialog):
    """查看近期 Pull / Push / Fetch / Merge / Commit 等 Git 命令结构化与语义高亮输出."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Git 操作输出日志")
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = min(1180, max(920, avail.width() - 80))
            h = min(720, max(560, avail.height() - 80))
            self.resize(w, h)
        else:
            self.resize(1180, 720)
        self._records: List[GitLogRecord] = []
        self._filtered_indices: List[int] = []
        self._current_record: Optional[GitLogRecord] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        split = QSplitter(Qt.Horizontal, self)

        # ================== 左侧：筛选 + 历史操作列表 ==================
        left_pane = QWidget(self)
        l_layout = QVBoxLayout(left_pane)
        l_layout.setContentsMargins(0, 0, 4, 0)
        l_layout.setSpacing(6)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("筛选仓库或操作名称...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._rebuild_list)
        filter_row.addWidget(self.search_edit, 1)

        self.only_fail_chk = QCheckBox("仅失败")
        self.only_fail_chk.toggled.connect(self._rebuild_list)
        filter_row.addWidget(self.only_fail_chk)
        l_layout.addLayout(filter_row)

        self.list_widget = QListWidget(self)
        self.list_widget.setSpacing(2)
        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        l_layout.addWidget(self.list_widget, 1)

        split.addWidget(left_pane)

        # ================== 右侧：结构化头部卡片 + 语义高亮日志区 ==================
        right_pane = QWidget(self)
        r_layout = QVBoxLayout(right_pane)
        r_layout.setContentsMargins(4, 0, 0, 0)
        r_layout.setSpacing(6)

        # 1) 结构化头部卡片
        self.meta_card = QFrame(right_pane)
        self.meta_card.setObjectName("LogMetaCard")
        mc_layout = QVBoxLayout(self.meta_card)
        mc_layout.setContentsMargins(12, 9, 12, 9)
        mc_layout.setSpacing(5)

        top_line = QHBoxLayout()
        top_line.setSpacing(8)
        self.lbl_badge = QLabel("就绪")
        self.lbl_badge.setFixedHeight(22)
        top_line.addWidget(self.lbl_badge)

        self.lbl_op_title = QLabel("未选择操作记录")
        self.lbl_op_title.setMinimumWidth(0)
        self.lbl_op_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top_line.addWidget(self.lbl_op_title, 1)

        self.wrap_chk = QCheckBox("自动换行")
        self.wrap_chk.setChecked(False)
        self.wrap_chk.setToolTip("关闭自动换行可让文件路径与统计数字严格纵向对齐")
        self.wrap_chk.toggled.connect(self._rerender_current)
        top_line.addWidget(self.wrap_chk)

        self.btn_copy = QPushButton("📋 复制输出")
        self.btn_copy.setFixedHeight(24)
        self.btn_copy.clicked.connect(self._on_copy_output)
        top_line.addWidget(self.btn_copy)
        mc_layout.addLayout(top_line)

        self.lbl_meta_sub = QLabel("在左侧选择任意一条历史操作查看清晰排版后的控制台输出")
        self.lbl_meta_sub.setMinimumWidth(0)
        self.lbl_meta_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        mc_layout.addWidget(self.lbl_meta_sub)

        r_layout.addWidget(self.meta_card)

        # 2) 语义高亮控制台视图
        self.output_browser = QTextBrowser(right_pane)
        self.output_browser.setOpenLinks(False)
        self.output_browser.setReadOnly(True)
        font = QFont("Consolas", 11)
        font.setStyleHint(QFont.Monospace)
        self.output_browser.setFont(font)
        r_layout.addWidget(self.output_browser, 1)

        split.addWidget(right_pane)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 8)
        split.setSizes([310, 850])
        root.addWidget(split, 1)

        # 底部操作栏
        btn_row = QHBoxLayout()
        self.lbl_total = QLabel("共 0 条记录")
        btn_row.addWidget(self.lbl_total)
        btn_row.addStretch(1)

        btn_clear = QPushButton("清空记录")
        btn_clear.clicked.connect(self.clear_records)
        btn_row.addWidget(btn_clear)

        btn_close = QPushButton("关闭")
        btn_close.setObjectName("PrimaryButton")
        btn_close.clicked.connect(self.close)
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)

        self.apply_theme()

    def apply_theme(self) -> None:
        th = get_theme()
        self.meta_card.setStyleSheet(
            f"QFrame#LogMetaCard {{ background-color: {th['surface_bar']}; "
            f"border: 1px solid {th['border_bar']}; border-radius: 6px; }}"
            "QFrame#LogMetaCard QCheckBox { background: transparent; border: none; }"
        )
        self.lbl_op_title.setStyleSheet(
            f"color: {th['text_strong']}; font-weight: bold; font-size: 15px; background: transparent; border: none;"
        )
        self.lbl_meta_sub.setStyleSheet(
            f"color: {th['text_muted']}; font-size: 13px; background: transparent; border: none;"
        )
        self.lbl_total.setStyleSheet(f"color: {th['text_muted']}; font-size: 12px;")
        self.output_browser.setStyleSheet(
            f"QTextBrowser {{ background-color: {th['diff_bg']}; border: 1px solid {th['border_bar']}; "
            "border-radius: 6px; padding: 2px; }"
        )
        self._rebuild_list(keep_current=True)
        self._rerender_current()

    def add_record(self, repo_name: str, title: str, success: bool, output: str) -> None:
        ts = time.strftime("%H:%M:%S")
        rec = GitLogRecord(
            timestamp=ts,
            repo_name=repo_name,
            title=title,
            success=success,
            output=output.strip() or "(无控制台文本输出)",
        )
        self._records.insert(0, rec)
        self._records = self._records[:80]
        self._rebuild_list(keep_current=False)

    def clear_records(self) -> None:
        self._records.clear()
        self._filtered_indices.clear()
        self._current_record = None
        self.list_widget.clear()
        self.lbl_total.setText("共 0 条记录")
        self._rerender_current()

    def _rebuild_list(self, _arg=None, keep_current: bool = False) -> None:
        prev_rec = self._current_record if keep_current else None
        kw = self.search_edit.text().strip().lower()
        only_fail = self.only_fail_chk.isChecked()
        th = get_theme()

        self._filtered_indices = []
        self.list_widget.blockSignals(True)
        self.list_widget.clear()

        select_row = 0
        for idx, rec in enumerate(self._records):
            if only_fail and rec.success:
                continue
            if kw and (kw not in rec.repo_name.lower()) and (kw not in rec.title.lower()) and (kw not in rec.output.lower()):
                continue
            self._filtered_indices.append(idx)
            icon = "✅" if rec.success else "❌"
            item = QListWidgetItem(f"{icon}  {rec.title}\n     📁 {rec.repo_name}   ·   🕒 {rec.timestamp}")
            if not rec.success:
                item.setForeground(QColor(th["status_badges"]["D"][0]))
            self.list_widget.addItem(item)
            if prev_rec is rec:
                select_row = len(self._filtered_indices) - 1

        self.list_widget.blockSignals(False)
        self.lbl_total.setText(f"显示 {len(self._filtered_indices)} / 共 {len(self._records)} 条记录")

        if self._filtered_indices:
            self.list_widget.setCurrentRow(select_row)
            self._on_row_changed(select_row)
        else:
            self._current_record = None
            self._rerender_current()

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._filtered_indices):
            self._current_record = self._records[self._filtered_indices[row]]
        else:
            self._current_record = None
        self._rerender_current()

    def _on_copy_output(self) -> None:
        if not self._current_record:
            return
        QGuiApplication.clipboard().setText(self._current_record.output)
        self.btn_copy.setText("✓ 已复制")
        QTimer.singleShot(1400, lambda: self.btn_copy.setText("📋 复制输出"))

    def _rerender_current(self) -> None:
        th = get_theme()
        r = self._current_record
        if r is None:
            self.lbl_badge.setText("空")
            self.lbl_badge.setStyleSheet(
                f"background-color: {th['border_bar']}; color: {th['text_muted']}; "
                "border-radius: 4px; padding: 2px 8px; font-weight: bold; font-size: 11px;"
            )
            self.lbl_op_title.setText("暂无日志记录")
            self.lbl_meta_sub.setText("执行 Pull / Push / Fetch / Merge / Commit 后，详细输出会按条记录在这里")
            self.btn_copy.setEnabled(False)
            self.output_browser.setHtml(
                f"<div style='padding:32px; color:{th['text_subtle']}; font-family:\"Microsoft YaHei UI\";'>"
                "暂无可显示的输出内容</div>"
            )
            return

        self.btn_copy.setEnabled(True)
        lines = _clean_console_lines(r.output)
        if r.success:
            fg_b, bg_b, bd_b = th["repo_pill_ahead"]
            self.lbl_badge.setText("✅ 成功")
        else:
            fg_b, bg_b, bd_b = th["repo_pill_invalid"]
            self.lbl_badge.setText("❌ 失败")
        self.lbl_badge.setStyleSheet(
            f"background-color: {bg_b}; color: {fg_b}; border: 1px solid {bd_b}; "
            "border-radius: 4px; padding: 1px 9px; font-weight: bold; font-size: 12px;"
        )
        self.lbl_op_title.setText(r.title)
        self.lbl_meta_sub.setText(
            f"📁 仓库: {r.repo_name}     |     🕒 时间: {r.timestamp}     |     📄 共 {len(lines)} 行输出"
        )

        self.output_browser.setLineWrapMode(
            QTextBrowser.WidgetWidth if self.wrap_chk.isChecked() else QTextBrowser.NoWrap
        )
        wrap_css = "white-space: pre-wrap; word-break: break-all;" if self.wrap_chk.isChecked() else "white-space: pre;"
        self.output_browser.setHtml(self._render_log_html(lines, wrap_css))

    def _render_log_html(self, lines: List[str], wrap_css: str) -> str:
        th = get_theme()
        is_light = th["name"] == "light"
        col_err_fg = "#CF222E" if is_light else "#FF8B88"
        col_err_bg = "#FFF1F0" if is_light else "#361A1D"
        col_warn_fg = "#9A6700" if is_light else "#E2C08D"
        col_warn_bg = "#FFF8C5" if is_light else "#332918"
        col_ok_fg = "#1A7F37" if is_light else "#7EE787"
        col_info_fg = "#0969DA" if is_light else "#79C0FF"
        col_sec_bg = "#EEF3F8" if is_light else "#232A36"
        col_sec_fg = "#0550AE" if is_light else "#9CDCFE"
        col_add = "#1A7F37" if is_light else "#73C991"
        col_del = "#CF222E" if is_light else "#F14C4C"

        parts = [
            "<html><head><style>"
            f"body {{ background-color:{th['diff_bg']}; color:{th['diff_fg']}; margin:0; padding:2px 0; "
            "       font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei UI', monospace; font-size:14px; }}"
            "table.log-tbl { width:100%; border-collapse:collapse; }"
            "</style></head><body><table class='log-tbl' cellspacing='0' cellpadding='0'>"
        ]

        for idx, ln in enumerate(lines, start=1):
            low = ln.lower()
            stripped = ln.strip()
            td_bg = th["diff_bg"]
            td_fg = th["diff_fg"]
            td_extra = ""
            content_html = ""

            if any(k in low for k in ("fatal:", "error:", "conflict", "abort", "[失败]", "rejected", "failed")):
                td_bg, td_fg, td_extra = col_err_bg, col_err_fg, "font-weight:bold;"
            elif any(k in low for k in ("warning:", "hint:", "⚠️")):
                td_bg, td_fg = col_warn_bg, col_warn_fg
            elif stripped.startswith("[") and stripped.endswith("]") and len(stripped) > 2:
                td_bg, td_fg, td_extra = col_sec_bg, col_sec_fg, "font-weight:bold;"
            elif any(k in low for k in ("already up to date", "already up-to-date", "everything up-to-date", "fast-forward", "[成功]", "* [new branch]", "* [new tag]")):
                td_fg = col_ok_fg
            elif stripped.startswith(("From ", "Updating ", "Merge made by", "To ")) or " -> " in ln:
                td_fg = col_info_fg
            else:
                m = _DIFFSTAT_RE.match(ln)
                if m:
                    prefix_h = html.escape(m.group(1))
                    plus_h = f"<span style='color:{col_add}; font-weight:bold;'>{html.escape(m.group(2))}</span>" if m.group(2) else ""
                    minus_h = f"<span style='color:{col_del}; font-weight:bold;'>{html.escape(m.group(3))}</span>" if m.group(3) else ""
                    content_html = prefix_h + plus_h + minus_h

            if not content_html:
                content_html = html.escape(ln) if ln else "&nbsp;"

            ln_style = (
                f"width:46px; text-align:right; padding:4px 10px 4px 6px; font-size:13px; "
                f"color:{th['diff_ln_fg']}; background-color:{th['diff_ln_bg']};"
            )
            txt_style = (
                f"padding:4px 12px; font-size:14px; background-color:{td_bg}; color:{td_fg}; "
                f"{td_extra} {wrap_css}"
            )
            parts.append(
                f"<tr><td style='{ln_style}'>{idx}</td><td style='{txt_style}'>{content_html}</td></tr>"
            )

        parts.append("</table></body></html>")
        return "".join(parts)


def _diagnose_git_error(raw_msg: str) -> tuple:
    """根据常见 Git 报错输出提炼 (简明中文原因, 建议解决办法)."""
    low = (raw_msg or "").lower()
    if "overwritten by merge" in low or "overwritten by checkout" in low or "would be overwritten" in low:
        return (
            "本地有未提交的修改会被本次操作覆盖，Git 已中止以保护你的代码",
            "建议先「提交」改动，或点击顶部「📦 贮藏」暂存当前修改后再重新执行。",
        )
    if "conflict" in low or "automatic merge failed" in low or "merge conflict" in low:
        return (
            "存在代码合并冲突，需要人工确认冲突位置",
            "请切回「工作区」处理标红的 [U] 冲突文件（或右键选择采用 Ours / Theirs），解决后点击「提交」完成合并。",
        )
    if "index.lock" in low or "another git process" in low:
        return (
            "仓库锁文件 (.git/index.lock) 正被占用",
            "请确认没有其他 Git 客户端/终端正在操作该仓库；若确认无进程运行，可手动删除对应 .git/index.lock 后重试。",
        )
    if "non-fast-forward" in low or "fetch first" in low or "[rejected]" in low:
        return (
            "远端分支已有更新的提交，当前推送被服务器拒绝",
            "请先点击「⬇️ Pull」拉取并合并远端最新提交，再重新执行「⬆️ Push」。",
        )
    if "no upstream branch" in low or "has no upstream" in low:
        return (
            "当前本地分支尚未关联远端跟踪分支",
            "请点击顶部「⬆️ Push」按提示自动关联到 origin/<当前分支>。",
        )
    if any(k in low for k in ("could not resolve host", "failed to connect", "timed out", "unable to access", "connection refused")):
        return (
            "无法连接到 Git 服务器（网络或代理异常）",
            "请检查公司内网 / VPN 连接或 Git 代理设置后重试。",
        )
    if any(k in low for k in ("authentication failed", "permission denied", "403", "401", "access denied")):
        return (
            "身份认证失败或没有该分支的写入权限",
            "请检查 Git 凭据管理器中的账号密码/Token，或确认目标分支是否开启了保护限制。",
        )
    if "needs merge" in low or "unmerged" in low or "未解决的冲突" in raw_msg:
        return (
            "工作区当前存在尚未解决的冲突文件，阻塞了后续操作",
            "请先在「工作区」右键处理标红的 [U] 冲突文件（或点击「中止合并」），再继续操作。",
        )
    if "安全拦截" in raw_msg:
        return (
            "已触发嵌套子仓库安全保护拦截",
            "请直接在左上角仓库列表中选中对应的嵌套子仓库再执行操作。",
        )
    return (
        "Git 命令执行返回异常，请查看下方详细控制台输出定位具体原因",
        "可点击左下角「📋 复制错误信息」发给同事排查，或打开「操作日志」查看上下文。",
    )


class GitErrorDialog(QDialog):
    """结构化、可滚动、语义高亮的 Git 操作失败 / 冲突提示窗口（替代难读的原生 QMessageBox）."""

    def __init__(
        self,
        title: str,
        raw_message: str,
        repo_name: str = "",
        is_warning: bool = False,
        on_open_log=None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(min(960, max(760, avail.width() - 100)), min(620, max(480, avail.height() - 100)))
        else:
            self.resize(960, 620)
        self.setMinimumSize(620, 380)
        self._raw_message = (raw_message or "").strip() or "(无详细错误输出)"
        self._on_open_log = on_open_log

        th = get_theme()
        is_light = th["name"] == "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # 1) 顶部醒目诊断卡片
        card = QFrame(self)
        card.setObjectName("ErrDiagCard")
        if is_warning:
            card_bg = "#FFF8E6" if is_light else "#362A17"
            card_bd = "#D4A72C" if is_light else "#C98A2C"
            title_fg = "#9A6700" if is_light else "#FFD984"
            icon_s = "⚠️"
        else:
            card_bg = "#FFF1F0" if is_light else "#381B1E"
            card_bd = "#CF222E" if is_light else "#D9534F"
            title_fg = "#A40E26" if is_light else "#FF9492"
            icon_s = "❌"

        card.setStyleSheet(
            f"QFrame#ErrDiagCard {{ background-color: {card_bg}; border: 1px solid {card_bd}; border-radius: 7px; }}"
        )
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(14, 10, 14, 10)
        c_layout.setSpacing(5)

        repo_suffix = f"  [{repo_name}]" if repo_name else ""
        lbl_hdr = QLabel(f"{icon_s}  {title}{repo_suffix}")
        lbl_hdr.setStyleSheet(
            f"color: {title_fg}; font-size: 14px; font-weight: bold; background: transparent; border: none;"
        )
        c_layout.addWidget(lbl_hdr)

        reason, suggestion = _diagnose_git_error(self._raw_message)
        lbl_reason = QLabel(f"原因：{reason}")
        lbl_reason.setWordWrap(True)
        lbl_reason.setStyleSheet(
            f"color: {th['text_strong']}; font-size: 13px; font-weight: bold; background: transparent; border: none;"
        )
        c_layout.addWidget(lbl_reason)

        lbl_tip = QLabel(f"建议：{suggestion}")
        lbl_tip.setWordWrap(True)
        lbl_tip.setStyleSheet(
            f"color: {th['text_primary']}; font-size: 13px; background: transparent; border: none;"
        )
        c_layout.addWidget(lbl_tip)

        root.addWidget(card)

        # 2) 中间标题与换行开关
        mid_row = QHBoxLayout()
        lbl_detail = QLabel("Git 原始错误输出明细（可拖选复制）：")
        lbl_detail.setStyleSheet(f"color: {th['text_muted']}; font-size: 12px; font-weight: bold;")
        mid_row.addWidget(lbl_detail, 1)

        self.wrap_chk = QCheckBox("自动换行")
        self.wrap_chk.setChecked(True)
        self.wrap_chk.toggled.connect(self._render_body)
        mid_row.addWidget(self.wrap_chk)
        root.addLayout(mid_row)

        # 3) 可滚动语义高亮控制台输出区
        self.browser = QTextBrowser(self)
        self.browser.setOpenLinks(False)
        self.browser.setReadOnly(True)
        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.Monospace)
        self.browser.setFont(font)
        self.browser.setStyleSheet(
            f"QTextBrowser {{ background-color: {th['diff_bg']}; border: 1px solid {th['border_bar']}; "
            "border-radius: 6px; padding: 2px; }"
        )
        root.addWidget(self.browser, 1)

        # 4) 底部操作按钮栏
        btn_row = QHBoxLayout()
        self.btn_copy = QPushButton("📋 复制错误信息")
        self.btn_copy.clicked.connect(self._on_copy)
        btn_row.addWidget(self.btn_copy)

        if self._on_open_log is not None:
            btn_log = QPushButton("打开完整操作日志")
            btn_log.clicked.connect(self._on_open_full_log)
            btn_row.addWidget(btn_log)

        btn_row.addStretch(1)

        btn_ok = QPushButton("我知道了")
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.setMinimumWidth(100)
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        root.addLayout(btn_row)

        self._render_body()

    def _render_body(self) -> None:
        lines = _clean_console_lines(self._raw_message)
        self.browser.setLineWrapMode(
            QTextBrowser.WidgetWidth if self.wrap_chk.isChecked() else QTextBrowser.NoWrap
        )
        wrap_css = "white-space: pre-wrap; word-break: break-all;" if self.wrap_chk.isChecked() else "white-space: pre;"
        # 复用 CommandLogDialog 同一套高质量语义高亮排版
        helper = CommandLogDialog._render_log_html
        self.browser.setHtml(helper(self, lines, wrap_css))

    def _on_copy(self) -> None:
        QGuiApplication.clipboard().setText(self._raw_message)
        self.btn_copy.setText("✓ 已复制")
        QTimer.singleShot(1400, lambda: self.btn_copy.setText("📋 复制错误信息"))

    def _on_open_full_log(self) -> None:
        self.accept()
        if self._on_open_log:
            self._on_open_log()


def summarize_git_output(action_kind: str, raw_output: str) -> str:
    """将 Git 原始英文输出提炼为一眼看懂的中文+关键统计摘要."""
    txt = (raw_output or "").strip()
    lower = txt.lower()

    if action_kind == "pull":
        if "already up to date" in lower or "already up-to-date" in lower:
            return "当前分支已是最新，远端没有新提交 (Already up to date)"
        for ln in reversed(txt.splitlines()):
            if "changed" in ln and ("insertion" in ln or "deletion" in ln or "file" in ln):
                return f"已同步远端更新：{ln.strip()}"
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        return lines[-1][:120] if lines else "已拉取最新代码"

    if action_kind == "push":
        if "everything up-to-date" in lower:
            return "远端已是最新状态，无需重复推送 (Everything up-to-date)"
        for ln in reversed(txt.splitlines()):
            if "->" in ln:
                return f"已推送到远端：{ln.strip()}"
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        return lines[-1][:120] if lines else "已成功推送到远端仓库"

    if action_kind == "fetch":
        lines = [l.strip() for l in txt.splitlines() if l.strip() and not l.startswith("From ")]
        if not lines or txt == "Fetch 完成":
            return "已刷新远端引用，远端暂无新增分支或提交"
        return f"已更新 {len(lines)} 条远端分支/标签引用（点击「查看输出」看明细）"

    if action_kind == "merge":
        if "already up to date" in lower or "already up-to-date" in lower:
            return "当前分支已包含目标分支的全部提交，无需合并 (Already up to date)"
        for ln in reversed(txt.splitlines()):
            if "changed" in ln and ("insertion" in ln or "deletion" in ln or "file" in ln):
                return f"合并完成：{ln.strip()}"
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        return lines[-1][:120] if lines else "分支合并完成"

    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    return lines[0][:120] if lines else "操作已完成"
