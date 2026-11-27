# Specifica PyInstaller: cartella con LocalFinance.exe (avvio rapido, niente console).
# Si lancia dalla radice del progetto:  pyinstaller packaging/LocalFinance.spec
from pathlib import Path

RADICE = Path(SPECPATH).parent
RISORSE = RADICE / "localfinance" / "risorse"

a = Analysis(
    [str(RADICE / "packaging" / "avvio.py")],
    pathex=[str(RADICE)],
    datas=[(str(RISORSE), "localfinance/risorse")],
    hiddenimports=["PySide6.QtSvg", "PySide6.QtNetwork", "keyring.backends.Windows", "win32ctypes.core",
                   "openpyxl", "pyzipper", "pyqtgraph", "pdfplumber", "pdfminer"],
    excludes=["tkinter", "yfinance", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick",
              "PyQt5", "PyQt6", "PySide2", "pyqtgraph.opengl", "OpenGL"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LocalFinance",
    icon=str(RISORSE / "app.ico"),
    console=False,
    upx=False,
    version=str(RADICE / "packaging" / "versione.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="LocalFinance", upx=False)
