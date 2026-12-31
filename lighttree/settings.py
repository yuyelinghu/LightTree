"""便携式本地配置管理（保存在工程目录 config.json，不污染系统注册表）."""

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from typing import Dict, List


if getattr(sys, "frozen", False):
    _APP_BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    _APP_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG_PATH = os.path.join(_APP_BASE_DIR, "config.json")


@dataclass
class AppConfig:
    repos: List[str] = field(default_factory=list)
    ignored_repos: List[str] = field(default_factory=list)
    active_repo: str = ""
    commit_history: List[str] = field(default_factory=list)
    merge_history: Dict[str, List[str]] = field(default_factory=dict)
    theme: str = "dark"
    show_all_untracked: bool = False
    log_max_count: int = 500
    window_width: int = 1440
    window_height: int = 900

    @classmethod
    def load(cls) -> "AppConfig":
        if not os.path.isfile(CONFIG_PATH):
            return cls()
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            cfg = cls()
            for k, v in data.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
            cfg.sort_and_dedup_repos()
            cfg.ignored_repos = sorted({os.path.normpath(p) for p in cfg.ignored_repos}, key=lambda x: x.lower())
            if cfg.active_repo:
                cfg.active_repo = os.path.normpath(cfg.active_repo)
            return cfg
        except Exception:
            return cls()

    def sort_and_dedup_repos(self) -> None:
        """按路径层级自然排序（使父仓库紧邻其嵌套子仓库，树状结构清晰）."""
        unique = {}
        for p in self.repos:
            np = os.path.normpath(p)
            unique[np.lower()] = np
        self.repos = [unique[k] for k in sorted(unique.keys())]

    def save(self) -> None:
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(asdict(self), f, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def add_repo(self, repo_path: str, make_active: bool = True, unignore: bool = True) -> bool:
        norm = os.path.normpath(repo_path)
        if unignore:
            self.ignored_repos = [p for p in self.ignored_repos if p.lower() != norm.lower()]
        lower_set = {r.lower() for r in self.repos}
        added = False
        if norm.lower() not in lower_set:
            self.repos.append(norm)
            self.sort_and_dedup_repos()
            added = True
        if make_active:
            self.active_repo = norm
        self.save()
        return added

    def remove_repo(self, repo_path: str) -> None:
        self.remove_repos([repo_path])

    def remove_repos(self, repo_paths: List[str]) -> None:
        remove_lowers = {os.path.normpath(p).lower() for p in repo_paths if p}
        if not remove_lowers:
            return
        self.repos = [r for r in self.repos if r.lower() not in remove_lowers]
        existing_ignored = {p.lower() for p in self.ignored_repos}
        for p in repo_paths:
            if not p:
                continue
            nf = os.path.normpath(p)
            if nf.lower() not in existing_ignored:
                self.ignored_repos.append(nf)
                existing_ignored.add(nf.lower())
        if self.active_repo.lower() in remove_lowers:
            self.active_repo = self.repos[0] if self.repos else ""
        self.save()

    def record_commit_message(self, msg: str) -> None:
        msg = msg.strip()
        if not msg:
            return
        self.commit_history = [msg] + [m for m in self.commit_history if m != msg]
        self.commit_history = self.commit_history[:25]
        self.save()

    def get_recent_merges(self, repo_path: str) -> List[str]:
        if not repo_path:
            return []
        key = os.path.normpath(repo_path).lower()
        return list(self.merge_history.get(key, []))

    def record_merge_target(self, repo_path: str, target_ref: str) -> None:
        target_ref = target_ref.strip()
        if not repo_path or not target_ref:
            return
        key = os.path.normpath(repo_path).lower()
        prev = self.merge_history.get(key, [])
        updated = [target_ref] + [r for r in prev if r != target_ref]
        self.merge_history[key] = updated[:8]
        self.save()

    def clear_recent_merges(self, repo_path: str) -> None:
        if not repo_path:
            return
        key = os.path.normpath(repo_path).lower()
        if key in self.merge_history:
            del self.merge_history[key]
            self.save()
