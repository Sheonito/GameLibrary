"""Claude Code로 캡처 분류 (/organize)를 화면 없이 실행한다. API 키 없이 이 PC의 Claude Code 구독을 쓴다.

권한: 볼트 안 읽기/쓰기와 두 스크립트(스팀 정보, 리뷰 노트 동기화) 실행만 허용하고, 나머지는 묻지 않고 거절한다.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from tools import review_sync

CREATE_NO_WINDOW = 0x08000000


def find_claude() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    for p in [Path.home() / ".local" / "bin" / "claude.exe",
              Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd"]:
        if p.exists():
            return str(p)
    return None


def inbox_count(vault: Path, game: str | None = None) -> int:
    games = [vault / "Games" / game] if game else review_sync.list_games(vault)
    return sum(1 for g in games for c in review_sync.load_captures(g) if c["status"] == "inbox")


def _vault_rule(root: Path, vault: Path) -> str:
    try:
        rel = vault.resolve().relative_to(root.resolve()).as_posix()
        return f"./{rel}/**"
    except ValueError:
        return "//" + vault.resolve().as_posix().lstrip("/") + "/**"


def allowed_tools(real: Path) -> list[str]:
    """화면 없는 Claude에게 허용하는 것: 볼트 안 읽기/쓰기 + 두 스크립트 실행. 나머지는 묻지 않고 거절된다."""
    real_rule = "/" + real.as_posix() + "/**"
    # Claude Code는 윈도 경로를 /c/Users/... 꼴로 바꿔 맞춰 보고, 절대 경로 규칙은 '//'로 시작한다 (예: //c/Users/**)
    posix = real.as_posix()
    abs_rule = "//" + (posix[0].lower() + posix[2:] if len(posix) > 1 and posix[1] == ":" else posix.lstrip("/")) + "/**"
    return ["Read", "Glob", "Grep", "Edit(./vault/**)", "Write(./vault/**)", f"Edit({real_rule})",
            f"Write({real_rule})", f"Edit({abs_rule})", f"Write({abs_rule})",
            # 윈도의 Claude Code는 명령을 Bash 대신 PowerShell 도구로 돌리기도 한다 (둘 다 같은 두 스크립트만)
            "Bash(python tools/fetch_game_info.py *)", "Bash(python tools/review_sync.py *)",
            "PowerShell(python tools/fetch_game_info.py *)", "PowerShell(python tools/review_sync.py *)",
            # 리뷰 정리: 이미지 후보 모으기·웹에서 그림 찾기
            "Bash(python tools/media_fetch.py *)", "PowerShell(python tools/media_fetch.py *)",
            "WebSearch", "WebFetch"]


def run_organize(root: Path, vault: Path, game: str | None = None, model: str = "sonnet",
                 timeout: int = 1200) -> dict:
    """반환: {ok, result(Claude 보고), error, seconds, cost}. 끝나면 리뷰 노트를 동기화한다."""
    t0 = time.time()
    exe = find_claude()
    if not exe:
        return {"ok": False, "error": "Claude Code를 찾을 수 없습니다 (claude 명령)."}
    # 볼트가 다른 곳(OneDrive 등)에 있으면 root/vault는 연결(junction)이다. Claude는 실제 경로로 권한을 따지므로
    # 실제 경로 규칙과 --add-dir을 함께 준다. (점검: ./vault 규칙만으로는 연결 너머 쓰기가 거절됨)
    real = vault.resolve()
    allowed = allowed_tools(real)
    prompt = f"/organize {game}" if game else "/organize"
    try:  # 보통 프로그램 폴더의 vault는 볼트로 가는 연결이다. 다른 볼트면 경로를 알려 준다 (점검용 볼트 등)
        other = vault.resolve() != (root / "vault").resolve()
    except OSError:
        other = True
    if other:
        prompt += f' --vault "{real}"'
    args = [exe, "-p", prompt, "--output-format", "json", "--model", model,
            "--permission-mode", "dontAsk", "--strict-mcp-config", "--add-dir", str(real),
            "--allowedTools", *allowed, "--no-session-persistence"]
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)  # 구독 계정으로 실행
    log = root / "data" / "organize.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    out: dict = {"ok": False}
    try:
        r = subprocess.run(args, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, env=env)
        try:
            data = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            data = {}
        out = {"ok": r.returncode == 0 and not data.get("is_error"), "result": data.get("result", ""),
               "cost": data.get("total_cost_usd"), "error": "" if r.returncode == 0 else (r.stderr or r.stdout)[-800:]}
        raw = r.stdout[-4000:] + "\n" + r.stderr[-2000:]
    except subprocess.TimeoutExpired:
        out = {"ok": False, "error": f"{timeout // 60}분이 지나 중단했습니다."}
        raw = "timeout"
    except OSError as e:
        out = {"ok": False, "error": str(e)}
        raw = str(e)
    # Claude가 동기화를 빼먹었거나 실패해도 리뷰 노트는 맞춰 둔다
    for g in ([vault / "Games" / game] if game else review_sync.list_games(vault)):
        if g.exists():
            review_sync.sync_game(g, build=False)
    try:  # 위키는 마지막에 한 번만 다시 만든다
        from tools import wiki_build
        wiki_build.build_all(vault)
    except Exception as e:  # noqa: BLE001
        out.setdefault("error", f"위키: {e}")
    out["seconds"] = round(time.time() - t0)
    out["remaining"] = inbox_count(vault, game)
    with log.open("a", encoding="utf-8") as f:
        f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} {prompt} ({out['seconds']}s)\n{raw}\n")
    return out


def open_conversation(root: Path, game: str | None = None) -> None:
    """대화로 수정: 터미널 창에서 Claude Code를 연다 (사용자가 직접 대화)."""
    exe = find_claude() or "claude"
    prompt = f"/organize {game}" if game else "/organize"
    wt = shutil.which("wt")
    if wt:
        subprocess.Popen([wt, "-d", str(root), exe, prompt], cwd=root)
    else:
        subprocess.Popen([exe, prompt], cwd=root, creationflags=subprocess.CREATE_NEW_CONSOLE)
