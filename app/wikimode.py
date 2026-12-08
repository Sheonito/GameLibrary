"""'게임 도서관.exe --wiki [대상]': 캡처 없이 위키만 띄운다 (바로가기 '게임 도서관 위키').

캡처 앱(app.main)은 Qt·OBS 모듈을 불러오느라 몇 초 걸린다. 위키만 열 때는 그걸 건너뛰도록
이 모듈은 Qt 없이 가볍게 둔다 (GameRef.py가 --wiki면 바로 여기로 온다)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)


def find_root() -> Path:
    """config/local.json이 있는 프로젝트 폴더 (app.main.find_root와 같은 규칙)."""
    start = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
    for d in [start, *start.parents]:
        if (d / "config" / "local.json").exists():
            return d
    return start


def wiki_mode(args: list[str]) -> int:
    from . import webapp, winutil
    root = find_root()
    i = args.index("--wiki")
    target = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else webapp.wiki_target()
    try:
        vault = Path(json.loads((root / "config" / "local.json").read_text(encoding="utf-8-sig"))["vault"])
    except (OSError, ValueError, KeyError):
        winutil.user32.MessageBoxW(None, "아직 설정되지 않았습니다.\n'게임 도서관 설치'를 먼저 실행해 주세요.",
                                   "게임 도서관", 0x10)
        return 1
    try:
        model = json.loads((root / "config" / "settings.json").read_text(encoding="utf-8")).get("organize_model", "sonnet")
    except (OSError, ValueError):
        model = "sonnet"
    if not winutil.single_instance("GameRefWiki.SingleInstance"):
        # 다른 위키 서버가 막 뜨는 중: 준비되면 그 창으로 연다
        for _ in range(40):
            url = webapp.live_url(root)
            if url:
                webapp.open_url(f"{url}/{target}")
                return 0
            time.sleep(0.5)
        return 0
    return webapp.wiki_main(root, vault, target, model)
