"""基于 QThreadPool 的异步后台任务调度器（带防抖序号避免快切脏数据覆盖）."""

import traceback
from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _WorkerSignals(QObject):
    finished = Signal(int, object)       # (ticket, result)
    failed = Signal(int, str, str)       # (ticket, short_error, detail_trace)


class _CallableTask(QRunnable):
    def __init__(self, ticket: int, fn: Callable[[], Any]):
        super().__init__()
        self.ticket = ticket
        self.fn = fn
        self.signals = _WorkerSignals()
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            res = self.fn()
            try:
                self.signals.finished.emit(self.ticket, res)
            except RuntimeError:
                pass
        except Exception as exc:
            try:
                self.signals.failed.emit(self.ticket, str(exc), traceback.format_exc())
            except RuntimeError:
                pass


class AsyncTaskManager(QObject):
    """按通道（channel）管理异步请求：同一通道只采纳最新一次 ticket 的返回结果."""

    busy_changed = Signal(bool, str)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        # 限制并发 git 子进程数，避免在超大仓库上同时抢占 .git/index.lock
        self.pool.setMaxThreadCount(4)
        self._next_ticket = 1
        self._channel_latest: Dict[str, int] = {}
        self._active_tasks: Dict[int, _CallableTask] = {}

    def submit(
        self,
        fn: Callable[[], Any],
        on_success: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str, str], None]] = None,
        channel: Optional[str] = None,
        description: str = "",
        priority: int = 0,
    ) -> int:
        ticket = self._next_ticket
        self._next_ticket += 1
        if channel:
            self._channel_latest[channel] = ticket

        task = _CallableTask(ticket, fn)
        self._active_tasks[ticket] = task
        if description:
            self.busy_changed.emit(True, description)

        def _handle_ok(t_id: int, result: Any) -> None:
            self._active_tasks.pop(t_id, None)
            if not self._active_tasks:
                self.busy_changed.emit(False, "")
            if channel and self._channel_latest.get(channel) != t_id:
                return
            if on_success:
                on_success(result)

        def _handle_err(t_id: int, err_msg: str, tb: str) -> None:
            self._active_tasks.pop(t_id, None)
            if not self._active_tasks:
                self.busy_changed.emit(False, "")
            if channel and self._channel_latest.get(channel) != t_id:
                return
            if on_error:
                on_error(err_msg, tb)

        task.signals.finished.connect(_handle_ok)
        task.signals.failed.connect(_handle_err)
        self.pool.start(task, priority)
        return ticket
