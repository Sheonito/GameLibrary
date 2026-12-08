"""게임 도서관 캡처 앱 실행 진입점 (exe 빌드용)."""

import sys
import traceback

if __name__ == "__main__":
    try:
        if "--wiki" in sys.argv:  # 위키만: Qt·OBS를 불러오지 않아서 훨씬 빨리 뜬다
            from app.wikimode import wiki_mode
            sys.exit(wiki_mode(sys.argv))
        from app.main import main
        sys.exit(main())
    except Exception:
        # 콘솔 창이 없는 exe라서 오류를 창으로 보여주고 파일에도 남긴다
        from pathlib import Path
        start = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).parent
        root = next((d for d in [start, *start.parents] if (d / "config" / "local.json").exists()), start)
        text = traceback.format_exc()
        (root / "data").mkdir(exist_ok=True)
        (root / "data" / "crash.log").write_text(text, encoding="utf-8")
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text[-1500:], "게임 도서관 오류", 0x10)
        sys.exit(1)
