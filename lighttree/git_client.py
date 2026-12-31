"""原生 git.exe 进程调用与输出解析引擎.

设计要点：
- Windows 下统一加 CREATE_NO_WINDOW，防止弹窗闪烁；
- 统一附加 `-c core.quotepath=false`，确保中文文件名原样输出；
- Diff 字节流逐行优先 UTF-8 解码，失败回退 GB18030，兼容游戏工程中 UTF-8/GBK 混存源码；
- 保留原始字节以支持 Hunk 级 `git apply --cached` / `git apply -R` 精确打补丁。
"""

import os
import re
import subprocess
import sys
import time
from typing import List, Optional, Tuple

from .graph_layout import compute_commit_graph
from .models import (
    BranchInfo,
    CommitDetail,
    CommitNode,
    DiffHunk,
    DiffLine,
    DiffResult,
    FileChange,
    RefLabel,
    RemoteInfo,
    RepoStatus,
    RepoSummary,
    StashEntry,
)

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")

# 只读查询类子命令：强制设置 GIT_OPTIONAL_LOCKS=0，防止后台刷新抢占 .git/index.lock 导致 stash/commit/merge 静默失败
_READONLY_GIT_SUBCMDS = {
    "status",
    "diff",
    "diff-index",
    "diff-tree",
    "log",
    "show",
    "rev-parse",
    "rev-list",
    "for-each-ref",
    "ls-files",
    "ls-tree",
    "cat-file",
    "describe",
    "check-attr",
    "config",
}


def decode_bytes_smart(data: bytes) -> str:
    """优先 UTF-8（含去 BOM），失败自动回退 GB18030，绝不因编码异常崩溃."""
    if not data:
        return ""
    try:
        text = data.decode("utf-8")
        if text.startswith("\ufeff"):
            text = text[1:]
        return text
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


class GitError(Exception):
    """Git 命令返回非零退出码时的可控错误（仅用于后台任务内部捕获并回传给 UI）."""

    def __init__(self, cmd: List[str], returncode: int, stderr: str):
        super().__init__(stderr or f"git exited with code {returncode}")
        self.cmd = cmd
        self.returncode = returncode
        self.stderr = stderr


class GitClient:
    """面向单个或任意路径的原生 Git CLI 封装."""

    def __init__(self, git_executable: str = "git"):
        self.git_exe = git_executable

    def run_raw(
        self,
        repo_path: str,
        args: List[str],
        input_bytes: Optional[bytes] = None,
        check: bool = True,
        timeout: int = 120,
    ) -> Tuple[int, bytes, str, float]:
        """执行 git 命令并返回 (returncode, stdout_bytes, stderr_str, elapsed_ms)."""
        cmd = [
            self.git_exe,
            "-c",
            "core.quotepath=false",
            "-c",
            "color.ui=false",
        ] + args

        env = os.environ.copy()
        # 禁止交互式终端卡死（如要求输入密码时立即报错而不是永久挂起）
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GCM_INTERACTIVE"] = "never"
        # 只读命令绝不抢占 .git/index.lock，避免与 stash/commit/merge 等写操作并发撞锁
        subcmd = args[0] if args else ""
        is_readonly = (
            subcmd in _READONLY_GIT_SUBCMDS
            or (subcmd == "stash" and len(args) >= 2 and args[1] in ("list", "show"))
            or (subcmd == "branch" and ("--merged" in args or "--list" in args or "-v" in args))
            or (subcmd == "remote" and (len(args) == 1 or args[1] in ("-v", "get-url", "show")))
        )
        if is_readonly:
            env["GIT_OPTIONAL_LOCKS"] = "0"

        t0 = time.perf_counter()
        run_kwargs = dict(
            cwd=repo_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
            env=env,
            timeout=timeout,
        )
        if input_bytes is not None:
            run_kwargs["input"] = input_bytes
        else:
            # Windows 无控制台窗口 (--windowed / pythonw.exe) 下必须显式绑定 DEVNULL，
            # 否则 git stash push 等内部派发子进程的命令继承无效 stdin 句柄会静默返回 code 1
            run_kwargs["stdin"] = subprocess.DEVNULL

        proc = subprocess.run(cmd, **run_kwargs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        stderr_str = decode_bytes_smart(proc.stderr).strip()
        if check and proc.returncode != 0:
            stdout_str = decode_bytes_smart(proc.stdout).strip()
            combined = "\n".join(p for p in (stderr_str, stdout_str) if p)
            raise GitError(cmd, proc.returncode, combined)
        return proc.returncode, proc.stdout, stderr_str, elapsed_ms

    def run_text(
        self,
        repo_path: str,
        args: List[str],
        check: bool = True,
        timeout: int = 120,
    ) -> Tuple[str, float]:
        _, out_bytes, _, ms = self.run_raw(repo_path, args, check=check, timeout=timeout)
        return decode_bytes_smart(out_bytes), ms

    # ------------------------------------------------------------------
    # 仓库发现与状态读取
    # ------------------------------------------------------------------

    def resolve_repo_root(self, path: str) -> Optional[str]:
        """返回给定路径所属的 Git 顶层工作目录，非 Git 仓库返回 None."""
        if not path or not os.path.isdir(path):
            return None
        code, out, _, _ = self.run_raw(
            path, ["rev-parse", "--show-toplevel"], check=False, timeout=10
        )
        if code != 0:
            return None
        root = decode_bytes_smart(out).strip()
        return os.path.normpath(root) if root else None

    def discover_related_repos(self, repo_root: str) -> List[str]:
        """自动向上追溯最外层父 Git 仓库，并向下递归扫描多级嵌套子仓库（支持符号链接/目录联接）."""
        if not repo_root or not os.path.isdir(repo_root):
            return []

        skip_names = {
            ".git", ".svn", ".hg", ".vs", ".vscode", ".idea", ".venv", ".claude", ".agents", ".local",
            "node_modules", "Build", "Binaries", "Bin64", "Bin32", "Intermediate", "Saved",
            "DerivedDataCache", "obj", "out", "dist", "target", "__pycache__", "auto_generated",
        }

        def has_git_marker(d: str) -> bool:
            return os.path.exists(os.path.join(d, ".git"))

        norm_start = os.path.normpath(repo_root)

        # 1. 向上追溯最外层包含 .git 的祖先仓库（例如从 Source 追溯到 F:\MiniGame_universe）
        anchor = norm_start
        cur = os.path.dirname(norm_start)
        while cur and os.path.dirname(cur) != cur:
            if has_git_marker(cur):
                anchor = cur
            cur = os.path.dirname(cur)

        found: List[str] = []
        visited_real = set()

        def scan_tree(directory: str, depth: int, max_depth: int) -> None:
            if depth > max_depth:
                return
            try:
                rp = os.path.realpath(directory).lower()
            except OSError:
                return
            if rp in visited_real:
                return
            visited_real.add(rp)

            if has_git_marker(directory):
                found.append(os.path.normpath(directory))

            if depth >= max_depth:
                return

            try:
                with os.scandir(directory) as it:
                    for entry in it:
                        name = entry.name
                        if name in skip_names or name.startswith("."):
                            continue
                        try:
                            is_dir = entry.is_dir(follow_symlinks=True)
                        except OSError:
                            continue
                        if is_dir:
                            # 注意：即使当前目录已是 Git 仓库也不停止递归，因为内部可能还有嵌套子仓
                            # （例如 MiniGame_universe -> AssetRuntime -> CommonResource）
                            scan_tree(entry.path, depth + 1, max_depth)
            except OSError:
                pass

        # 从最外层父 Git 仓（或用户所选总目录）向下扫描 4 层
        # 足以覆盖: MiniGame(0) -> AssetRuntime(1) -> CommonResource(2) -> Script(3)
        # 以及:     MiniGame(0) -> Source(1) -> Core(2) -> RainbowEngine(3) -> Editor(4)
        scan_tree(anchor, 0, 4)

        unique = {}
        for p in found:
            unique[p.lower()] = p
        return [unique[k] for k in sorted(unique.keys())]

    def _resolve_git_dir(self, repo_path: str) -> str:
        """解析仓库的真实 .git 元数据目录（兼容普通目录与 worktree/submodule 的 .git 指针文件）."""
        dot_git = os.path.join(repo_path, ".git")
        if os.path.isdir(dot_git):
            return dot_git
        if os.path.isfile(dot_git):
            try:
                with open(dot_git, "r", encoding="utf-8", errors="replace") as f:
                    first = f.readline().strip()
                if first.startswith("gitdir:"):
                    rel = first[len("gitdir:"):].strip()
                    return rel if os.path.isabs(rel) else os.path.normpath(os.path.join(repo_path, rel))
            except OSError:
                pass
        return dot_git

    def get_status(
        self,
        repo_path: str,
        show_all_untracked: bool = False,
        detect_renames: bool = True,
    ) -> Tuple[RepoStatus, float]:
        """使用 `git status --porcelain=v2 --branch -z` 高速解析大仓库工作区变更."""
        u_flag = "-uall" if show_all_untracked else "-unormal"
        cmd_args = ["status", "--porcelain=v2", "--branch", "-z", u_flag]
        if not detect_renames:
            cmd_args.append("--no-renames")
        _, raw, _, ms = self.run_raw(
            repo_path,
            cmd_args,
            timeout=60,
        )
        status = RepoStatus()
        tokens = raw.split(b"\x00")
        i = 0
        n = len(tokens)
        while i < n:
            tok = tokens[i]
            i += 1
            if not tok:
                continue
            line = decode_bytes_smart(tok)

            if line.startswith("# "):
                if line.startswith("# branch.head "):
                    head = line[len("# branch.head "):].strip()
                    status.branch = "(游离 HEAD)" if head == "(detached)" else head
                elif line.startswith("# branch.oid "):
                    status.oid = line[len("# branch.oid "):].strip()
                elif line.startswith("# branch.upstream "):
                    status.upstream = line[len("# branch.upstream "):].strip()
                elif line.startswith("# branch.ab "):
                    # 例如: # branch.ab +2 -1
                    parts = line[len("# branch.ab "):].split()
                    for p in parts:
                        if p.startswith("+"):
                            status.ahead = int(p[1:])
                        elif p.startswith("-"):
                            status.behind = int(p[1:])
            elif line.startswith("1 "):
                # 普通修改: 1 <XY> <sub> <mH> <mI> <mW> <hH> <hI> <path>
                parts = line.split(" ", 8)
                if len(parts) >= 9:
                    xy = parts[1]
                    path = parts[8]
                    fc = FileChange(
                        path=path,
                        index_status=xy[0],
                        worktree_status=xy[1],
                    )
                    if fc.is_staged:
                        status.staged.append(fc)
                    if fc.is_unstaged:
                        status.unstaged.append(fc)
            elif line.startswith("2 "):
                # 重命名/复制: 2 <XY> <sub> <mH> <mI> <mW> <hH> <hI> <X><score> <path>\0<origPath>
                parts = line.split(" ", 9)
                orig_path = ""
                if i < n:
                    orig_path = decode_bytes_smart(tokens[i])
                    i += 1
                if len(parts) >= 10:
                    xy = parts[1]
                    path = parts[9]
                    fc = FileChange(
                        path=path,
                        orig_path=orig_path,
                        index_status=xy[0],
                        worktree_status=xy[1],
                    )
                    if fc.is_staged:
                        status.staged.append(fc)
                    if fc.is_unstaged:
                        status.unstaged.append(fc)
            elif line.startswith("u "):
                # 合并冲突: u <XY> <sub> <m1> <m2> <m3> <mW> <h1> <h2> <h3> <path>
                parts = line.split(" ", 10)
                if len(parts) >= 11:
                    xy = parts[1]
                    path = parts[10]
                    fc = FileChange(
                        path=path,
                        index_status=xy[0],
                        worktree_status=xy[1],
                        is_conflicted=True,
                    )
                    status.unstaged.append(fc)
            elif line.startswith("? "):
                path = line[2:]
                fc = FileChange(
                    path=path,
                    index_status="?",
                    worktree_status="?",
                    is_untracked=True,
                )
                status.unstaged.append(fc)

        # 检测是否正处于 Merge 进行中状态 (.git/MERGE_HEAD)
        git_dir = self._resolve_git_dir(repo_path)
        merge_head_file = os.path.join(git_dir, "MERGE_HEAD")
        if os.path.isfile(merge_head_file):
            status.is_merging = True
            try:
                with open(merge_head_file, "r", encoding="utf-8", errors="replace") as f:
                    status.merge_head_short = f.readline().strip()[:10]
            except OSError:
                pass
            merge_msg_file = os.path.join(git_dir, "MERGE_MSG")
            if os.path.isfile(merge_msg_file):
                try:
                    with open(merge_msg_file, "rb") as f:
                        raw_msg = decode_bytes_smart(f.read())
                    # 过滤掉以 # 开头的注释提示行
                    clean_lines = [ln for ln in raw_msg.splitlines() if not ln.lstrip().startswith("#")]
                    status.merge_msg = "\n".join(clean_lines).strip()
                except OSError:
                    pass

        return status, ms

    def get_repo_summary(self, repo_path: str) -> RepoSummary:
        name = os.path.basename(os.path.normpath(repo_path)) or repo_path
        parent_name = os.path.basename(os.path.dirname(os.path.normpath(repo_path)))
        display_name = f"{name} ({parent_name})" if parent_name else name
        if not os.path.isdir(repo_path):
            return RepoSummary(path=repo_path, name=display_name, is_valid=False, error="目录不存在")
        try:
            st, _ = self.get_status(repo_path, show_all_untracked=False, detect_renames=False)
            return RepoSummary(
                path=repo_path,
                name=display_name,
                branch=st.branch,
                upstream=st.upstream,
                ahead=st.ahead,
                behind=st.behind,
                staged_count=len(st.staged),
                unstaged_count=len(st.unstaged),
                is_valid=True,
            )
        except Exception as exc:
            return RepoSummary(path=repo_path, name=display_name, is_valid=False, error=str(exc))

    # ------------------------------------------------------------------
    # Diff 获取与 Hunk 解析
    # ------------------------------------------------------------------

    def get_file_diff(
        self,
        repo_path: str,
        file_path: str,
        staged: bool = False,
        is_untracked: bool = False,
        context_lines: int = 3,
        max_lines: int = 2500,
    ) -> DiffResult:
        """获取工作区或暂存区单个文件的 Diff 并解析为可独立操作的 Hunk 列表."""
        if is_untracked and not staged:
            return self._build_untracked_preview(repo_path, file_path, max_lines=max_lines)

        args = ["diff", f"-U{context_lines}"]
        if staged:
            args.append("--cached")
        args.extend(["--", file_path])

        _, raw, _, _ = self.run_raw(repo_path, args, check=False)
        return self._parse_unified_diff(file_path, raw, max_lines=max_lines)

    def get_commit_file_diff(
        self,
        repo_path: str,
        commit_oid: str,
        file_path: str,
        max_lines: int = 3000,
    ) -> DiffResult:
        """获取某次历史提交中指定文件的 Diff（只读浏览无需保留每行 raw_bytes，节省一半内存）."""
        # 使用 git show <oid> --format= -U3 -- <file> 兼容根提交与普通提交
        _, raw, _, _ = self.run_raw(
            repo_path,
            ["show", "-m", "--first-parent", "--format=", "-U3", commit_oid, "--", file_path],
            check=False,
        )
        return self._parse_unified_diff(file_path, raw, max_lines=max_lines, keep_raw_bytes=False)

    def _build_untracked_preview(self, repo_path: str, file_path: str, max_lines: int) -> DiffResult:
        full_path = os.path.join(repo_path, file_path)
        res = DiffResult(path=file_path, is_untracked=True)
        if not os.path.isfile(full_path):
            res.raw_preview_text = f"(目录或特殊条目: {file_path})"
            return res
        try:
            size = os.path.getsize(full_path)
            with open(full_path, "rb") as f:
                sample = f.read(min(size, 512 * 1024))
            if b"\x00" in sample[:8192]:
                res.is_binary = True
                res.raw_preview_text = f"二进制未跟踪文件 ({size:,} 字节)"
                return res
            raw_lines = sample.splitlines(keepends=True)
            res.total_lines = len(raw_lines)
            if len(raw_lines) > max_lines or size > 512 * 1024:
                res.is_truncated = True
                raw_lines = raw_lines[:max_lines]

            hunk = DiffHunk(
                header=f"@@ -0,0 +1,{len(raw_lines)} @@ (未跟踪新文件)",
                raw_header=b"",
                old_start=0,
                old_count=0,
                new_start=1,
                new_count=len(raw_lines),
            )
            for idx, rb in enumerate(raw_lines, start=1):
                txt = decode_bytes_smart(rb).rstrip("\r\n")
                hunk.lines.append(
                    DiffLine(origin="+", text=txt, raw_bytes=b"+" + rb, old_lineno=None, new_lineno=idx)
                )
            res.hunks.append(hunk)
            return res
        except OSError as exc:
            res.raw_preview_text = f"无法读取文件: {exc}"
            return res

    def _parse_unified_diff(
        self,
        file_path: str,
        raw: bytes,
        max_lines: int,
        keep_raw_bytes: bool = True,
    ) -> DiffResult:
        res = DiffResult(path=file_path)
        if not raw:
            return res

        raw_lines = raw.splitlines(keepends=True)
        res.total_lines = len(raw_lines)

        header_bytes_list: List[bytes] = []
        header_text_list: List[str] = []
        current_hunk: Optional[DiffHunk] = None
        old_ln = 0
        new_ln = 0
        parsed_line_count = 0

        for rb in raw_lines:
            line_str = decode_bytes_smart(rb).rstrip("\r\n")

            if current_hunk is None:
                if line_str.startswith("Binary files ") or line_str.startswith("GIT binary patch"):
                    res.is_binary = True
                    res.header_text = "\n".join(header_text_list + [line_str])
                    return res

                m = HUNK_HEADER_RE.match(line_str)
                if m:
                    res.raw_header_bytes = b"".join(header_bytes_list) if keep_raw_bytes else b""
                    res.header_text = "\n".join(header_text_list)
                    old_start = int(m.group(1))
                    old_count = int(m.group(2)) if m.group(2) is not None else 1
                    new_start = int(m.group(3))
                    new_count = int(m.group(4)) if m.group(4) is not None else 1
                    current_hunk = DiffHunk(
                        header=line_str,
                        raw_header=rb if keep_raw_bytes else b"",
                        old_start=old_start,
                        old_count=old_count,
                        new_start=new_start,
                        new_count=new_count,
                    )
                    res.hunks.append(current_hunk)
                    old_ln = old_start
                    new_ln = new_start
                else:
                    if keep_raw_bytes:
                        header_bytes_list.append(rb)
                    header_text_list.append(line_str)
                continue

            # 已进入 Hunk 区域：检查是否遇到下一个 Hunk 或新的 diff --git 段
            m = HUNK_HEADER_RE.match(line_str)
            if m:
                if max_lines > 0 and parsed_line_count >= max_lines:
                    res.is_truncated = True
                    break
                old_start = int(m.group(1))
                old_count = int(m.group(2)) if m.group(2) is not None else 1
                new_start = int(m.group(3))
                new_count = int(m.group(4)) if m.group(4) is not None else 1
                current_hunk = DiffHunk(
                    header=line_str,
                    raw_header=rb if keep_raw_bytes else b"",
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                )
                res.hunks.append(current_hunk)
                old_ln = old_start
                new_ln = new_start
                continue

            if line_str.startswith("diff --git "):
                # submodule 或多段输出，停止当前文件解析
                break

            parsed_line_count += 1
            if max_lines > 0 and parsed_line_count > max_lines:
                res.is_truncated = True
                break

            line_raw = rb if keep_raw_bytes else b""
            prefix = line_str[0] if line_str else " "
            content = line_str[1:] if line_str else ""
            if prefix == "+":
                current_hunk.lines.append(
                    DiffLine(origin="+", text=content, raw_bytes=line_raw, old_lineno=None, new_lineno=new_ln)
                )
                new_ln += 1
            elif prefix == "-":
                current_hunk.lines.append(
                    DiffLine(origin="-", text=content, raw_bytes=line_raw, old_lineno=old_ln, new_lineno=None)
                )
                old_ln += 1
            elif prefix == "\\":
                # \ No newline at end of file
                current_hunk.lines.append(
                    DiffLine(origin="\\", text=line_str, raw_bytes=line_raw, old_lineno=None, new_lineno=None)
                )
            else:
                current_hunk.lines.append(
                    DiffLine(origin=" ", text=content, raw_bytes=line_raw, old_lineno=old_ln, new_lineno=new_ln)
                )
                old_ln += 1
                new_ln += 1

        if not res.hunks and header_text_list:
            res.header_text = "\n".join(header_text_list)
            res.raw_header_bytes = b"".join(header_bytes_list) if keep_raw_bytes else b""

        return res

    # ------------------------------------------------------------------
    # 工作区操作：暂存 / 取消暂存 / 丢弃 / Hunk 操作 / 提交
    # ------------------------------------------------------------------

    def stage_files(self, repo_path: str, paths: List[str]) -> None:
        if not paths:
            return
        # 分批执行避免 Windows 命令行超长
        for i in range(0, len(paths), 50):
            chunk = paths[i : i + 50]
            self.run_raw(repo_path, ["add", "-A", "--"] + chunk)

    def unstage_files(self, repo_path: str, paths: List[str]) -> None:
        if not paths:
            return
        # 兼容尚无任何提交的空仓库（HEAD 不存在时回退到 rm --cached）
        code, _, _, _ = self.run_raw(repo_path, ["rev-parse", "--verify", "HEAD"], check=False)
        for i in range(0, len(paths), 50):
            chunk = paths[i : i + 50]
            if code == 0:
                self.run_raw(repo_path, ["reset", "HEAD", "--"] + chunk)
            else:
                self.run_raw(repo_path, ["rm", "--cached", "-r", "--"] + chunk)

    def discard_files(self, repo_path: str, changes: List[FileChange]) -> None:
        tracked_paths: List[str] = []
        untracked_paths: List[str] = []
        for fc in changes:
            if fc.is_untracked:
                untracked_paths.append(fc.path)
            else:
                tracked_paths.append(fc.path)

        for i in range(0, len(tracked_paths), 50):
            chunk = tracked_paths[i : i + 50]
            self.run_raw(repo_path, ["checkout", "--"] + chunk)

        for p in untracked_paths:
            full = os.path.join(repo_path, p)
            if os.path.isfile(full) or os.path.islink(full):
                os.remove(full)
            elif os.path.isdir(full):
                self.run_raw(repo_path, ["clean", "-fd", "--", p])

    def apply_hunk(
        self,
        repo_path: str,
        file_header_bytes: bytes,
        hunk: DiffHunk,
        action: str,
    ) -> None:
        """对单个代码块执行操作:
        - action == 'stage':   git apply --cached
        - action == 'unstage': git apply --cached --reverse
        - action == 'discard': git apply --reverse
        """
        patch_bytes = hunk.to_patch_bytes(file_header_bytes)
        args = ["apply", "--whitespace=nowarn", "--unidiff-zero"]
        if action == "stage":
            args.append("--cached")
        elif action == "unstage":
            args.extend(["--cached", "--reverse"])
        elif action == "discard":
            args.append("--reverse")
        else:
            raise ValueError(f"Unknown hunk action: {action}")

        self.run_raw(repo_path, args, input_bytes=patch_bytes)

    def commit(self, repo_path: str, message: str, amend: bool = False) -> str:
        args = ["commit", "-F", "-"]
        if amend:
            args.append("--amend")
        _, out, _, _ = self.run_raw(repo_path, args, input_bytes=message.encode("utf-8"))
        return decode_bytes_smart(out).strip()

    def get_last_commit_message(self, repo_path: str) -> str:
        code, out, _, _ = self.run_raw(repo_path, ["log", "-1", "--format=%B"], check=False)
        if code != 0:
            return ""
        return decode_bytes_smart(out).strip()

    # ------------------------------------------------------------------
    # 提交历史、分支、远端与 Stash
    # ------------------------------------------------------------------

    def get_commit_log(
        self,
        repo_path: str,
        max_count: int = 500,
        all_branches: bool = False,
        search_query: str = "",
        extra_ref: str = "",
    ) -> Tuple[List[CommitNode], float]:
        """读取提交历史并计算拓扑分支图泳道."""
        fmt = "%H%x1f%h%x1f%P%x1f%an%x1f%ae%x1f%ad%x1f%D%x1f%s"
        args = [
            "log",
            "--topo-order",
            f"--max-count={max_count}",
            "--date=format:%Y-%m-%d %H:%M",
            f"--format={fmt}",
        ]
        if all_branches:
            args.extend(["--branches", "--tags", "--remotes", "HEAD"])
        else:
            refs = ["HEAD"]
            # 同时带上当前分支关联的 upstream（若存在），方便直观看到 ahead/behind 分叉
            code_u, up_raw, _, _ = self.run_raw(
                repo_path, ["rev-parse", "--abbrev-ref", "@{upstream}"], check=False, timeout=5
            )
            if code_u == 0:
                up_ref = decode_bytes_smart(up_raw).strip()
                if up_ref:
                    refs.append(up_ref)
            if extra_ref and extra_ref not in refs:
                refs.append(extra_ref)
            args.extend(refs)
        if search_query:
            q = search_query.strip()
            args.extend(["-i", f"--grep={q}"])

        code, raw, _, ms = self.run_raw(repo_path, args, check=False)
        if code != 0 or not raw:
            return [], ms

        text = decode_bytes_smart(raw)
        nodes: List[CommitNode] = []
        for line in text.splitlines():
            if not line.strip():
                continue
            parts = line.split("\x1f")
            if len(parts) < 8:
                continue
            oid, short_oid, parents_str, an, ae, ad, refs_str, subject = (
                parts[0],
                parts[1],
                parts[2],
                parts[3],
                parts[4],
                parts[5],
                parts[6],
                parts[7],
            )
            parents = parents_str.split() if parents_str.strip() else []
            refs = self._parse_decorations(refs_str)
            nodes.append(
                CommitNode(
                    oid=oid,
                    short_oid=short_oid,
                    parents=parents,
                    author_name=an,
                    author_email=ae,
                    date_str=ad,
                    subject=subject,
                    refs=refs,
                )
            )

        compute_commit_graph(nodes)
        return nodes, ms

    def _parse_decorations(self, refs_str: str) -> List[RefLabel]:
        if not refs_str.strip():
            return []
        labels: List[RefLabel] = []
        for item in refs_str.split(","):
            tok = item.strip()
            if not tok or tok.endswith("/HEAD"):
                continue
            if tok.startswith("HEAD -> "):
                labels.append(RefLabel(name=tok[len("HEAD -> "):], kind="head_branch"))
            elif tok == "HEAD":
                labels.append(RefLabel(name="HEAD", kind="head"))
            elif tok.startswith("tag: "):
                labels.append(RefLabel(name=tok[len("tag: "):], kind="tag"))
            elif "/" in tok:
                labels.append(RefLabel(name=tok, kind="remote"))
            else:
                labels.append(RefLabel(name=tok, kind="local"))
        return labels

    def get_commit_detail(self, repo_path: str, oid: str) -> CommitDetail:
        fmt = "%H%x1f%an%x1f%ae%x1f%ad%x1f%P%x1f%B%x00"
        _, raw, _, _ = self.run_raw(
            repo_path,
            [
                "show",
                "-m",
                "--first-parent",
                "--name-status",
                "--date=format:%Y-%m-%d %H:%M:%S",
                f"--format={fmt}",
                oid,
            ],
        )
        idx = raw.find(b"\x00")
        if idx == -1:
            header_part = decode_bytes_smart(raw)
            files_part = ""
        else:
            header_part = decode_bytes_smart(raw[:idx])
            files_part = decode_bytes_smart(raw[idx + 1 :])

        h_fields = header_part.split("\x1f", 5)
        while len(h_fields) < 6:
            h_fields.append("")

        files: List[Tuple[str, str]] = []
        for fl in files_part.splitlines():
            fl = fl.strip()
            if not fl:
                continue
            cols = fl.split("\t")
            if len(cols) >= 3 and cols[0].startswith(("R", "C")):
                files.append((cols[0][0], cols[2]))
            elif len(cols) >= 2:
                files.append((cols[0][0], cols[1]))

        return CommitDetail(
            oid=h_fields[0].strip() or oid,
            author_name=h_fields[1],
            author_email=h_fields[2],
            date_str=h_fields[3],
            parents=h_fields[4].split() if h_fields[4].strip() else [],
            full_message=h_fields[5].strip(),
            files=files,
        )

    def get_branches(self, repo_path: str) -> Tuple[List[BranchInfo], List[BranchInfo]]:
        """单次进程调用返回 (本地分支列表, 远端分支列表)，通过完整 refname 前缀区分避免额外派发 git remote."""
        fmt = "%(HEAD)|%(refname)|%(refname:short)|%(upstream:short)|%(upstream:track)|%(objectname:short)|%(contents:subject)"
        code, raw, _, _ = self.run_raw(
            repo_path,
            ["for-each-ref", f"--format={fmt}", "refs/heads", "refs/remotes"],
            check=False,
        )
        locals_list: List[BranchInfo] = []
        remotes_list: List[BranchInfo] = []
        if code != 0:
            return locals_list, remotes_list

        for line in decode_bytes_smart(raw).splitlines():
            if not line.strip():
                continue
            parts = line.split("|", 6)
            if len(parts) < 7:
                continue
            head_mark, full_ref, name, upstream, track, short_oid, subject = parts
            is_remote = full_ref.startswith("refs/remotes/")
            if is_remote and (full_ref.endswith("/HEAD") or "/" not in name):
                continue
            ahead = 0
            behind = 0
            if track:
                m_a = re.search(r"ahead (\d+)", track)
                m_b = re.search(r"behind (\d+)", track)
                if m_a:
                    ahead = int(m_a.group(1))
                if m_b:
                    behind = int(m_b.group(1))

            info = BranchInfo(
                name=name,
                is_current=(head_mark == "*"),
                is_remote=is_remote,
                upstream=upstream,
                ahead=ahead,
                behind=behind,
                short_oid=short_oid,
                subject=subject,
            )
            if is_remote:
                remotes_list.append(info)
            else:
                locals_list.append(info)

        return locals_list, remotes_list

    def checkout_branch(self, repo_path: str, branch_name: str, is_remote: bool = False) -> str:
        if is_remote and "/" in branch_name:
            # 例如 origin/feature -> 若本地已存在则切换，否则创建跟踪分支
            local_name = branch_name.split("/", 1)[1]
            code, _, _, _ = self.run_raw(
                repo_path, ["show-ref", "--verify", f"refs/heads/{local_name}"], check=False
            )
            if code == 0:
                txt, _ = self.run_text(repo_path, ["checkout", local_name])
            else:
                txt, _ = self.run_text(repo_path, ["checkout", "-b", local_name, "--track", branch_name])
            return txt
        txt, _ = self.run_text(repo_path, ["checkout", branch_name])
        return txt

    def create_branch(self, repo_path: str, new_name: str, checkout: bool = True, start_point: str = "") -> str:
        args = ["checkout", "-b", new_name] if checkout else ["branch", new_name]
        if start_point:
            args.append(start_point)
        txt, _ = self.run_text(repo_path, args)
        return txt

    def delete_branch(self, repo_path: str, branch_name: str, force: bool = False) -> str:
        flag = "-D" if force else "-d"
        txt, _ = self.run_text(repo_path, ["branch", flag, branch_name])
        return txt

    def get_merged_local_branches(self, repo_path: str) -> set:
        """返回已合并到当前 HEAD 的本地分支名集合."""
        rc, out, _err, _ = self.run_raw(
            repo_path,
            ["branch", "--merged", "HEAD", "--format=%(refname:short)"],
            check=False,
            timeout=15,
        )
        if rc != 0:
            return set()
        return {ln.strip() for ln in decode_bytes_smart(out).splitlines() if ln.strip()}

    def merge_branch(
        self,
        repo_path: str,
        target_ref: str,
        is_remote: bool = False,
        fetch_remote_first: bool = True,
        no_ff: bool = False,
        no_commit: bool = False,
        custom_message: str = "",
    ) -> str:
        """将指定分支或提交合并到当前分支（防止弹出终端编辑器挂起，并优雅识别合并冲突）."""
        git_dir = self._resolve_git_dir(repo_path)
        if os.path.isfile(os.path.join(git_dir, "MERGE_HEAD")):
            raise GitError(
                ["merge", target_ref],
                1,
                "当前仓库正处于上一次尚未完成的合并（Merge）状态！\n"
                "请先在「工作区」解决冲突并点击「提交」完成合并，或者点击顶部的「中止合并 (Abort)」放弃上次合并。",
            )

        logs: List[str] = []
        if is_remote and fetch_remote_first and "/" in target_ref:
            remote_name, remote_branch = target_ref.split("/", 1)
            _, f_out, f_err, _ = self.run_raw(
                repo_path, ["fetch", remote_name, remote_branch], timeout=180
            )
            f_txt = "\n".join(p for p in (decode_bytes_smart(f_out).strip(), f_err.strip()) if p)
            if f_txt:
                logs.append(f"[Fetch {target_ref}]\n{f_txt}")

        args = ["merge"]
        if no_ff:
            args.append("--no-ff")
        if no_commit:
            args.append("--no-commit")
        elif custom_message.strip():
            args.extend(["-m", custom_message.strip()])
        else:
            # 必须传 --no-edit，防止无窗口模式下 Git 拉起 vim/notepad 导致进程永久卡住
            args.append("--no-edit")
        args.append(target_ref)

        code, out_b, err_s, _ = self.run_raw(repo_path, args, check=False, timeout=300)
        out_s = decode_bytes_smart(out_b).strip()
        combined = "\n".join(p for p in (logs + [out_s, err_s]) if p).strip()

        if code != 0:
            has_merge_head = os.path.isfile(os.path.join(git_dir, "MERGE_HEAD"))
            if has_merge_head or "CONFLICT" in combined or "Automatic merge failed" in combined:
                return (
                    "__MERGE_CONFLICT__\n"
                    f"已开始合并 '{target_ref}'，但存在代码冲突需要处理：\n"
                    "• 无冲突的文件已自动暂存；\n"
                    "• 请在「工作区」处理标红的 [U] 冲突文件并暂存后点击「提交」完成合并；\n"
                    "• 若想随时放弃本次合并，点击工作区顶部的「中止合并 (Abort)」即可无损退回。\n\n"
                    + combined
                )
            if "overwritten by merge" in combined:
                raise GitError(
                    args,
                    code,
                    "当前工作区有未提交的本地修改会被合并覆盖，Git 已中止合并以保护你的修改：\n\n"
                    f"{combined}\n\n"
                    "建议：先提交或点击顶部「📦 贮藏更改」暂存当前修改，然后再执行合并。",
                )
            raise GitError(args, code, combined or f"合并 {target_ref} 失败")

        return combined or f"已成功将 {target_ref} 合并到当前分支"

    def merge_abort(self, repo_path: str) -> str:
        txt, _ = self.run_text(repo_path, ["merge", "--abort"])
        return txt or "已中止合并，工作区已恢复到合并前状态"

    def detect_recent_merged_refs(self, repo_path: str) -> List[str]:
        """从最近 25 条合并提交标题中智能提取曾合并过的分支名，供首次打开 Merge 弹窗时自动预填."""
        code, raw, _, _ = self.run_raw(
            repo_path, ["log", "-25", "--merges", "--format=%s"], check=False, timeout=5
        )
        if code != 0 or not raw:
            return []
        patterns = [
            re.compile(r"Merge remote-tracking branch '([^']+)'"),
            re.compile(r"Merge branch '([^']+)'"),
        ]
        found: List[str] = []
        for line in decode_bytes_smart(raw).splitlines():
            for pat in patterns:
                m = pat.search(line)
                if m:
                    ref = m.group(1).strip()
                    if ref.startswith("remotes/"):
                        ref = ref[len("remotes/"):]
                    if ref and ref not in found:
                        found.append(ref)
                    break
        return found[:6]

    def fetch(self, repo_path: str) -> str:
        _, out, err, _ = self.run_raw(repo_path, ["fetch", "--all", "--prune"], timeout=180)
        return (decode_bytes_smart(out) + "\n" + err).strip() or "Fetch 完成"

    def pull(self, repo_path: str, rebase: bool = False) -> str:
        args = ["pull", "--rebase"] if rebase else ["pull"]
        _, out, err, _ = self.run_raw(repo_path, args, timeout=300)
        return (decode_bytes_smart(out) + "\n" + err).strip() or "Pull 完成"

    def push(self, repo_path: str, set_upstream_branch: str = "") -> str:
        args = ["push"]
        if set_upstream_branch:
            args.extend(["-u", "origin", set_upstream_branch])
        _, out, err, _ = self.run_raw(repo_path, args, timeout=300)
        return (decode_bytes_smart(out) + "\n" + err).strip() or "Push 完成"

    # ------------------------------------------------------------------
    # 远端仓库（Remote）管理与网页链接转换
    # ------------------------------------------------------------------

    def get_remotes(self, repo_path: str) -> List[RemoteInfo]:
        code, raw, _, _ = self.run_raw(repo_path, ["remote", "-v"], check=False)
        if code != 0 or not raw:
            return []
        by_name = {}
        for line in decode_bytes_smart(raw).splitlines():
            parts = line.strip().split()
            if len(parts) < 2:
                continue
            name = parts[0]
            url = parts[1]
            kind = parts[2] if len(parts) >= 3 else "(fetch)"
            info = by_name.get(name)
            if info is None:
                info = RemoteInfo(name=name)
                by_name[name] = info
            if "push" in kind:
                info.push_url = url
            else:
                info.fetch_url = url
        for info in by_name.values():
            if not info.push_url:
                info.push_url = info.fetch_url
            if not info.fetch_url:
                info.fetch_url = info.push_url
        return [by_name[k] for k in sorted(by_name.keys())]

    def add_remote(self, repo_path: str, name: str, url: str) -> str:
        txt, _ = self.run_text(repo_path, ["remote", "add", name.strip(), url.strip()])
        return txt or f"已添加远端 {name}"

    def edit_remote(
        self,
        repo_path: str,
        old_name: str,
        new_name: str,
        new_fetch_url: str,
        new_push_url: str = "",
    ) -> str:
        old_name = old_name.strip()
        new_name = new_name.strip()
        new_fetch_url = new_fetch_url.strip()
        new_push_url = new_push_url.strip()
        cur_name = old_name
        if new_name and new_name != old_name:
            self.run_text(repo_path, ["remote", "rename", old_name, new_name])
            cur_name = new_name
        if new_fetch_url:
            self.run_text(repo_path, ["remote", "set-url", cur_name, new_fetch_url])
        if new_push_url and new_push_url != new_fetch_url:
            self.run_text(repo_path, ["remote", "set-url", "--push", cur_name, new_push_url])
        elif new_fetch_url:
            # 保持 push URL 与 fetch URL 一致
            self.run_raw(repo_path, ["remote", "set-url", "--push", cur_name, new_fetch_url], check=False)
        return f"已更新远端 {cur_name} 配置"

    def remove_remote(self, repo_path: str, name: str) -> str:
        txt, _ = self.run_text(repo_path, ["remote", "remove", name.strip()])
        return txt or f"已删除远端 {name}"

    def fetch_remote(self, repo_path: str, name: str) -> str:
        _, out, err, _ = self.run_raw(repo_path, ["fetch", name.strip(), "--prune"], timeout=180)
        return (decode_bytes_smart(out) + "\n" + err).strip() or f"已获取远端 {name}"

    def delete_remote_branch(self, repo_path: str, remote_branch_full: str) -> str:
        if "/" not in remote_branch_full:
            raise GitError(["push", "--delete"], 1, f"无效的远端分支名: {remote_branch_full}")
        remote_name, branch_name = remote_branch_full.split("/", 1)
        _, out, err, _ = self.run_raw(
            repo_path, ["push", remote_name, "--delete", branch_name], timeout=180
        )
        return (decode_bytes_smart(out) + "\n" + err).strip() or f"已删除远端分支 {remote_branch_full}"

    @staticmethod
    def remote_url_to_web_url(url: str) -> str:
        """将 Git HTTP/SSH 远端地址转换为可在浏览器中直接打开的 GitLab/GitHub 网页链接."""
        u = (url or "").strip()
        if not u:
            return ""
        # 去除认证前缀如 http://user:pass@host/...
        if u.startswith(("http://", "https://")):
            u = re.sub(r"^(https?://)[^@/]+@", r"\1", u)
        elif u.startswith("ssh://"):
            u = re.sub(r"^ssh://(?:[^@/]+@)?", "https://", u)
        elif "@" in u and ":" in u:
            # git@host:group/repo.git -> https://host/group/repo
            host_part, path_part = u.split("@", 1)[1].split(":", 1)
            u = f"https://{host_part}/{path_part.lstrip('/')}"
        if u.endswith(".git"):
            u = u[:-4]
        return u.rstrip("/")

    # ------------------------------------------------------------------
    # Stash 管理
    # ------------------------------------------------------------------

    def get_stashes(self, repo_path: str) -> List[StashEntry]:
        # 切勿传 --date=...，否则 Git 会把 %gd 从 stash@{0} 改写成截断秒数的 stash@{YYYY-MM-DD HH:MM} 导致指偏到旧贮藏！
        code, raw, _, _ = self.run_raw(
            repo_path,
            ["stash", "list", "--format=%gd%x1f%ci%x1f%gs"],
            check=False,
        )
        if code != 0 or not raw:
            return []
        entries: List[StashEntry] = []
        for idx, line in enumerate(decode_bytes_smart(raw).splitlines()):
            parts = line.split("\x1f", 2)
            if len(parts) < 3:
                continue
            ref, ci_str, gs = parts
            if not ref.startswith("stash@{"):
                ref = f"stash@{{{idx}}}"
            date_str = ci_str[:16] if len(ci_str) >= 16 else ci_str.strip()
            branch = ""
            msg = gs
            if ":" in gs:
                prefix, rest = gs.split(":", 1)
                msg = rest.strip()
                if " on " in prefix:
                    branch = prefix.split(" on ", 1)[1].strip()
            entries.append(StashEntry(ref=ref, branch=branch, message=msg, date_str=date_str))
        return entries

    def stash_push(
        self,
        repo_path: str,
        message: str = "",
        include_untracked: bool = False,
        keep_index: bool = False,
    ) -> str:
        args = ["stash", "push"]
        if include_untracked:
            args.append("-u")
        if keep_index:
            args.append("--keep-index")
        if message.strip():
            args.extend(["-m", message.strip()])
        try:
            txt, _ = self.run_text(repo_path, args, timeout=300)
            return txt
        except GitError as exc:
            # 若遇外部 IDE/杀软短暂占用 index.lock 导致静默退出码 1，稍等后重试一次
            if exc.returncode == 1 and not exc.stderr.strip():
                time.sleep(0.45)
                txt, _ = self.run_text(repo_path, args, timeout=300)
                return txt
            raise

    def stash_apply(self, repo_path: str, ref: str, pop: bool = False) -> str:
        # 先检查工作区是否已有未解决冲突（Index Unmerged），给出直观中文诊断
        _, unmerged_raw, _, _ = self.run_raw(repo_path, ["ls-files", "-u"], check=False)
        if unmerged_raw.strip():
            conflict_paths = sorted(
                {
                    line.split("\t", 1)[1].strip()
                    for line in decode_bytes_smart(unmerged_raw).splitlines()
                    if "\t" in line
                }
            )
            sample = "\n".join(f"  • [冲突未解决] {p}" for p in conflict_paths[:8])
            raise GitError(
                ["stash", "pop" if pop else "apply", ref],
                1,
                f"当前仓库存在未解决的冲突文件，Git 拒绝在此状态下叠加应用贮藏：\n{sample}\n\n"
                "解决办法：请先切到「工作区」，右键该冲突文件选择「重置为当前 HEAD」或解决冲突后再应用贮藏；"
                "或者直接在贮藏详情页选中文件点击「仅提取选中文件到工作区」。",
            )

        sub = "pop" if pop else "apply"
        code, out_b, err_s, _ = self.run_raw(repo_path, ["stash", sub, ref], check=False)
        out_s = decode_bytes_smart(out_b).strip()
        combined = "\n".join(p for p in (out_s, err_s) if p).strip()
        if code != 0:
            if "CONFLICT" in combined or "Merge conflict" in combined:
                return (
                    "__STASH_CONFLICT__\n"
                    "贮藏内容已应用到工作区，但部分文件与最新拉取的代码存在同位置修改冲突（贮藏记录已保留未删除）。\n"
                    "请在「工作区」查看标红的 [U] 冲突文件并处理冲突标记：\n\n"
                    + combined
                )
            raise GitError(["stash", sub, ref], code, combined or f"git stash {sub} 失败")
        return combined or f"已成功{'弹出' if pop else '应用'} {ref}"

    def stash_drop(self, repo_path: str, ref: str) -> str:
        txt, _ = self.run_text(repo_path, ["stash", "drop", ref])
        return txt

    def get_stash_files(self, repo_path: str, ref: str) -> List[Tuple[str, str]]:
        """获取指定 Stash 中包含的全部变更文件 [(status, path), ...]，同时涵盖已跟踪修改与 -u 未跟踪新文件."""
        files: List[Tuple[str, str]] = []

        # 1. 已跟踪文件的变更: diff stash@{n}^1 stash@{n}
        code, raw, _, _ = self.run_raw(
            repo_path, ["diff", "--name-status", f"{ref}^1", ref], check=False
        )
        if code == 0 and raw:
            for line in decode_bytes_smart(raw).splitlines():
                line = line.strip()
                if not line:
                    continue
                cols = line.split("\t")
                if len(cols) >= 3 and cols[0].startswith(("R", "C")):
                    files.append((cols[0][0], cols[2]))
                elif len(cols) >= 2:
                    files.append((cols[0][0], cols[1]))

        # 2. 未跟踪文件树: stash@{n}^3（当使用 git stash push -u / -a 时存在）
        code_u, raw_u, _, _ = self.run_raw(
            repo_path, ["rev-parse", "--verify", "--quiet", f"{ref}^3"], check=False
        )
        if code_u == 0 and raw_u.strip():
            code_ls, ls_raw, _, _ = self.run_raw(
                repo_path, ["ls-tree", "-r", "--name-only", f"{ref}^3"], check=False
            )
            if code_ls == 0 and ls_raw:
                existing = {p for _, p in files}
                for path in decode_bytes_smart(ls_raw).splitlines():
                    p = path.strip()
                    if p and p not in existing:
                        files.append(("?", p))

        return files

    def get_stash_file_diff(
        self,
        repo_path: str,
        ref: str,
        file_path: str,
        status_code: str,
        max_lines: int = 3000,
    ) -> DiffResult:
        """读取 Stash 中单个文件的 Diff（支持第 3 父节点中的未跟踪新文件预览）."""
        if status_code == "?":
            code, raw_blob, _, _ = self.run_raw(
                repo_path, ["show", f"{ref}^3:{file_path}"], check=False
            )
            res = DiffResult(path=file_path, is_untracked=True)
            if code != 0:
                res.raw_preview_text = "无法从贮藏读取该未跟踪文件内容"
                return res
            if b"\x00" in raw_blob[:8192]:
                res.is_binary = True
                res.raw_preview_text = f"贮藏中的二进制新文件 ({len(raw_blob):,} 字节)"
                return res
            raw_lines = raw_blob.splitlines(keepends=True)
            res.total_lines = len(raw_lines)
            if max_lines > 0 and len(raw_lines) > max_lines:
                res.is_truncated = True
                raw_lines = raw_lines[:max_lines]
            hunk = DiffHunk(
                header=f"@@ -0,0 +1,{len(raw_lines)} @@ (贮藏的未跟踪新文件)",
                raw_header=b"",
                old_start=0,
                old_count=0,
                new_start=1,
                new_count=len(raw_lines),
            )
            for idx, rb in enumerate(raw_lines, start=1):
                txt = decode_bytes_smart(rb).rstrip("\r\n")
                hunk.lines.append(
                    DiffLine(origin="+", text=txt, raw_bytes=b"", old_lineno=None, new_lineno=idx)
                )
            res.hunks.append(hunk)
            return res

        _, raw_diff, _, _ = self.run_raw(
            repo_path,
            ["diff", "-U3", f"{ref}^1", ref, "--", file_path],
            check=False,
        )
        return self._parse_unified_diff(file_path, raw_diff, max_lines=max_lines, keep_raw_bytes=False)

    def extract_stash_files_to_worktree(
        self,
        repo_path: str,
        ref: str,
        items: List[Tuple[str, str]],
    ) -> str:
        """从指定 Stash 将选中的文件直接写出到工作区（不修改暂存区索引，方便用户逐块对比暂存）."""
        restored = 0
        for st, rel_path in items:
            full_path = os.path.join(repo_path, rel_path)
            # 安全护栏：严禁通过提取贮藏删除或覆盖嵌套 Git 仓库目录（如 CommonResource / SandboxEngine）
            if os.path.isdir(full_path) and os.path.exists(os.path.join(full_path, ".git")):
                raise GitError(
                    ["stash", "extract", rel_path],
                    1,
                    f"安全拦截：'{rel_path}' 是一个独立的嵌套 Git 子仓库，禁止通过贮藏提取覆盖或删除该目录。",
                )
            if st == "D":
                if os.path.isfile(full_path):
                    os.remove(full_path)
                    restored += 1
                continue
            tree_spec = f"{ref}^3:{rel_path}" if st == "?" else f"{ref}:{rel_path}"
            _, blob, _, _ = self.run_raw(repo_path, ["show", tree_spec], check=True)
            parent_dir = os.path.dirname(full_path)
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)
            with open(full_path, "wb") as f:
                f.write(blob)
            restored += 1
        return f"已从 {ref} 提取 {restored} 个文件到工作区（可切回「工作区」对比最新代码并按需暂存）"

    def resolve_conflict(self, repo_path: str, file_path: str, strategy: str) -> str:
        """处理工作区冲突文件:
        - 'reset_head': 将索引与工作区该文件重置回当前分支 HEAD 状态（清除假冲突如 AU）
        - 'ours':       保留当前分支版本并标记已解决
        - 'theirs':     采用传入版本（若传入方为删除则删除文件）并标记已解决
        - 'mark_resolved': 将工作区现有修改标记为已解决 (git add)
        """
        full_target = os.path.join(repo_path, file_path)
        if os.path.isdir(full_target) and os.path.exists(os.path.join(full_target, ".git")):
            raise GitError(
                ["resolve-conflict", file_path],
                1,
                f"安全拦截：'{file_path}' 是嵌套 Git 子仓库目录，请直接进入该子仓库操作，禁止在外层仓按冲突文件移除。",
            )

        if strategy == "mark_resolved":
            self.run_raw(repo_path, ["add", "--", file_path])
            return f"已将 {file_path} 标记为冲突已解决"

        if strategy == "reset_head":
            self.run_raw(repo_path, ["reset", "HEAD", "--", file_path], check=False)
            code_h, _, _, _ = self.run_raw(
                repo_path, ["cat-file", "-e", f"HEAD:{file_path}"], check=False
            )
            if code_h == 0:
                self.run_raw(repo_path, ["checkout", "HEAD", "--", file_path])
            return f"已将 {file_path} 重置为当前分支 HEAD 状态"

        # 查询冲突暂存槽位 (1=base, 2=ours, 3=theirs)
        _, u_raw, _, _ = self.run_raw(repo_path, ["ls-files", "-u", "--", file_path], check=False)
        stages = set()
        for ln in decode_bytes_smart(u_raw).splitlines():
            parts = ln.split("\t", 1)[0].split()
            if len(parts) >= 3:
                stages.add(parts[2])

        if strategy == "ours":
            if "2" in stages:
                self.run_raw(repo_path, ["checkout", "--ours", "--", file_path])
                self.run_raw(repo_path, ["add", "--", file_path])
            else:
                self.run_raw(repo_path, ["rm", "-f", "--", file_path])
            return f"已采用当前分支版本 (Ours): {file_path}"

        if strategy == "theirs":
            if "3" in stages:
                self.run_raw(repo_path, ["checkout", "--theirs", "--", file_path])
                self.run_raw(repo_path, ["add", "--", file_path])
            else:
                self.run_raw(repo_path, ["rm", "-f", "--", file_path])
            return f"已采用传入版本 (Theirs): {file_path}"

        raise ValueError(f"Unknown conflict strategy: {strategy}")
