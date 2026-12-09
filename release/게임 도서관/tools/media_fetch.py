"""리뷰에 붙일 이미지 후보 모으기 (표준 라이브러리 + ffmpeg만 사용 — Claude가 `python tools/media_fetch.py …`로도 실행한다).

후보는 게임 폴더의 media/cands/ 에 JPG로 저장하고 cands.json에 목록을 둔다.
  kind: store(스토어 스크린샷) · trailer(스토어 트레일러 장면) · youtube(유튜브 영상 장면/썸네일) · web(웹 이미지) · capture(내 캡처)

명령:
  python tools/media_fetch.py collect "<게임>"                 스토어·트레일러·유튜브·내 캡처에서 모으기
  python tools/media_fetch.py add-url "<게임>" "<주소>" --label "웹 · 나무위키"   이미지 주소(또는 유튜브 링크)를 후보에 넣기
  python tools/media_fetch.py youtube "<게임>" "<검색어>"       유튜브에서 더 찾기
  python tools/media_fetch.py sheets "<게임>"                  후보를 번호 붙인 모음 이미지로 (Claude가 보고 고를 때)
  공통: --vault "<볼트 경로>"
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/130.0 Safari/537.36", "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6"}
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
MAX_W = 1280
KIND_ORDER = ["capture", "store", "trailer", "youtube", "web"]


# ---------------------------------------------------------------- 도구 찾기

def _local_cfg() -> dict:
    try:
        return json.loads((ROOT / "config" / "local.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def find_ffmpeg() -> str | None:
    p = _local_cfg().get("ffmpeg")
    if p and Path(p).exists():
        return p
    return shutil.which("ffmpeg")


def find_ytdlp() -> str | None:
    p = _local_cfg().get("ytdlp")
    if p and Path(p).exists():
        return p
    found = shutil.which("yt-dlp")
    if found:
        return found
    wg = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet"
    for c in [wg / "Links" / "yt-dlp.exe", *sorted(wg.glob("Packages/yt-dlp.yt-dlp_*/yt-dlp.exe"))]:
        if c.exists():
            return str(c)
    return None


def _run(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                          stdin=subprocess.DEVNULL)


def http_get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- 후보 목록

def cands_dir(gdir: Path) -> Path:
    return gdir / "media" / "cands"


def load(gdir: Path) -> list[dict]:
    try:
        items = json.loads((cands_dir(gdir) / "cands.json").read_text(encoding="utf-8"))
        return [c for c in items if (gdir / c["file"]).exists()]
    except (OSError, ValueError, KeyError):
        return []


def save(gdir: Path, items: list[dict]) -> None:
    d = cands_dir(gdir)
    d.mkdir(parents=True, exist_ok=True)
    items.sort(key=lambda c: (KIND_ORDER.index(c["kind"]) if c["kind"] in KIND_ORDER else 9, c.get("order", 0)))
    tmp = d / "cands.json.tmp"
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / "cands.json")


def _next_id(items: list[dict]) -> str:
    n = max([int(c["id"][1:]) for c in items if re.fullmatch(r"c\d+", c.get("id", ""))] + [0]) + 1
    return f"c{n:02d}"


def _key(src: str, t: float | None) -> str:
    return f"{src}|{round(t or 0)}"


def _mmss(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


class Bag:
    """한 번 모으는 동안 쓰는 후보 목록 (중복 막기 + 저장)."""

    def __init__(self, gdir: Path, ffmpeg: str | None):
        self.gdir, self.ffmpeg = gdir, ffmpeg
        self.items = load(gdir)
        self.keys = {_key(c.get("src", ""), c.get("t")) for c in self.items}
        self.added: list[dict] = []

    def has(self, src: str, t: float | None = None) -> bool:
        return _key(src, t) in self.keys

    def _out(self) -> tuple[str, Path]:
        cid = _next_id(self.items)
        d = cands_dir(self.gdir)
        d.mkdir(parents=True, exist_ok=True)
        return cid, d / f"{cid}.jpg"

    def add(self, kind: str, label: str, src: str, *, data: bytes | None = None, frame_of: str | None = None,
            t: float | None = None, file: str | None = None, order: int = 0, origin: str = "") -> dict | None:
        """data(그림 바이트)나 frame_of(영상 주소 + t초)로 JPG를 만든다. file이 있으면 그 파일을 그대로 가리킨다(내 캡처)."""
        if self.has(src, t):
            return None
        if file:
            item = {"id": _next_id(self.items), "kind": kind, "label": label, "src": src, "file": file}
        else:
            cid, out = self._out()
            ok = _frame(self.ffmpeg, frame_of, t or 0, out) if frame_of else _store_image(self.ffmpeg, data or b"", out)
            if not ok:
                return None
            item = {"id": cid, "kind": kind, "label": label, "src": src,
                    "file": out.relative_to(self.gdir).as_posix()}
        if t is not None:
            item["t"] = round(t, 1)
        if origin:
            item["origin"] = origin
        item["order"] = order
        self.items.append(item)
        self.keys.add(_key(src, t))
        self.added.append(item)
        save(self.gdir, self.items)
        return item


# ---------------------------------------------------------------- 그림 만들기 (ffmpeg)

def _store_image(ffmpeg: str | None, data: bytes, out: Path) -> bool:
    if len(data) < 2000:  # 빈 그림·오류 페이지
        return False
    if not ffmpeg:
        if data[:3] == b"\xff\xd8\xff":
            out.write_bytes(data)
            return True
        return False
    with tempfile.NamedTemporaryFile(delete=False, suffix=".img") as f:
        f.write(data)
        src = f.name
    try:
        r = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-frames:v", "1",
                  "-vf", f"scale='min({MAX_W},iw)':-2", "-q:v", "3", str(out)], timeout=40)
        return r.returncode == 0 and out.exists() and out.stat().st_size > 1500
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        os.unlink(src)


def _frame(ffmpeg: str | None, video: str, t: float, out: Path) -> bool:
    if not ffmpeg:
        return False
    try:
        r = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", video,
                  "-frames:v", "1", "-vf", f"scale='min({MAX_W},iw)':-2", "-q:v", "3", str(out)], timeout=60)
        if r.returncode == 0 and out.exists() and out.stat().st_size > 15000:  # 단색 화면(장면 전환)은 아주 작다
            return True
        out.unlink(missing_ok=True)
        return False
    except (OSError, subprocess.TimeoutExpired):
        return False


def _duration(ffmpeg: str | None, video: str) -> float:
    if not ffmpeg:
        return 0.0
    probe = str(Path(ffmpeg).with_name("ffprobe.exe" if ffmpeg.lower().endswith(".exe") else "ffprobe"))
    try:
        r = _run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video], timeout=40)
        return float(r.stdout.decode().strip().splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0.0


# ---------------------------------------------------------------- 출처별

def from_captures(bag: Bag) -> int:
    n = 0
    cdir = bag.gdir / "captures"
    for p in sorted(cdir.glob("*.md")) if cdir.exists() else []:
        text = p.read_text(encoding="utf-8")
        m = re.search(r"^marked_image:\s*\"?([^\"\n]+)\"?\s*$", text, re.M)
        if not m or not m.group(1).strip() or re.search(r"^media:\s*(note|web)\s*$", text, re.M):
            continue
        f = (cdir / m.group(1).strip())
        if not f.exists():
            continue
        cid = p.stem
        when = f"{cid[4:6]}/{cid[6:8]} {cid[9:11]}:{cid[11:13]}" if re.fullmatch(r"\d{8}-\d{6}", cid) else cid
        if bag.add("capture", f"내 캡처 {when}", f"capture:{cid}", file=f.relative_to(bag.gdir).as_posix(), order=n):
            n += 1
    return n


def from_steam(bag: Bag, appid: int, shots: bool = True, trailer: bool = True, log=print) -> int:
    n = 0
    try:
        d = json.loads(http_get(f"https://store.steampowered.com/api/appdetails?appids={appid}&l=koreana"))
        data = d[str(appid)]["data"]
    except Exception as e:  # noqa: BLE001
        log(f"스팀 정보 실패: {e}")
        return 0
    if shots:
        for i, s in enumerate((data.get("screenshots") or [])[:8], 1):
            url = s.get("path_full") or s.get("path_thumbnail")
            if not url or bag.has(url):
                continue
            try:
                if bag.add("store", f"스팀 스크린샷 {i}", url, data=http_get(url), order=i):
                    n += 1
            except Exception:  # noqa: BLE001
                pass
    if trailer:
        movies = sorted(data.get("movies") or [], key=lambda m: not m.get("highlight"))[:2]
        for mi, m in enumerate(movies):
            video = m.get("hls_h264") or (m.get("mp4") or {}).get("max") or (m.get("webm") or {}).get("max")
            if not video:
                continue
            dur = _duration(bag.ffmpeg, video) or 60.0
            name = (m.get("name") or "트레일러").strip()
            page = f"https://store.steampowered.com/app/{appid}/"
            for k, frac in enumerate([0.12, 0.3, 0.5, 0.7, 0.88] if mi == 0 else [0.3, 0.6]):
                t = dur * frac
                if bag.add("trailer", f"트레일러 장면 {_mmss(t)}", page + f"#movie{m.get('id', mi)}", frame_of=video, t=t,
                           order=mi * 10 + k, origin=name):
                    n += 1
    return n


def from_play(bag: Bag, package: str, shots: bool = True, trailer: bool = True, ytdlp: str | None = None,
              log=print) -> int:
    n = 0
    url = f"https://play.google.com/store/apps/details?id={urllib.parse.quote(package)}&hl=ko"
    try:
        page = http_get(url).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        log(f"구글 플레이 실패: {e}")
        return 0
    if shots:
        imgs = re.findall(r'<img[^>]+src="(https://play-lh\.googleusercontent\.com/[^"]+)"[^>]*alt="([^"]*)"', page)
        seen = []
        for src, alt in imgs:
            if ("스크린샷" in alt or "screenshot" in alt.lower()) and src not in seen:
                seen.append(src)
        for i, src in enumerate(seen[:8], 1):
            big = re.sub(r"=w\d+-h\d+[^\"]*$|=s\d+[^\"]*$", "", src) + "=w1280"
            if bag.has(big):
                continue
            try:
                if bag.add("store", f"구글 플레이 스크린샷 {i}", big, data=http_get(big), order=i):
                    n += 1
            except Exception:  # noqa: BLE001
                pass
    if trailer:
        m = re.search(r"youtube\.com/embed/([\w-]{11})", page)
        if m:
            n += youtube_video(bag, m.group(1), "트레일러", ytdlp, kind="trailer", frames=4)
    return n


def youtube_search(query: str, n: int = 3) -> list[dict]:
    """키 없이 유튜브 검색 결과 앞쪽 영상들. [{id, title, seconds}]"""
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query) + "&hl=ko&gl=KR"
    try:
        page = http_get(url).decode("utf-8", "replace")
        m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});\s*</script>", page, re.S)
        data = json.loads(m.group(1)) if m else {}
    except Exception:  # noqa: BLE001
        return []
    out: list[dict] = []

    def walk(o):
        if len(out) >= n:
            return
        if isinstance(o, dict):
            v = o.get("videoRenderer")
            if isinstance(v, dict) and v.get("videoId"):
                title = "".join(r.get("text", "") for r in (v.get("title") or {}).get("runs", []))
                length = (v.get("lengthText") or {}).get("simpleText", "")
                secs = 0
                for part in length.split(":"):
                    secs = secs * 60 + int(part) if part.isdigit() else secs
                if secs == 0 or secs > 30:  # 쇼츠·아주 짧은 영상은 뺀다
                    out.append({"id": v["videoId"], "title": title, "seconds": secs})
                return
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(data)
    return out


def _yt_stream(ytdlp: str | None, vid: str) -> str | None:
    if not ytdlp:
        return None
    try:
        r = _run([ytdlp, "-g", "--no-warnings", "--no-playlist", "-f", "b[height<=720][vcodec!=none]/bv*[height<=720]/b",
                  f"https://www.youtube.com/watch?v={vid}"], timeout=90)
        lines = [l for l in r.stdout.decode("utf-8", "replace").splitlines() if l.startswith("http")]
        return lines[0] if lines else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def youtube_video(bag: Bag, vid: str, title: str, ytdlp: str | None, kind: str = "youtube", frames: int = 5,
                  seconds: int = 0, times: list[float] | None = None) -> int:
    """영상 장면(yt-dlp가 있으면) + 썸네일."""
    n = 0
    short = re.sub(r"\s+", " ", title).strip()
    short = short if len(short) <= 22 else short[:21] + "…"
    head = "트레일러" if kind == "trailer" else f"유튜브 · {short}"
    stream = _yt_stream(ytdlp, vid)
    if stream:
        dur = seconds or _duration(bag.ffmpeg, stream) or 300
        span = min(dur, 1200)  # 긴 영상은 앞 20분 안에서
        ts = times or [span * f for f in ([0.1, 0.3, 0.5, 0.7, 0.9][:frames] if frames >= 5 else
                                          [0.2, 0.45, 0.7, 0.9][:frames])]
        for k, t in enumerate(ts):
            src = f"https://www.youtube.com/watch?v={vid}&t={int(t)}s"
            if bag.add(kind, f"{head} {_mmss(t)}", src, frame_of=stream, t=t, order=k, origin=title):
                n += 1
    src = f"https://www.youtube.com/watch?v={vid}"
    if not bag.has(src):
        for q in ("maxresdefault", "sddefault", "hqdefault"):
            try:
                data = http_get(f"https://i.ytimg.com/vi/{vid}/{q}.jpg")
            except Exception:  # noqa: BLE001
                continue
            if bag.add(kind, f"{head} 썸네일", src, data=data, order=99, origin=title):
                n += 1
            break
    return n


def from_youtube(bag: Bag, query: str, ytdlp: str | None, videos: int = 2) -> int:
    n = 0
    for v in youtube_search(query, videos):
        n += youtube_video(bag, v["id"], v["title"], ytdlp, seconds=v["seconds"])
    return n


# ---------------------------------------------------------------- 한꺼번에

ALL_SOURCES = ["store", "trailer", "youtube", "web", "capture"]


def collect(gdir: Path, ffmpeg: str | None = None, ytdlp: str | None = None, sources: list[str] | None = None,
            log=print) -> dict:
    ffmpeg = ffmpeg or find_ffmpeg()
    ytdlp = ytdlp if ytdlp is not None else find_ytdlp()
    src = set(sources or ALL_SOURCES)
    bag = Bag(gdir, ffmpeg)
    try:
        store = json.loads((gdir / "store.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        store = {}
    name = store.get("name") or gdir.name
    counts = {}
    if "capture" in src:
        counts["capture"] = from_captures(bag)
    if store.get("steam_appid") and ({"store", "trailer"} & src):
        counts["steam"] = from_steam(bag, int(store["steam_appid"]), "store" in src, "trailer" in src, log=log)
    elif store.get("package") and ({"store", "trailer"} & src):
        counts["play"] = from_play(bag, store["package"], "store" in src, "trailer" in src, ytdlp, log=log)
    if "youtube" in src:
        counts["youtube"] = from_youtube(bag, f"{name} 게임 플레이", ytdlp)
    return {"ok": True, "added": len(bag.added), "total": len(bag.items), "counts": counts,
            "ytdlp": bool(ytdlp), "ffmpeg": bool(ffmpeg)}


def add_url(gdir: Path, url: str, label: str = "", ffmpeg: str | None = None, ytdlp: str | None = None) -> dict:
    """이미지 주소 → 후보. 유튜브 링크면 t= 시점 장면(yt-dlp가 있으면) 또는 썸네일."""
    ffmpeg = ffmpeg or find_ffmpeg()
    url = url.strip()
    if not re.match(r"https?://", url):
        raise ValueError("http로 시작하는 주소를 넣어 주세요")
    bag = Bag(gdir, ffmpeg)
    m = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/)|youtu\.be/)([\w-]{11})", url)
    if m:
        vid = m.group(1)
        tm = re.search(r"[?&#]t=(\d+h)?(\d+m)?(\d+)s?", url)
        t = None
        if tm:
            t = (int((tm.group(1) or "0h")[:-1]) * 3600 + int((tm.group(2) or "0m")[:-1]) * 60 + int(tm.group(3)))
        ytdlp = ytdlp if ytdlp is not None else find_ytdlp()
        before = len(bag.added)
        youtube_video(bag, vid, label or "링크한 영상", ytdlp, frames=0 if t is not None else 3,
                      times=[float(t)] if t is not None else None)
        added = bag.added[before:]
        if not added:
            raise ValueError("영상에서 그림을 가져오지 못했어요")
        return {"ok": True, "items": added}
    if bag.has(url):
        return {"ok": True, "items": [c for c in bag.items if c.get("src") == url]}
    try:
        data = http_get(url)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"그림을 받지 못했어요: {e}") from e
    if data[:200].lstrip().lower().startswith((b"<!doctype", b"<html")):
        # 웹 페이지 주소면 대표 이미지(og:image)를 쓴다
        page = data.decode("utf-8", "replace")
        og = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page) or \
            re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', page)
        if not og:
            raise ValueError("이 페이지에서 그림을 찾지 못했어요. 그림 주소를 넣어 주세요")
        img = urllib.parse.urljoin(url, html.unescape(og.group(1)))
        data = http_get(img)
    host = urllib.parse.urlparse(url).hostname or ""
    item = bag.add("web", label or f"웹 · {host.removeprefix('www.')}", url, data=data)
    if not item:
        raise ValueError("그림 형식이 아니거나 너무 작아요")
    return {"ok": True, "items": [item]}


def sheets(gdir: Path, ffmpeg: str | None = None, per: int = 12) -> list[str]:
    """후보를 번호 붙인 모음 이미지(4×3)로. Claude가 적은 토큰으로 훑어보고 고르게."""
    ffmpeg = ffmpeg or find_ffmpeg()
    items = load(gdir)
    if not ffmpeg or not items:
        return []
    out_dir = cands_dir(gdir) / "sheets"
    if out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    font = "C\\:/Windows/Fonts/arialbd.ttf" if Path("C:/Windows/Fonts/arialbd.ttf").exists() else ""
    paths = []
    for si in range(0, len(items), per):
        group = items[si:si + per]
        args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
        for c in group:
            args += ["-i", str(gdir / c["file"])]
        chains = []
        for i, c in enumerate(group):
            label = (f",drawbox=x=0:y=0:w=64:h=30:color=black@0.75:t=fill,drawtext=fontfile='{font}':text='{c['id']}'"
                     f":x=7:y=5:fontsize=20:fontcolor=white") if font else ""
            chains.append(f"[{i}:v]scale=400:224:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                          f"pad='max(iw,400)':'max(ih,224)':(ow-iw)/2:(oh-ih)/2:color=0x222222,crop=400:224,"
                          f"setsar=1,format=yuvj420p{label}[v{i}]")
        out = out_dir / f"sheet{si // per + 1}.jpg"
        if len(group) == 1:
            fc = ";".join(chains).replace("[v0]", "")
        else:
            layout = "|".join(f"{(i % 4) * 400}_{(i // 4) * 224}" for i in range(len(group)))
            fc = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(len(group))) + \
                f"xstack=inputs={len(group)}:layout={layout}:fill=0x111111"
        try:
            r = _run(args + ["-filter_complex", fc, "-frames:v", "1", "-q:v", "4", str(out)], timeout=90)
            if r.returncode == 0 and out.exists():
                paths.append(str(out))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return paths


# ---------------------------------------------------------------- 명령줄

def _game_dir(vault: Path, game: str) -> Path:
    g = (vault / "Games" / game)
    if not g.is_dir():
        raise SystemExit(json.dumps({"ok": False, "error": f"게임 폴더가 없어요: {g}"}, ensure_ascii=False))
    return g


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["collect", "add-url", "youtube", "sheets", "list"])
    ap.add_argument("game")
    ap.add_argument("arg", nargs="?", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--vault", default="")
    ap.add_argument("--sources", default="")
    a = ap.parse_args()
    vault = Path(a.vault) if a.vault else Path(_local_cfg().get("vault") or ROOT / "vault")
    g = _game_dir(vault, a.game)
    t0 = time.time()
    try:
        if a.cmd == "collect":
            res = collect(g, sources=[s for s in a.sources.split(",") if s] or None)
        elif a.cmd == "add-url":
            res = add_url(g, a.arg, a.label)
        elif a.cmd == "youtube":
            bag = Bag(g, find_ffmpeg())
            from_youtube(bag, a.arg or f"{a.game} 게임 플레이", find_ytdlp(), videos=2)
            res = {"ok": True, "items": bag.added}
        elif a.cmd == "sheets":
            res = {"ok": True, "sheets": sheets(g)}
        else:
            res = {"ok": True, "items": load(g)}
    except ValueError as e:
        res = {"ok": False, "error": str(e)}
    res["seconds"] = round(time.time() - t0, 1)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
