"""LightTree 启动入口."""

import ctypes
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from lighttree.settings import AppConfig
from lighttree.theme import get_app_stylesheet, set_theme
from lighttree.widgets.main_window import MainWindow


def _resolve_resource(rel_path: str) -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, rel_path)


def _preload_stdlib_codecs() -> None:
    """启动时预加载常用字符编码器，防止长期运行期间惰性导入触发 base_library.zip 磁盘读取."""
    for name in ("utf_8", "gb18030", "gbk", "cp936", "latin_1", "ascii", "utf_16"):
        try:
            __import__(f"encodings.{name}")
        except Exception:
            pass


def main() -> int:
    _preload_stdlib_codecs()
    # 显式注册 Windows AppUserModelID，确保任务栏与 Alt+Tab 始终显示自定义软件图标
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LightTree.GitClient.App")
        except Exception:
            pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("LightTree")

    ico_path = _resolve_resource(os.path.join("assets", "lighttree.ico"))
    app_icon = QIcon(ico_path) if os.path.isfile(ico_path) else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    cfg = AppConfig.load()
    set_theme(cfg.theme)
    app.setStyleSheet(get_app_stylesheet(cfg.theme))

    initial_repo = sys.argv[1] if len(sys.argv) > 1 else None
    win = MainWindow(initial_repo=initial_repo)
    if not app_icon.isNull():
        win.setWindowIcon(app_icon)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
