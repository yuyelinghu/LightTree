"""LightTree 核心数据模型."""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class RepoSummary:
    """仓库概览状态（用于左侧多仓库列表展示）."""
    path: str
    name: str
    branch: str = ""
    upstream: str = ""
    ahead: int = 0
    behind: int = 0
    staged_count: int = 0
    unstaged_count: int = 0
    is_valid: bool = True
    error: str = ""


@dataclass
class FileChange:
    """工作区或暂存区的单个文件变更条目."""
    path: str
    orig_path: str = ""       # 重命名/复制时的原路径
    index_status: str = "."   # 暂存区状态: M, A, D, R, C, U, .
    worktree_status: str = "."  # 工作区状态: M, D, ?, U, .
    is_untracked: bool = False
    is_conflicted: bool = False

    @property
    def is_staged(self) -> bool:
        return self.index_status not in (".", "?", " ")

    @property
    def is_unstaged(self) -> bool:
        return self.is_untracked or self.worktree_status not in (".", " ")

    @property
    def display_path(self) -> str:
        if self.orig_path:
            return f"{self.orig_path} → {self.path}"
        return self.path


@dataclass
class RepoStatus:
    """一次 git status 解析得到的完整仓库工作区快照."""
    branch: str = "(detached)"
    oid: str = ""
    upstream: str = ""
    ahead: int = 0
    behind: int = 0
    staged: List[FileChange] = field(default_factory=list)
    unstaged: List[FileChange] = field(default_factory=list)
    is_merging: bool = False
    merge_head_short: str = ""
    merge_msg: str = ""


@dataclass
class DiffLine:
    """Diff 块中的单行内容."""
    origin: str          # '+', '-', ' ', '\\'
    text: str            # 解码后的文本（不含末尾换行）
    raw_bytes: bytes     # 原始字节（含末尾换行，供精确构造补丁）
    old_lineno: Optional[int] = None
    new_lineno: Optional[int] = None


@dataclass
class DiffHunk:
    """单个 @@ ... @@ 代码块（支持独立暂存/取消暂存/丢弃）."""
    header: str          # 例如 @@ -10,6 +10,8 @@ func()
    raw_header: bytes    # 原始头部行字节（含换行）
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: List[DiffLine] = field(default_factory=list)

    def to_patch_bytes(self, file_header_bytes: bytes) -> bytes:
        """将该 Hunk 与文件头拼接为可直接交给 git apply 的原始补丁字节."""
        chunks = [file_header_bytes, self.raw_header]
        for ln in self.lines:
            chunks.append(ln.raw_bytes)
        patch = b"".join(chunks)
        if not patch.endswith(b"\n"):
            patch += b"\n"
        return patch


@dataclass
class DiffResult:
    """单个文件的 Diff 解析结果."""
    path: str
    is_binary: bool = False
    is_untracked: bool = False
    is_truncated: bool = False
    total_lines: int = 0
    header_text: str = ""
    raw_header_bytes: bytes = b""
    hunks: List[DiffHunk] = field(default_factory=list)
    raw_preview_text: str = ""


@dataclass
class RefLabel:
    """提交节点挂载的引用标签（本地分支/远端分支/Tag/HEAD）."""
    name: str
    kind: str  # "head_branch", "local", "remote", "tag", "head"


@dataclass
class CommitNode:
    """提交历史节点及拓扑图布局数据."""
    oid: str
    short_oid: str
    parents: List[str]
    author_name: str
    author_email: str
    date_str: str
    subject: str
    refs: List[RefLabel] = field(default_factory=list)

    # 由 graph_layout 计算填充的泳道绘制信息:
    lane: int = 0
    color_idx: int = 0
    # passing_lanes: 当前行贯穿通过的活跃泳道 [(lane_idx, color_idx), ...]
    passing_lanes: List[Tuple[int, int]] = field(default_factory=list)
    # edges_to_next: 从当前行连向下一行的边 [(from_lane, to_lane, color_idx), ...]
    edges_to_next: List[Tuple[int, int, int]] = field(default_factory=list)
    max_lanes: int = 1


@dataclass
class CommitDetail:
    """单次提交的完整元信息与变更文件列表."""
    oid: str
    author_name: str
    author_email: str
    date_str: str
    parents: List[str]
    full_message: str
    files: List[Tuple[str, str]] = field(default_factory=list)  # [(status, path), ...]


@dataclass
class BranchInfo:
    """分支信息."""
    name: str
    is_current: bool = False
    is_remote: bool = False
    upstream: str = ""
    ahead: int = 0
    behind: int = 0
    short_oid: str = ""
    subject: str = ""


@dataclass
class StashEntry:
    """Stash 记录."""
    ref: str       # stash@{0}
    branch: str
    message: str
    date_str: str


@dataclass
class RemoteInfo:
    """Git 远端仓库配置项（git remote -v）."""
    name: str
    fetch_url: str = ""
    push_url: str = ""
