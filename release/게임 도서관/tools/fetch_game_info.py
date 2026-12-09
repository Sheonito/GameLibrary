"""스팀에서 게임 정보(대표 이미지, 소개, 장르, 개발사, 출시일)를 가져온다.

API 키가 필요 없고 표준 라이브러리만 사용한다.

사용 예:
    # 실행 파일 경로로 앱 ID를 찾아서 저장
    python tools/fetch_game_info.py --exe "D:/Steam/steamapps/common/Hades/x64/Hades.exe" --out "vault/Games/Hades"

    # 앱 ID를 알고 있을 때
    python tools/fetch_game_info.py --appid 1145360 --out "vault/Games/Hades"

    # 이름으로 후보만 검색 (저장하지 않음)
    python tools/fetch_game_info.py --search "하데스"

    # 안드로이드 게임 (폰 화면으로 캡처한 것, exe_path가 "android:<패키지>")
    python tools/fetch_game_info.py --exe "android:com.supercell.clashofclans" --out "vault/Games/클래시 오브 클랜"

결과:
    <out>/store.json  상점 정보 (아래 FIELDS)
    <out>/cover.jpg   대표 이미지
    표준 출력에 JSON 한 줄 ({"ok": true, ...} 또는 {"ok": false, "error": ..., "candidates": [...]})
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USER_AGENT = "GameReferenceTool/0.1"
TIMEOUT = 15


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def get_json(url: str) -> dict:
    return json.loads(http_get(url).decode("utf-8"))


# ---------------------------------------------------------------- 앱 ID 찾기

def appid_from_exe(exe_path: str) -> int | None:
    """실행 파일이 steamapps/common/<installdir>/ 아래에 있으면 appmanifest로 앱 ID를 찾는다."""
    parts = Path(exe_path).resolve().parts
    lower = [p.lower() for p in parts]
    for i in range(len(lower) - 2, 0, -1):
        if lower[i] == "common" and lower[i - 1] == "steamapps":
            steamapps = Path(*parts[:i])
            installdir = parts[i + 1]
            break
    else:
        return None

    pattern = re.compile(r'"installdir"\s+"([^"]*)"', re.IGNORECASE)
    for manifest in steamapps.glob("appmanifest_*.acf"):
        try:
            text = manifest.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = pattern.search(text)
        if m and m.group(1).lower() == installdir.lower():
            appid = re.search(r'"appid"\s+"(\d+)"', text)
            if appid:
                return int(appid.group(1))
    return None


def search_store(term: str, limit: int = 5) -> list[dict]:
    q = urllib.parse.urlencode({"term": term, "l": "koreana", "cc": "KR"})
    data = get_json(f"https://store.steampowered.com/api/storesearch/?{q}")
    return [
        {"appid": item["id"], "name": item.get("name", ""), "image": item.get("tiny_image", "")}
        for item in data.get("items", [])[:limit]
    ]


def exact_match(cands: list[dict], term: str) -> int | None:
    """후보 중 이름이 정확히 같은(띄어쓰기·기호·대소문자 무시) 게임이 하나뿐이면 그 앱 ID."""
    def norm(s):
        return re.sub(r"[\W_]+", "", str(s)).casefold()
    hit = [c["appid"] for c in cands if norm(c["name"]) == norm(term)]
    return hit[0] if len(hit) == 1 else None


# ---------------------------------------------------------------- 상점 정보

def strip_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.IGNORECASE)
    # 제목/문단/목록이 앞뒤 글자와 붙지 않도록 블록 태그 경계에 줄바꿈을 넣는다
    text = re.sub(r"</?(h[1-6]|p|li|ul|ol|div)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def fetch_details(appid: int) -> dict:
    q = urllib.parse.urlencode({"appids": appid, "l": "koreana", "cc": "KR"})
    data = get_json(f"https://store.steampowered.com/api/appdetails?{q}")
    entry = data.get(str(appid)) or {}
    if not entry.get("success"):
        raise LookupError(f"스팀 상점에서 앱 {appid}을(를) 찾지 못했습니다")
    return entry["data"]


def build_info(appid: int) -> dict:
    d = fetch_details(appid)
    return {
        "steam_appid": appid,
        "name": d.get("name", ""),
        "short_description": strip_html(d.get("short_description", "")),
        "about": strip_html(d.get("about_the_game", ""))[:4000],
        "genres": [g.get("description", "") for g in d.get("genres", [])],
        "developers": d.get("developers", []),
        "publishers": d.get("publishers", []),
        "release_date": (d.get("release_date") or {}).get("date", ""),
        "header_image": d.get("header_image", ""),
        "store_url": f"https://store.steampowered.com/app/{appid}/",
        "recommendations": (d.get("recommendations") or {}).get("total"),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------- 안드로이드 (Google Play)

PLAY_GENRES = {
    "ACTION": "액션", "ADVENTURE": "어드벤처", "ARCADE": "아케이드", "BOARD": "보드", "CARD": "카드",
    "CASINO": "카지노", "CASUAL": "캐주얼", "EDUCATIONAL": "교육", "MUSIC": "음악", "PUZZLE": "퍼즐",
    "RACING": "레이싱", "ROLE_PLAYING": "롤플레잉", "SIMULATION": "시뮬레이션", "SPORTS": "스포츠",
    "STRATEGY": "전략", "TRIVIA": "퀴즈", "WORD": "단어",
}


def play_info(package: str) -> dict:
    """Google Play 상점 페이지에서 이름·소개·장르·개발사·대표 이미지. 상점에 없으면 LookupError."""
    if not re.fullmatch(r"[A-Za-z][\w.]*", package):
        raise ValueError(f"패키지 이름이 이상합니다: {package}")
    url = f"https://play.google.com/store/apps/details?id={package}&hl=ko&gl=KR"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "ko-KR"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            page = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise LookupError(f"Google Play에 없는 앱입니다: {package}") from e
        raise
    ld: dict = {}
    for block in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S):
        try:
            d = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and d.get("@type") == "SoftwareApplication":
            ld = d
            break

    def meta(key: str) -> str:
        m = re.search(r'<meta (?:property|name)="' + re.escape(key) + r'" content="([^"]*)"', page)
        return html.unescape(m.group(1)) if m else ""

    about = ""
    m = re.search(r'data-g-id="description"[^>]*>(.*?)</div>', page, re.S)
    if m:
        about = re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", m.group(1)))
        about = re.sub(r"\n{3,}", "\n\n", html.unescape(about)).strip()
    name = ld.get("name") or re.sub(r"\s*-\s*Google Play.*$", "", meta("og:title"))
    if not name:
        raise LookupError(f"Google Play 페이지에서 이름을 찾지 못했습니다: {package}")
    cat = str(ld.get("applicationCategory") or "")
    genre = PLAY_GENRES.get(cat.removeprefix("GAME_"), "") if cat.startswith("GAME") else ""
    author = ld.get("author") or {}
    dev = author.get("name", "") if isinstance(author, dict) else ""
    return {
        "steam_appid": None,
        "platform": "android",
        "package": package,
        "name": html.unescape(name),
        "short_description": html.unescape(ld.get("description") or ""),
        "about": (about or meta("description"))[:4000],
        "genres": [genre] if genre else [],
        "developers": [dev] if dev else [],
        "publishers": [],
        "release_date": "",
        "header_image": meta("og:image") or ld.get("image", ""),
        "store_url": f"https://play.google.com/store/apps/details?id={package}",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def save(info: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "store.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    cover = None
    if info.get("header_image"):
        try:
            (out_dir / "cover.jpg").write_bytes(http_get(info["header_image"]))
            cover = str(out_dir / "cover.jpg")
        except Exception:
            cover = None
    return {"store_json": str(out_dir / "store.json"), "cover": cover}


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", help="게임 실행 파일 경로")
    ap.add_argument("--appid", type=int, help="스팀 앱 ID")
    ap.add_argument("--name", help="게임 이름 (앱 ID를 못 찾을 때 검색에 사용)")
    ap.add_argument("--search", help="이름으로 후보만 검색하고 종료")
    ap.add_argument("--android", help="안드로이드 패키지 이름 (Google Play에서 가져옴). --exe \"android:<패키지>\"도 같음")
    ap.add_argument("--out", help="저장할 폴더 (예: vault/Games/<게임>)")
    args = ap.parse_args(argv)

    def emit(obj: dict) -> int:
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(obj, ensure_ascii=False))
        return 0 if obj.get("ok") else 1

    try:
        if args.search:
            return emit({"ok": True, "candidates": search_store(args.search)})

        package = args.android or (args.exe[len("android:"):] if args.exe and args.exe.startswith("android:") else None)
        if package:
            info = play_info(package)
            result = {"ok": True, "source": "google_play", "package": package, "name": info["name"]}
            if args.out:
                result.update(save(info, Path(args.out)))
            else:
                result["info"] = info
            return emit(result)

        appid = args.appid
        source = "appid"
        if appid is None and args.exe:
            appid = appid_from_exe(args.exe)
            source = "appmanifest"
        if appid is None:
            term = args.name or (Path(args.exe).stem if args.exe else None)
            if not term:
                return emit({"ok": False, "error": "--exe, --appid, --name 중 하나가 필요합니다"})
            cands = search_store(term)
            exact = exact_match(cands, term)
            if exact:  # 이름이 정확히 같은 게임이 하나면 그것 (리뷰부터 쓴 게임은 이름만 있다)
                appid, source = exact, "name_exact"
            else:
                return emit({
                    "ok": False,
                    "error": "앱 ID를 확정하지 못했습니다. 후보 중 하나를 --appid로 지정하세요",
                    "candidates": cands,
                })

        info = build_info(appid)
        result = {"ok": True, "source": source, "steam_appid": appid, "name": info["name"]}
        if args.out:
            result.update(save(info, Path(args.out)))
        else:
            result["info"] = info
        return emit(result)
    except Exception as e:  # 네트워크 오류 등
        return emit({"ok": False, "error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    raise SystemExit(main())
