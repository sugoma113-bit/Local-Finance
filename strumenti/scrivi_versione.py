"""Scrive packaging/versione.txt (proprietà del file .exe) a partire da localfinance.__version__."""
import re
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))
from localfinance import NOME_APP, __version__  # noqa: E402

numeri = [int(n) for n in re.findall(r"\d+", __version__)[:3]] + [0]
numeri = (numeri + [0, 0, 0, 0])[:4]
tupla = ", ".join(map(str, numeri))
testo = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tupla}), prodvers=({tupla}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041004B0', [
      StringStruct('CompanyName', '{NOME_APP}'),
      StringStruct('FileDescription', '{NOME_APP}'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'LocalFinance'),
      StringStruct('OriginalFilename', 'LocalFinance.exe'),
      StringStruct('ProductName', '{NOME_APP}'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [0x0410, 1200])])
  ]
)
"""
(RADICE / "packaging" / "versione.txt").write_text(testo, encoding="utf-8")
print(__version__)
