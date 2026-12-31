"""LightTree 深色/浅色双主题配色与样式表管理."""

from typing import Any, Dict, List, Tuple

_CURRENT_THEME: str = "dark"

DARK_PALETTE: Dict[str, Any] = {
    "name": "dark",
    "graph_lane_colors": [
        "#4FC1FF", "#4EC9B0", "#C586C0", "#DCDCAA",
        "#CE9178", "#9CDCFE", "#B5CEA8", "#F48771",
    ],
    "status_badges": {
        "M": ("#E2C08D", "#3B3222", "修改"),
        "A": ("#73C991", "#1F3829", "新增"),
        "D": ("#F14C4C", "#3E1F22", "删除"),
        "R": ("#4FC1FF", "#1B3344", "重命名"),
        "C": ("#4FC1FF", "#1B3344", "复制"),
        "?": ("#73C991", "#1F3829", "未跟踪"),
        "U": ("#FF6B6B", "#4A1E1E", "冲突"),
    },
    # 通用表面与文字
    "surface_bar": "#252526",
    "border_bar": "#333337",
    "text_primary": "#DCDCDC",
    "text_strong": "#FFFFFF",
    "text_muted": "#9DA5B4",
    "text_subtle": "#6E7681",
    "accent": "#4FC1FF",
    "dirty_accent": "#E2C08D",
    # 仓库树
    "repo_tree_bg": "#1B1C20",
    "repo_tree_border": "#2D3039",
    "repo_row_active": "#0C446E",
    "repo_row_hover": "#2B303B",
    "repo_row_root": "#242730",
    "repo_row_child": "#1D1E22",
    "repo_sep_root": "#353A47",
    "repo_sep_child": "#25272E",
    "repo_active_bar": "#3794FF",
    "repo_line": "#556075",
    "repo_line_active": "#6E7D96",
    "repo_dot": "#64728A",
    "repo_dot_active": "#8596B2",
    "repo_tri": "#A6B3C8",
    "repo_tri_active": "#FFFFFF",
    "repo_title_root": "#F0F4FA",
    "repo_title_child": "#D0D6E0",
    "repo_title_active": "#FFFFFF",
    "repo_branch": "#8A94A6",
    "repo_branch_active": "#8CE0FF",
    "repo_pill_behind": ("#79C0FF", "#16324A", "#2B6291"),
    "repo_pill_ahead": ("#7EE787", "#153623", "#2A6E43"),
    "repo_pill_dirty": ("#F2C777", "#423018", "#8A6120"),
    "repo_pill_invalid": ("#FF9492", "#471D20", "#8E363B"),
    # Commit Graph
    "graph_row_bg": "#1E1E1E",
    "graph_row_alt": "#222224",
    "graph_row_hover": "#2A2D2E",
    "graph_row_sel": "#094771",
    "graph_text": "#DCDCDC",
    "graph_text_sel": "#FFFFFF",
    "graph_node_bg": "#1E1E1E",
    "graph_head_ring": "#FFFFFF",
    "ref_pills": {
        "head_branch": ("#FFFFFF", "#0E639C", "#3794FF", "● "),
        "head": ("#FFFFFF", "#8A3FFC", "#B88BFF", ""),
        "local": ("#B7F0C5", "#1F3D2B", "#3A7550", ""),
        "remote": ("#9CDCFE", "#203342", "#375A75", ""),
        "tag": ("#F5D67B", "#3D3219", "#786028", "🏷 "),
    },
    # Diff 查看器
    "diff_bg": "#1A1A1A",
    "diff_fg": "#D4D4D4",
    "diff_ln_bg": "#1F1F22",
    "diff_ln_fg": "#606770",
    "diff_ln_border": "#2B2B30",
    "diff_add_bg": "#183322",
    "diff_add_fg": "#B7F0C5",
    "diff_add_ln_bg": "#162A1E",
    "diff_add_ln_fg": "#6BAF7D",
    "diff_del_bg": "#3B1C1F",
    "diff_del_fg": "#F9B8B8",
    "diff_del_ln_bg": "#2F171A",
    "diff_del_ln_fg": "#B96A6E",
    "diff_meta_bg": "#222225",
    "diff_meta_fg": "#808080",
    "diff_hunk_bg": "#212D3B",
    "diff_hunk_fg": "#79C0FF",
    "diff_hunk_border": "#304156",
    "diff_warn_bg": "#3B2E1A",
    "diff_warn_fg": "#E2C08D",
    # Toast 悬浮通知
    "toast_styles": {
        "running": ("#15293E", "#2B7CD3", "#79C0FF", "#D0E4F7"),
        "success": ("#163322", "#2EA043", "#7EE787", "#D2F4D8"),
        "error": ("#3D1A1D", "#F85149", "#FF9492", "#FFDCD7"),
    },
    # Merge 横幅与弹窗最近栏
    "merge_conflict_bar": ("#3D231A", "#C96A3B", "#FFD8B8"),
    "merge_ready_bar": ("#163322", "#2EA043", "#B7F0C5"),
    "recent_bar_bg": "#232730",
    "recent_bar_border": "#353C4A",
    "recent_lbl": "#F2C777",
    "recent_btn0": ("#3D2E16", "#9E6A03", "#FFD984", "#543F1D"),
    "recent_btnN": ("#2B313C", "#454E5E", "#D0D7E2", "#38404F"),
    "merge_item_recent0": "#FFD984",
    "merge_item_recentN": "#E2C08D",
    "merge_item_remote": "#9CDCFE",
    "merge_item_local": "#B7F0C5",
}

LIGHT_PALETTE: Dict[str, Any] = {
    "name": "light",
    "graph_lane_colors": [
        "#0969DA", "#1A7F37", "#8250DF", "#9A6700",
        "#BC4C00", "#0550AE", "#116329", "#CF222E",
    ],
    "status_badges": {
        "M": ("#9A6700", "#FFF8C5", "修改"),
        "A": ("#1A7F37", "#DAFBE1", "新增"),
        "D": ("#CF222E", "#FFEBE9", "删除"),
        "R": ("#0969DA", "#DDF4FF", "重命名"),
        "C": ("#0969DA", "#DDF4FF", "复制"),
        "?": ("#1A7F37", "#DAFBE1", "未跟踪"),
        "U": ("#CF222E", "#FFEBE9", "冲突"),
    },
    # 通用表面与文字
    "surface_bar": "#F6F8FA",
    "border_bar": "#D0D7DE",
    "text_primary": "#1F2328",
    "text_strong": "#1F2328",
    "text_muted": "#57606A",
    "text_subtle": "#6E7781",
    "accent": "#0969DA",
    "dirty_accent": "#9A6700",
    # 仓库树
    "repo_tree_bg": "#FFFFFF",
    "repo_tree_border": "#D0D7DE",
    "repo_row_active": "#DDF0FF",
    "repo_row_hover": "#EEF3F8",
    "repo_row_root": "#F2F5F9",
    "repo_row_child": "#FFFFFF",
    "repo_sep_root": "#D0D7DE",
    "repo_sep_child": "#EAECEF",
    "repo_active_bar": "#0969DA",
    "repo_line": "#AFB8C1",
    "repo_line_active": "#54AEFF",
    "repo_dot": "#8C959F",
    "repo_dot_active": "#0969DA",
    "repo_tri": "#57606A",
    "repo_tri_active": "#0969DA",
    "repo_title_root": "#1F2328",
    "repo_title_child": "#24292F",
    "repo_title_active": "#0550AE",
    "repo_branch": "#57606A",
    "repo_branch_active": "#0969DA",
    "repo_pill_behind": ("#0550AE", "#DDF4FF", "#80CCFF"),
    "repo_pill_ahead": ("#116329", "#DAFBE1", "#6FDD8B"),
    "repo_pill_dirty": ("#9A6700", "#FFF8C5", "#D4A72C"),
    "repo_pill_invalid": ("#CF222E", "#FFEBE9", "#FF8182"),
    # Commit Graph
    "graph_row_bg": "#FFFFFF",
    "graph_row_alt": "#F6F8FA",
    "graph_row_hover": "#EEF3F8",
    "graph_row_sel": "#DDF0FF",
    "graph_text": "#1F2328",
    "graph_text_sel": "#0550AE",
    "graph_node_bg": "#FFFFFF",
    "graph_head_ring": "#0550AE",
    "ref_pills": {
        "head_branch": ("#FFFFFF", "#0969DA", "#0550AE", "● "),
        "head": ("#FFFFFF", "#8250DF", "#6639BA", ""),
        "local": ("#116329", "#DAFBE1", "#4AC26B", ""),
        "remote": ("#0550AE", "#DDF4FF", "#54AEFF", ""),
        "tag": ("#9A6700", "#FFF8C5", "#D4A72C", "🏷 "),
    },
    # Diff 查看器（GitHub Light 风格）
    "diff_bg": "#FFFFFF",
    "diff_fg": "#1F2328",
    "diff_ln_bg": "#F6F8FA",
    "diff_ln_fg": "#6E7781",
    "diff_ln_border": "#D8DEE4",
    "diff_add_bg": "#E6FFEC",
    "diff_add_fg": "#116329",
    "diff_add_ln_bg": "#CCFFD8",
    "diff_add_ln_fg": "#1A7F37",
    "diff_del_bg": "#FFEBE9",
    "diff_del_fg": "#82071E",
    "diff_del_ln_bg": "#FFD7D5",
    "diff_del_ln_fg": "#CF222E",
    "diff_meta_bg": "#F6F8FA",
    "diff_meta_fg": "#6E7781",
    "diff_hunk_bg": "#DDF4FF",
    "diff_hunk_fg": "#0550AE",
    "diff_hunk_border": "#B6E3FF",
    "diff_warn_bg": "#FFF8C5",
    "diff_warn_fg": "#9A6700",
    # Toast 悬浮通知
    "toast_styles": {
        "running": ("#EFF6FF", "#0969DA", "#0550AE", "#1F2328"),
        "success": ("#ECFDF3", "#1A7F37", "#116329", "#1F2328"),
        "error": ("#FFF1F0", "#CF222E", "#A40E26", "#1F2328"),
    },
    # Merge 横幅与弹窗最近栏
    "merge_conflict_bar": ("#FFF1F0", "#CF222E", "#A40E26"),
    "merge_ready_bar": ("#ECFDF3", "#1A7F37", "#116329"),
    "recent_bar_bg": "#F6F8FA",
    "recent_bar_border": "#D0D7DE",
    "recent_lbl": "#9A6700",
    "recent_btn0": ("#FFF8C5", "#D4A72C", "#7D4E00", "#FAE17D"),
    "recent_btnN": ("#FFFFFF", "#D0D7DE", "#24292F", "#EAECEF"),
    "merge_item_recent0": "#9A6700",
    "merge_item_recentN": "#7D4E00",
    "merge_item_remote": "#0550AE",
    "merge_item_local": "#116329",
}

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #1E1E1E;
    color: #CCCCCC;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QToolBar {
    background-color: #23252A;
    border-bottom: 1px solid #32363F;
    spacing: 4px;
    padding: 5px 10px;
}

QToolBar::separator {
    background-color: #363B46;
    width: 1px;
    margin: 8px 6px;
}

QToolBar QToolButton {
    background-color: transparent;
    color: #D4D8E0;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px 10px 4px 10px;
    min-width: 48px;
    font-size: 12px;
    font-weight: 500;
}

QToolBar QToolButton:hover {
    background-color: #2F343E;
    border-color: #414856;
    color: #FFFFFF;
}

QToolBar QToolButton:pressed {
    background-color: #164974;
    border-color: #2E8AE6;
    color: #FFFFFF;
}

QToolBar QToolButton:checked {
    background-color: #133C5E;
    border-color: #2A7AC9;
    color: #FFFFFF;
    font-weight: bold;
}

QPushButton {
    background-color: #2D2D30;
    color: #DCDCDC;
    border: 1px solid #3E3E42;
    border-radius: 4px;
    padding: 4px 9px;
}

QPushButton:hover {
    background-color: #3E3E42;
    border-color: #505054;
}

QPushButton:pressed {
    background-color: #094771;
    border-color: #007ACC;
    color: #FFFFFF;
}

QPushButton#PrimaryButton {
    background-color: #0E639C;
    border-color: #1177BB;
    color: #FFFFFF;
    font-weight: bold;
}

QPushButton#PrimaryButton:hover {
    background-color: #1177BB;
}

QPushButton#PrimaryButton:disabled {
    background-color: #2D2D30;
    border-color: #3E3E42;
    color: #6E6E6E;
}

QPushButton#DangerButton {
    background-color: #4B2222;
    border-color: #783232;
    color: #F48771;
}

QPushButton#DangerButton:hover {
    background-color: #642828;
}

QPushButton#FilterPill {
    padding: 2px 8px;
    font-size: 12px;
    border-radius: 3px;
}

QPushButton#FilterPill:checked {
    background-color: #094771;
    border-color: #007ACC;
    color: #FFFFFF;
}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox {
    background-color: #252526;
    color: #DCDCDC;
    border: 1px solid #3C3C3C;
    border-radius: 4px;
    padding: 4px 6px;
    selection-background-color: #264F78;
}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus {
    border-color: #007ACC;
}

QComboBox {
    background-color: #2B2E36;
    color: #E6EAF0;
    border: 1px solid #414652;
    border-radius: 6px;
    padding: 3px 26px 3px 9px;
    font-size: 12px;
}

QComboBox:hover {
    background-color: #333741;
    border-color: #5B9DF9;
}

QComboBox:on, QComboBox:focus {
    border-color: #5B9DF9;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    background: transparent;
}

QComboBox::down-arrow {
    image: none;
    border: none;
    width: 0px;
    height: 0px;
}

QComboBox QAbstractItemView {
    background-color: #23262D;
    color: #E6EAF0;
    border: 1px solid #454C59;
    padding: 4px;
    outline: none;
    selection-background-color: #1E4B78;
    selection-color: #FFFFFF;
}

QComboBox QAbstractItemView::item {
    min-height: 26px;
    padding: 2px 10px;
    border-radius: 4px;
}

QComboBox QAbstractItemView::item:hover {
    background-color: #313641;
}

QTreeWidget, QListWidget, QTableView {
    background-color: #1E1E1E;
    alternate-background-color: #222224;
    border: 1px solid #2D2D30;
    outline: none;
    gridline-color: transparent;
}

QTreeWidget::item, QListWidget::item {
    padding: 3px 4px;
}

QTreeWidget::item:hover, QListWidget::item:hover, QTableView::item:hover {
    background-color: #2A2D2E;
}

QTreeWidget::item:selected, QListWidget::item:selected, QTableView::item:selected {
    background-color: #094771;
    color: #FFFFFF;
}

QHeaderView::section {
    background-color: #252526;
    color: #9DA5B4;
    border: none;
    border-bottom: 1px solid #333337;
    border-right: 1px solid #2D2D30;
    padding: 5px 8px;
    font-weight: 600;
}

QSplitter::handle {
    background-color: #28282C;
}

QSplitter::handle:horizontal { width: 4px; }
QSplitter::handle:vertical { height: 4px; }
QSplitter::handle:hover { background-color: #007ACC; }

QScrollBar:vertical {
    background-color: #151517;
    width: 14px;
    margin: 0px;
    border-left: 1px solid #26262B;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar::handle:vertical {
    background-color: #5C677D;
    border: 1px solid #73809B;
    min-height: 38px;
    border-radius: 5px;
    margin: 2px;
}
QScrollBar::handle:vertical:hover { background-color: #7B89A6; border-color: #9AA9C7; }
QScrollBar::handle:vertical:pressed { background-color: #1F8AD2; border-color: #4FC1FF; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; background: none; }

QScrollBar:horizontal {
    background-color: #151517;
    height: 14px;
    margin: 0px;
    border-top: 1px solid #26262B;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QScrollBar::handle:horizontal {
    background-color: #5C677D;
    border: 1px solid #73809B;
    min-width: 38px;
    border-radius: 5px;
    margin: 2px;
}
QScrollBar::handle:horizontal:hover { background-color: #7B89A6; border-color: #9AA9C7; }
QScrollBar::handle:horizontal:pressed { background-color: #1F8AD2; border-color: #4FC1FF; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; background: none; }

QAbstractScrollArea::corner { background-color: #151517; border: none; }

QStatusBar {
    background-color: #007ACC;
    color: #FFFFFF;
    font-size: 12px;
}
QStatusBar QLabel { background-color: transparent; color: #FFFFFF; padding: 0 6px; }

QMenu {
    background-color: #252526;
    color: #CCCCCC;
    border: 1px solid #454545;
    padding: 4px 0;
}
QMenu::item { padding: 5px 24px 5px 16px; }
QMenu::item:selected { background-color: #094771; color: #FFFFFF; }
QMenu::separator { height: 1px; background: #3E3E42; margin: 4px 8px; }

QLabel#SectionTitle {
    color: #9DA5B4;
    font-weight: bold;
    font-size: 12px;
    padding: 2px 4px;
}
"""

LIGHT_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #F6F8FA;
    color: #1F2328;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QToolBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #D0D7DE;
    spacing: 4px;
    padding: 5px 10px;
}

QToolBar::separator {
    background-color: #D8DEE4;
    width: 1px;
    margin: 8px 6px;
}

QToolBar QToolButton {
    background-color: transparent;
    color: #24292F;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px 10px 4px 10px;
    min-width: 48px;
    font-size: 12px;
    font-weight: 500;
}

QToolBar QToolButton:hover {
    background-color: #EEF3F8;
    border-color: #D0D7DE;
    color: #1F2328;
}

QToolBar QToolButton:pressed {
    background-color: #CFE7FF;
    border-color: #0969DA;
    color: #0550AE;
}

QToolBar QToolButton:checked {
    background-color: #DDF0FF;
    border-color: #54AEFF;
    color: #0550AE;
    font-weight: bold;
}

QPushButton {
    background-color: #FFFFFF;
    color: #24292F;
    border: 1px solid #D0D7DE;
    border-radius: 4px;
    padding: 4px 9px;
}

QPushButton:hover {
    background-color: #EEF3F8;
    border-color: #AFB8C1;
}

QPushButton:pressed {
    background-color: #DDF0FF;
    border-color: #0969DA;
    color: #0550AE;
}

QPushButton#PrimaryButton {
    background-color: #0969DA;
    border-color: #0550AE;
    color: #FFFFFF;
    font-weight: bold;
}

QPushButton#PrimaryButton:hover {
    background-color: #0550AE;
}

QPushButton#PrimaryButton:disabled {
    background-color: #EAECEF;
    border-color: #D0D7DE;
    color: #8C959F;
}

QPushButton#DangerButton {
    background-color: #FFF1F0;
    border-color: #FFACA8;
    color: #CF222E;
}

QPushButton#DangerButton:hover {
    background-color: #FFE0DE;
    border-color: #CF222E;
}

QPushButton#FilterPill {
    padding: 2px 8px;
    font-size: 12px;
    border-radius: 3px;
}

QPushButton#FilterPill:checked {
    background-color: #DDF0FF;
    border-color: #0969DA;
    color: #0550AE;
    font-weight: bold;
}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox {
    background-color: #FFFFFF;
    color: #1F2328;
    border: 1px solid #D0D7DE;
    border-radius: 4px;
    padding: 4px 6px;
    selection-background-color: #B6E3FF;
    selection-color: #1F2328;
}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus {
    border-color: #0969DA;
}

QComboBox {
    background-color: #FFFFFF;
    color: #1F2328;
    border: 1px solid #CFD7DF;
    border-radius: 6px;
    padding: 3px 26px 3px 9px;
    font-size: 12px;
}

QComboBox:hover {
    background-color: #F6F8FA;
    border-color: #0969DA;
}

QComboBox:on, QComboBox:focus {
    border-color: #0969DA;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    background: transparent;
}

QComboBox::down-arrow {
    image: none;
    border: none;
    width: 0px;
    height: 0px;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #1F2328;
    border: 1px solid #CFD7DF;
    padding: 4px;
    outline: none;
    selection-background-color: #DDF4FF;
    selection-color: #0550AE;
}

QComboBox QAbstractItemView::item {
    min-height: 26px;
    padding: 2px 10px;
    border-radius: 4px;
}

QComboBox QAbstractItemView::item:hover {
    background-color: #F0F4F8;
}

QTreeWidget, QListWidget, QTableView {
    background-color: #FFFFFF;
    alternate-background-color: #F6F8FA;
    border: 1px solid #D0D7DE;
    outline: none;
    gridline-color: transparent;
}

QTreeWidget::item, QListWidget::item {
    padding: 3px 4px;
}

QTreeWidget::item:hover, QListWidget::item:hover, QTableView::item:hover {
    background-color: #EEF3F8;
}

QTreeWidget::item:selected, QListWidget::item:selected, QTableView::item:selected {
    background-color: #DDF0FF;
    color: #0550AE;
}

QHeaderView::section {
    background-color: #F6F8FA;
    color: #57606A;
    border: none;
    border-bottom: 1px solid #D0D7DE;
    border-right: 1px solid #EAECEF;
    padding: 5px 8px;
    font-weight: 600;
}

QSplitter::handle {
    background-color: #D8DEE4;
}

QSplitter::handle:horizontal { width: 4px; }
QSplitter::handle:vertical { height: 4px; }
QSplitter::handle:hover { background-color: #0969DA; }

QScrollBar:vertical {
    background-color: #F0F2F5;
    width: 14px;
    margin: 0px;
    border-left: 1px solid #D8DEE4;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar::handle:vertical {
    background-color: #9AA4B2;
    border: 1px solid #828D9C;
    min-height: 38px;
    border-radius: 5px;
    margin: 2px;
}
QScrollBar::handle:vertical:hover { background-color: #778394; border-color: #5E6A7A; }
QScrollBar::handle:vertical:pressed { background-color: #0969DA; border-color: #0550AE; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; background: none; }

QScrollBar:horizontal {
    background-color: #F0F2F5;
    height: 14px;
    margin: 0px;
    border-top: 1px solid #D8DEE4;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QScrollBar::handle:horizontal {
    background-color: #9AA4B2;
    border: 1px solid #828D9C;
    min-width: 38px;
    border-radius: 5px;
    margin: 2px;
}
QScrollBar::handle:horizontal:hover { background-color: #778394; border-color: #5E6A7A; }
QScrollBar::handle:horizontal:pressed { background-color: #0969DA; border-color: #0550AE; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; background: none; }

QAbstractScrollArea::corner { background-color: #F0F2F5; border: none; }

QStatusBar {
    background-color: #0969DA;
    color: #FFFFFF;
    font-size: 12px;
}
QStatusBar QLabel { background-color: transparent; color: #FFFFFF; padding: 0 6px; }

QMenu {
    background-color: #FFFFFF;
    color: #1F2328;
    border: 1px solid #D0D7DE;
    padding: 4px 0;
}
QMenu::item { padding: 5px 24px 5px 16px; }
QMenu::item:selected { background-color: #DDF0FF; color: #0550AE; }
QMenu::separator { height: 1px; background: #D8DEE4; margin: 4px 8px; }

QLabel#SectionTitle {
    color: #57606A;
    font-weight: bold;
    font-size: 12px;
    padding: 2px 4px;
}
"""

# 兼容旧引用常量
GRAPH_LANE_COLORS: List[str] = DARK_PALETTE["graph_lane_colors"]
STATUS_BADGE_COLORS: Dict[str, Tuple[str, str, str]] = DARK_PALETTE["status_badges"]
APP_STYLESHEET: str = DARK_STYLESHEET


def set_theme(theme_name: str) -> None:
    global _CURRENT_THEME
    _CURRENT_THEME = "light" if theme_name == "light" else "dark"


def get_theme_name() -> str:
    return _CURRENT_THEME


def get_theme() -> Dict[str, Any]:
    return LIGHT_PALETTE if _CURRENT_THEME == "light" else DARK_PALETTE


def get_app_stylesheet(theme_name: str = "") -> str:
    name = theme_name or _CURRENT_THEME
    return LIGHT_STYLESHEET if name == "light" else DARK_STYLESHEET
