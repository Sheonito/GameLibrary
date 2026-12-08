"""exe 두 개를 빌드하고, 다른 PC에 가져갈 배포 폴더와 zip을 만든다.

결과:
  bin/GameRef/                 이 PC에서 쓰는 exe (프로젝트 폴더의 config를 위로 올라가며 찾음)
  release/게임 도서관/          배포 폴더 (게임 도서관 설치.exe 를 실행)
  release/게임 도서관-설치.zip  위 폴더를 압축한 것
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
REL = ROOT / "release"
NAME = "게임 도서관"

README = """게임 도서관 — 게임 레퍼런스 캡처 도구

[처음 설치]
1. 이 폴더 전체를 압축 해제한 상태에서 '게임 도서관 설치.exe'를 더블클릭하세요.
   (Windows가 '알 수 없는 게시자' 경고를 띄우면 '추가 정보' → '실행')
2. 설치 도우미 안내대로 기록 저장 위치와 필요한 프로그램(OBS Studio, FFmpeg)을 준비합니다.
   - OneDrive가 연결되어 있으면 OneDrive에 저장하는 것을 추천합니다 (다른 PC와 기록 공유).
   - OneDrive가 없으면 문서 폴더에 저장했다가, 나중에 설치 도우미를 다시 실행해 옮길 수 있습니다.
3. 끝나면 바탕 화면의 '게임 도서관'으로 실행합니다. 이 압축 폴더는 지워도 됩니다.

[사용]
- 게임 창을 클릭해 고른 뒤, 게임 중 Ctrl+Shift+C → 마크·의견 입력 → Enter로 저장
- 정리: 패널의 [정리] 버튼 (Claude Code가 있으면 자동 분류)
- 자세한 사용법: 설치 폴더의 docs\\사용법.md

[설정 다시 하기 / 기록 위치 옮기기]
- 시작 메뉴 → 게임 도서관 → 게임 도서관 설치 도우미
"""


def run_pyinstaller() -> Path:
    work = Path(tempfile.gettempdir()) / "gameref-pyi"
    dist = work / "dist"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(dist),
                    "--workpath", str(work / "build"), str(BUILD / "GameRef.spec")], check=True, cwd=ROOT)
    return dist / "GameRef"


def update_local_shortcut(local: Path) -> None:
    """바탕 화면의 예전 'GameRef' 바로가기(이 PC용 bin을 가리키던 것)를 '게임 도서관'으로 바꾼다."""
    sys.path.insert(0, str(ROOT))
    from app import installer as I
    desk = I.desktop_dir()
    old = desk / "GameRef.lnk"
    if old.exists() or not (desk / f"{NAME}.lnk").exists():
        I.make_shortcut(desk / f"{NAME}.lnk", local / I.APP_EXE, local, "게임 레퍼런스 캡처")
        old.unlink(missing_ok=True)
    if not (desk / f"{I.WIKI_LNK}.lnk").exists():
        I.make_shortcut(desk / f"{I.WIKI_LNK}.lnk", local / I.APP_EXE, local, I.WIKI_DESC, "--wiki")


def copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def main() -> int:
    built = run_pyinstaller()

    # 1) 이 PC용 (bin/GameRef) — 실행 중이면 덮어쓸 수 없으니 알려 준다
    local = ROOT / "bin" / "GameRef"
    try:
        if local.exists():
            shutil.rmtree(local)
        copy_tree(built, local)
        print(f"이 PC용: {local}")
        update_local_shortcut(local)
    except OSError as e:
        print(f"[건너뜀] bin/GameRef 갱신 실패 (게임 도서관이 실행 중인가요?): {e}")

    # 2) 배포 폴더
    out = REL / NAME
    shutil.rmtree(REL / "GameRef", ignore_errors=True)  # 이름 바꾸기 전 배포 폴더
    (REL / "GameRef-설치.zip").unlink(missing_ok=True)
    if out.exists():
        shutil.rmtree(out)
    copy_tree(built, out)
    (out / "tools").mkdir()
    for f in (ROOT / "tools").glob("*.py"):
        shutil.copy2(f, out / "tools" / f.name)
    copy_tree(ROOT / ".claude" / "skills" / "organize", out / ".claude" / "skills" / "organize")
    copy_tree(ROOT / "docs", out / "docs")
    copy_tree(ROOT / "scrcpy", out / "scrcpy")  # 안드로이드 폰 화면 (scrcpy 공식 배포본, Apache-2.0)
    copy_tree(ROOT / "vault" / "_templates", out / "templates" / "_templates")
    (out / "먼저 읽어 주세요.txt").write_text(README, encoding="utf-8-sig")

    # 3) zip
    zip_path = REL / f"{NAME}-설치.zip"
    if zip_path.exists():
        zip_path.unlink()
    shutil.make_archive(str(zip_path.with_suffix("")), "zip", root_dir=REL, base_dir=NAME)
    size = zip_path.stat().st_size / 1024 / 1024
    print(f"배포 폴더: {out}\n압축 파일: {zip_path} ({size:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
