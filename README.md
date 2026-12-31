# LightTree — 轻量级多仓 Git 图形客户端

> ### 📦 免安装单文件直接下载（无需安装 Python、无需拉取源码仓库）
> - **[⬇ 点击直接下载 `LightTree.exe`（Windows 单文件绿色版，下载双击即用）](https://github.com/yuyelinghu/LightTree/raw/main/LightTree.exe)**

基于 **Python + PySide6 + 原生 `git.exe` 异步管道** 构建的轻量级 Sourcetree 替代工具，针对大型多仓工程（如 `Source` + `Core/RainbowEngine` + `AssetRuntime`）做了专门提速与防误操作定制。

## 启动方式

- **日常双击启动（无黑框）**：双击 `F:\LightTree\run_lighttree.bat`（可右键发送到桌面快捷方式）
- **带控制台调试启动**：双击 `F:\LightTree\run_console.bat`
- **命令行指定仓库打开**：
  ```powershell
  F:\LightTree\run_lighttree.bat F:\MiniGame_universe\Source
  ```

## 核心功能与操作说明

1. **多仓库与关联子仓同屏管理（左上栏）**
   - 首次启动会自动识别开发仓库及其嵌套子仓库（如 `Core/RainbowEngine`）和同级仓库（如 `AssetRuntime`），展示各自当前分支、未提交变更数与远端待同步数（`↑ahead ↓behind`）。
   - 点击「扫描关联仓」可随时一键补齐新增子仓。

2. **工作区变更与 Hunk 代码块级暂存（`Ctrl+1`）**
   - **双击文件**即可快速在「未暂存 ↔ 已暂存」间流转；支持按住 `Ctrl`/`Shift` 多选批量操作。
   - **状态分类胶囊（全部 / 修改 M / 新增 ? / 删除 D）** + **「暂存非删项」按钮**：专为大型仓库设计，避免误把本地已删（`D`）文件扫入提交。
   - **Hunk 级精细控制**：右侧 Diff 每个 `@@ ... @@` 代码块标题栏提供 `＋ 暂存此块`、`✕ 丢弃此块`、`－ 取消暂存此块`，操作后保持原滚动位置不跳顶，且支持跨行自由拖选复制文本。
   - **中文编码自适应**：自动兼容 UTF-8 与 GBK/GB18030 混合编码文件及中文文件名。

3. **提交与远端同步**
   - 提交框支持 `Ctrl+Enter` 快捷提交、历史提交消息下拉回填、勾选 `Amend` 自动回填上次提交说明。
   - 顶部工具栏支持 `Pull`、`Push`（自动提示未关联远端分支并 `-u` 绑定）、`Fetch`、`新建分支`、`Stash 贮藏`。

4. **虚拟化分支拓扑图（`Ctrl+2`）**
   - 基于 `QAbstractTableModel` + `QPainter` 抗锯齿贝塞尔泳道绘制，流畅展示分支分叉/合并、HEAD/本地/远端/Tag 胶囊标签。
   - 支持按提交说明搜索、切换全部分支/当前分支、右键基于任意历史提交创建分支或复制哈希。

## 目录结构（方便随时按习惯改功能）

- `main.py` — 程序入口
- `config.json` — 便携式本地配置文件（保存已打开仓库列表、窗口尺寸、历史提交记录）
- `lighttree/git_client.py` — 原生 Git 命令执行、Porcelain v2 解析与 Hunk 补丁应用
- `lighttree/graph_layout.py` — 提交历史多泳道拓扑布局算法
- `lighttree/theme.py` — 界面深色主题 QSS 与配色常量
- `lighttree/widgets/main_window.py` — 主窗口与顶部工具栏
- `lighttree/widgets/repo_sidebar.py` — 左侧多仓库列表与分支/远端/Stash 树
- `lighttree/widgets/workspace_panel.py` — 工作区暂存/丢弃与提交面板
- `lighttree/widgets/history_panel.py` — 提交历史详情与文件列表面板
- `lighttree/widgets/commit_graph.py` — 拓扑图表格模型与自绘 Delegate
- `lighttree/widgets/diff_viewer.py` — 交互式代码块 Diff 查看器
