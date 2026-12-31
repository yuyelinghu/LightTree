"""多仓库批量操作（Fetch / Pull / Push）结果汇总弹窗."""

from dataclasses import dataclass
from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..theme import get_theme


@dataclass
class BatchItemResult:
    repo_path: str
    repo_name: str
    success: bool
    skipped: bool
    elapsed_s: float
    summary: str
    raw_output: str


class BatchResultDialog(QDialog):
    """展示批量 Fetch / Pull / Push 每个仓库的执行结果与完整输出明细."""

    def __init__(
        self,
        op_title: str,
        results: List[BatchItemResult],
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"批量操作结果 — {op_title}")
        self.resize(820, 500)
        self._results = results

        th = get_theme()
        ok_cnt = sum(1 for r in results if r.success and not r.skipped)
        skip_cnt = sum(1 for r in results if r.skipped)
        fail_cnt = sum(1 for r in results if not r.success)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        hdr = QLabel(
            f"<b>{op_title}</b> 执行完毕：共 {len(results)} 个仓库  —  "
            f"<span style='color:{th['status_badges']['A'][0]};'>成功 {ok_cnt}</span>"
            + (f"  |  <span style='color:{th['text_muted']};'>跳过 {skip_cnt}</span>" if skip_cnt else "")
            + (f"  |  <span style='color:{th['status_badges']['D'][0]};'>失败 {fail_cnt}</span>" if fail_cnt else "")
        )
        hdr.setStyleSheet("font-size: 13px;")
        root.addWidget(hdr)

        split = QSplitter(Qt.Vertical, self)

        self.table = QTableWidget(len(results), 4, self)
        self.table.setHorizontalHeaderLabels(["状态", "仓库", "耗时", "结果摘要"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        h_hdr = self.table.horizontalHeader()
        h_hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h_hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h_hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        h_hdr.setSectionResizeMode(3, QHeaderView.Stretch)

        for row, r in enumerate(results):
            if r.skipped:
                st_txt, st_col = "⏭ 跳过", th["text_muted"]
            elif r.success:
                st_txt, st_col = "✅ 成功", th["status_badges"]["A"][0]
            else:
                st_txt, st_col = "❌ 失败", th["status_badges"]["D"][0]

            it_st = QTableWidgetItem(st_txt)
            it_st.setForeground(QColor(st_col))
            it_repo = QTableWidgetItem(r.repo_name)
            it_repo.setToolTip(r.repo_path)
            it_time = QTableWidgetItem(f"{r.elapsed_s:.1f}s")
            it_sum = QTableWidgetItem(r.summary)
            if not r.success:
                it_sum.setForeground(QColor(th["status_badges"]["D"][0]))

            self.table.setItem(row, 0, it_st)
            self.table.setItem(row, 1, it_repo)
            self.table.setItem(row, 2, it_time)
            self.table.setItem(row, 3, it_sum)

        self.table.currentCellChanged.connect(self._on_row_changed)
        split.addWidget(self.table)

        self.detail_box = QPlainTextEdit(self)
        self.detail_box.setReadOnly(True)
        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.Monospace)
        self.detail_box.setFont(font)
        split.addWidget(self.detail_box)

        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 4)
        root.addWidget(split, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("PrimaryButton")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)

        if results:
            # 若有失败项默认定位到第一个失败项方便直接排查
            first_fail = next((i for i, r in enumerate(results) if not r.success), 0)
            self.table.selectRow(first_fail)

    def _on_row_changed(self, row: int, _c: int, _pr: int, _pc: int) -> None:
        if 0 <= row < len(self._results):
            r = self._results[row]
            self.detail_box.setPlainText(
                f"仓库路径: {r.repo_path}\n"
                f"结果摘要: {r.summary}\n"
                f"{'─' * 56}\n"
                f"{r.raw_output or '(无控制台文本输出)'}"
            )
