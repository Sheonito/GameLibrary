"""게임 도서관 설치 도우미 진입점 (exe 빌드용)."""

import sys
import traceback

if __name__ == "__main__":
    try:
        from app.setup_wizard import main
        sys.exit(main())
    except Exception:
        import ctypes
        import os
        from pathlib import Path
        text = traceback.format_exc()
        log = Path(os.environ.get("TEMP", ".")) / "GameRef-setup-error.log"
        try:
            log.write_text(text, encoding="utf-8")
        except OSError:
            pass
        ctypes.windll.user32.MessageBoxW(None, text[-1500:] + f"\n\n(기록: {log})", "게임 도서관 설치 도우미 오류", 0x10)
        sys.exit(1)
