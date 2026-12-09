# -*- mode: python ; coding: utf-8 -*-
# 한 폴더(_internal 공유)에 exe 두 개: 게임 도서관.exe(캡처 앱) + 게임 도서관 설치.exe(설치 도우미)
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ICON = os.path.join(SPECPATH, "gameref.ico")
HIDDEN = ["tools.wiki_build", "tools.review_sync", "tools.media_fetch"]

a1 = Analysis([os.path.join(ROOT, "GameRef.py")], pathex=[ROOT], hiddenimports=HIDDEN)
a2 = Analysis([os.path.join(ROOT, "GameRef_setup.py")], pathex=[ROOT], hiddenimports=HIDDEN)

pyz1 = PYZ(a1.pure)
pyz2 = PYZ(a2.pure)

exe1 = EXE(pyz1, a1.scripts, [], exclude_binaries=True, name="게임 도서관", icon=ICON, console=False, upx=False)
exe2 = EXE(pyz2, a2.scripts, [], exclude_binaries=True, name="게임 도서관 설치", icon=ICON, console=False, upx=False)

coll = COLLECT(exe1, a1.binaries, a1.datas, exe2, a2.binaries, a2.datas, name="GameRef", upx=False)
