# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 文件夹版，避免每次打开都解压 Python、Qt 和 PDF 运行库。"""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
root = Path(SPECPATH)
res = root/"studio"/"resources"
target = "章序 Studio"
a = Analysis([str(root/"main.py")], pathex=[str(root)], binaries=collect_dynamic_libs("pypdfium2_raw"),
    datas=[(str(res),"studio/resources")]+collect_data_files("pypdfium2", includes=["version.json"])+collect_data_files("pypdfium2_raw", includes=["version.json"]),
    hiddenimports=["lxml._elementpath","pythoncom","pywintypes","win32com.client","win32process",
                   "win32timezone", "win32com.client.dynamic", "win32com.client.gencache"],
    # Studio 无需查询系统硬件。让 platform 使用 Win32 后备路径，避免在 PDF
    # 定位的首次导入时启动 CPython 3.12 的可选 WMI 查询线程。
    excludes=["_wmi", "tkinter", "matplotlib", "PIL", "docx", "numpy", "scipy", "pandas",
              "pymupdf", "fitz", "IPython", "jupyter", "PySide6", "PyQt5", "PyQt6.QtWebEngineCore",
              "PyQt6.QtQuick", "PyQt6.QtQml", "PyQt6.QtOpenGL", "PyQt6.QtMultimedia",
              "setuptools", "pytest", "bs4", "win32ui", "lxml.html", "lxml.objectify", "pywin", "win32com.shell", "win32com.server.register"],
    noarchive=False, optimize=1)
# Qt only needs Windows + SVG support in this program. Keep native dialogs, font support and the PDF backend.
a.datas = [d for d in a.datas if not (d[0].endswith(".qm") and not d[0].endswith("zh_CN.qm"))]
a.binaries = [d for d in a.binaries if not any(k in d[0].replace("\\","/").lower() for k in
    ("/qt6/bin/opengl32sw.dll", "/platforms/qminimal.dll", "/platforms/qoffscreen.dll",
     "/plugins/generic/", "/plugins/networkinformation/", "/plugins/tls/"))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=target, debug=False,
    strip=False, upx=False, console=False, icon=str(res/"studio.ico"),
    version=str(root/"scripts"/"version_info.txt"), disable_windowed_traceback=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=target)
