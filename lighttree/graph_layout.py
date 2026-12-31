"""分支拓扑图（Commit Graph）泳道布局算法."""

from typing import Dict, List, Optional, Tuple
from .models import CommitNode


def compute_commit_graph(commits: List[CommitNode]) -> List[CommitNode]:
    """为按拓扑/时间顺序排列的提交列表分配泳道与连线.

    算法思路（经典 Git 泳道流式扫描）：
    - 维护当前活跃泳道数组 `active_lanes: List[Optional[str]]`，每个槽位存放“该泳道正在等待出现的目标 commit oid”
    - 同时维护每个泳道绑定的颜色索引 `lane_colors: List[int]`
    - 扫描到当前 commit `c` 时：
      1. 在 `active_lanes` 中查找所有值为 `c.oid` 的槽位：
         - 若找到多个（说明上方有多条分支汇聚到 `c`），取最左侧槽位作为 `c.lane`，其余重复槽位在进入下一行前释放（并在上一行连线时已汇聚过来）。
         - 若未找到（新分支起点 / HEAD），分配第一个空闲槽位（或追加新槽位）并赋予新颜色。
      2. 记录本行静态穿过（不等于 `c.oid` 且非 None）的活跃泳道，供绘制竖直贯穿线。
      3. 根据 `c.parents` 更新进入下一行的泳道与 `edges_to_next`：
         - 无父节点（root commit）：释放 `c.lane`。
         - 第一个父节点 `p0`（主线延续）：
           - 若 `p0` 已在其他泳道 `exist_lane` 中等待，则当前行画出 `c.lane -> exist_lane` 的汇聚线，并释放 `c.lane`；
           - 否则 `c.lane` 原地继承给 `p0`，画直线 `c.lane -> c.lane`。
         - 其余父节点 `pi`（Merge 进来的分支）：
           - 若 `pi` 已在某泳道 `exist_lane` 中，画线 `c.lane -> exist_lane`；
           - 否则分配空闲泳道 `new_lane` 给 `pi`，分配新颜色，画分叉线 `c.lane -> new_lane`。
      4. 裁剪末尾连续为 None 的空槽位，保持泳道紧凑。
    """
    active_lanes: List[Optional[str]] = []
    lane_colors: List[int] = []
    next_color = 0

    def alloc_color() -> int:
        nonlocal next_color
        c_idx = next_color
        next_color = (next_color + 1) % 8
        return c_idx

    def alloc_free_lane(oid: str, color: int) -> int:
        for idx, val in enumerate(active_lanes):
            if val is None:
                active_lanes[idx] = oid
                lane_colors[idx] = color
                return idx
        active_lanes.append(oid)
        lane_colors.append(color)
        return len(active_lanes) - 1

    for commit in commits:
        oid = commit.oid

        # 1. 查找当前 commit 所在的泳道
        matching = [i for i, v in enumerate(active_lanes) if v == oid]
        if matching:
            my_lane = matching[0]
            my_color = lane_colors[my_lane]
            # 清理多余的同 oid 槽位（它们在上一行已经把边指向各自槽位，这里合并到主槽位？
            # 注意：若上一行把边连到了 matching[1]，那本行上半段其实需要承接 matching[1] 到 my_lane，
            # 为保证上下行严格对齐，凡是在上一行就发现目标已存在时，上一行直接连向已存在的最小槽位即可，
            # 因此 active_lanes 中理论上不会出现重复的 oid！保留防御性清理。）
            for extra in matching[1:]:
                active_lanes[extra] = None
        else:
            my_color = alloc_color()
            my_lane = alloc_free_lane(oid, my_color)

        commit.lane = my_lane
        commit.color_idx = my_color

        # 2. 记录本行除自身外正在活跃贯穿的泳道（用于画上半段与下半段的直通线）
        passing: List[Tuple[int, int]] = []
        edges: List[Tuple[int, int, int]] = []

        for idx, val in enumerate(active_lanes):
            if val is not None and idx != my_lane:
                passing.append((idx, lane_colors[idx]))
                # 非当前节点的活跃泳道直通到下一行同一列
                edges.append((idx, idx, lane_colors[idx]))

        commit.passing_lanes = passing

        # 3. 处理父节点演进
        parents = commit.parents
        if not parents:
            # 根提交，泳道到此结束
            active_lanes[my_lane] = None
        else:
            # 第一父节点（First-parent 主线）
            p0 = parents[0]
            exist_p0 = next(
                (i for i, v in enumerate(active_lanes) if v == p0 and i != my_lane),
                None,
            )
            if exist_p0 is not None:
                edges.append((my_lane, exist_p0, my_color))
                active_lanes[my_lane] = None
            else:
                active_lanes[my_lane] = p0
                edges.append((my_lane, my_lane, my_color))

            # 其余父节点（Merge 副线）
            for pi in parents[1:]:
                exist_pi = next((i for i, v in enumerate(active_lanes) if v == pi), None)
                if exist_pi is not None:
                    edges.append((my_lane, exist_pi, lane_colors[exist_pi]))
                else:
                    p_color = alloc_color()
                    new_lane = alloc_free_lane(pi, p_color)
                    edges.append((my_lane, new_lane, p_color))

        commit.edges_to_next = edges

        # 4. 裁剪右侧空槽位
        while active_lanes and active_lanes[-1] is None:
            active_lanes.pop()
            lane_colors.pop()

        max_col = max(
            [my_lane]
            + [ln for ln, _ in passing]
            + [max(f, t) for f, t, _ in edges]
        )
        commit.max_lanes = max_col + 1

    return commits
