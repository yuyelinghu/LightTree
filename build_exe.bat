@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/3] 结束正在运行的 LightTree.exe（避免文件被占用无法覆盖）...
taskkill /f /im LightTree.exe >nul 2>&1

echo [2/3] 正在打包并直接覆盖 F:\LightTree\LightTree.exe ...
"%~dp0.venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --runtime-tmpdir ".runtime" ^
    --distpath "%~dp0" ^
    --name LightTree ^
    --icon "%~dp0assets\lighttree.ico" ^
    --add-data "%~dp0assets\lighttree.ico;assets" ^
    --exclude-module PySide6.QtNetwork ^
    --exclude-module PySide6.QtQml ^
    --exclude-module PySide6.QtQuick ^
    --exclude-module PySide6.QtQuickWidgets ^
    --exclude-module PySide6.QtSql ^
    --exclude-module PySide6.QtOpenGL ^
    --exclude-module PySide6.QtOpenGLWidgets ^
    --exclude-module PySide6.QtPrintSupport ^
    --exclude-module PySide6.QtPdf ^
    --exclude-module PySide6.QtTest ^
    --exclude-module PySide6.QtDBus ^
    --exclude-module PySide6.QtXml ^
    --exclude-module PySide6.QtSvg ^
    --exclude-module PySide6.QtConcurrent ^
    --exclude-module PySide6.QtHelp ^
    --exclude-module PySide6.QtUiTools ^
    --exclude-module PySide6.QtStateMachine ^
    --exclude-module PySide6.QtDesigner ^
    main.py

if errorlevel 1 (
    echo 打包失败！
    pause
    exit /b 1
)

echo [3/3] 清理临时目录...
if exist "%~dp0build" rmdir /s /q "%~dp0build"
if exist "%~dp0dist" rmdir /s /q "%~dp0dist"
if exist "%~dp0release" rmdir /s /q "%~dp0release"

echo 打包完成，已直接更新: %~dp0LightTree.exe
