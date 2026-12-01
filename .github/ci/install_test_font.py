"""Install the same OFL CJK test font for Pillow and the native libass provider."""

import hashlib
import os
import sys
from pathlib import Path
from urllib.request import urlopen

filename = "NotoSansCJKsc-Regular.otf"
url = (
    "https://raw.githubusercontent.com/notofonts/noto-cjk/"
    "523d033d6cb47f4a80c58a35753646f5c3608a78/Sans/OTF/SimplifiedChinese/" + filename
)
with urlopen(url, timeout=60) as response:
    data = response.read()
if (
    hashlib.sha256(data).hexdigest()
    != "2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b"
):
    raise ValueError("Unexpected test font content")

if sys.platform == "win32":
    directory = Path(os.environ["WINDIR"]) / "Fonts"
elif sys.platform == "darwin":
    directory = Path.home() / "Library/Fonts"
else:
    directory = Path.home() / ".local/share/fonts"
directory.mkdir(parents=True, exist_ok=True)
font = directory / filename
font.write_bytes(data)
if sys.platform == "win32":
    import ctypes
    import winreg

    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_SET_VALUE) as fonts:
        winreg.SetValueEx(fonts, "Noto Sans CJK SC (OpenType)", 0, winreg.REG_SZ, filename)
    if not ctypes.windll.gdi32.AddFontResourceW(str(font)):
        raise RuntimeError("Windows could not register the CJK test font")
with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env:
    print(f"BSP_TEST_FONT={font}", file=env)
