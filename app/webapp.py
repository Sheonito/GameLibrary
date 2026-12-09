"""게임 도서관 위키를 이 PC 안에서만 열리는 작은 서버로 띄운다 (http://127.0.0.1:<포트>).

- 위키(vault/_wiki)와 이미지·영상(vault/Games/...)을 그대로 보여 준다.
- 위키에서 고친 내용(분류 옮기기, 의견, 개념, 점수·요약 평가, 개요, 개념 정리)을 볼트의 노트에 저장한다.
- [분류] 버튼과 'Claude에게 요청' 대화창은 이 PC의 Claude Code(claude -p)를 실행한다. API 키는 쓰지 않는다.

파일(file://)로 연 위키는 예전처럼 읽기 전용으로 동작한다 (편집 버튼이 안 보임).
"""

from __future__ import annotations

import http.server
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from datetime import datetime
from email.utils import formatdate
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from tools import fetch_game_info, media_fetch
from tools import review_sync as rs
from tools import wiki_build

from . import installer
from .organizer import CREATE_NO_WINDOW, allowed_tools, find_claude, run_organize

PORTS = range(47615, 47630)
COOKIE = "gl_token"

CHAT_SYSTEM = """너는 '게임 도서관'(게임 레퍼런스 위키)의 편집 도우미다. 사용자는 개발자가 아닌 게임 기획자다. 한국어로 짧고 쉽게 답한다.

볼트 구조 (vault/):
- Games/<게임>/<게임>.md : 게임 문서의 원본 노트. 점수 score, <!-- auto:intro --> 개요(게임 소개), ## 요약 평가,
  ## 다른 게임과의 차이 (게임마다 '### [[다른 게임]]' 소제목 + 문단).
- Games/<게임>/captures/<id>.md : 캡처 노트. frontmatter의 section(훅/핵심 재미/차별점/장점/아쉬운 점/미분류), section_by, area, status,
  concepts(키워드 목록). 본문은 이미지 줄(![[…]])과 사용자의 의견.
- Concepts/<키워드>.md : 키워드 문서의 원본. '## 정의'(한두 문장, 각주에 쓰임), '## 정리'(= 내 기획에 가져갈 점, 사람이 쓰는 곳),
  '## 관련 키워드'([[이름]] 목록, 선택), '<!-- auto:cases -->'는 자동.
- 글에서 [[이름]] 은 위키 링크다. 있는 게임·키워드면 파란 링크, 없으면 빨간 링크(아직 없는 문서)가 된다.

규칙:
- 캡처 노트가 원본이다. 리뷰 노트·키워드 노트의 <!-- auto:… --> 블록은 직접 고치지 말고, 캡처 노트를 고친 뒤 `python tools/review_sync.py --game "<게임>"`을 실행한다 (위키도 같이 갱신된다).
- 분류를 옮기면 section과 section_by: user, status: sorted 를 쓴다. 키워드로 묶으면 concepts 목록에 이름을 더한다.
- 키워드 문서를 만들어 달라고 하면 Concepts/<키워드>.md 를 만들고 '## 정의'를 쓴다 ('## 정리'는 사용자가 부탁할 때만).
- 노트를 고친 뒤에는 위키가 자동으로 다시 만들어진다.
- 미분류를 분류해 달라고 하면 .claude/skills/organize/SKILL.md 의 기준을 따른다.
- 사용자가 요청한 것만 고친다. 사용자가 불러 준 문장은 다듬지 말고 그대로 적는다.
- vault 밖의 파일은 고치지 않는다. 실행하는 명령은 python tools/review_sync.py 와 python tools/fetch_game_info.py 뿐이다.
- 다 하면 무엇을 바꿨는지 한두 줄로 알려 준다. 질문에는 볼트의 노트를 읽고 답한다."""

TOOL_NAMES = {"Read": "노트 읽는 중", "Glob": "노트 찾는 중", "Grep": "노트 검색 중", "Edit": "노트 고치는 중",
              "Write": "노트 쓰는 중", "Bash": "위키 갱신 중"}


def edge_path() -> str | None:
    for base in [os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.environ.get("ProgramFiles", r"C:\Program Files")]:
        p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if p.exists():
            return str(p)
    return None


def open_url(url: str) -> None:
    """앱처럼 보이는 창(주소창 없는 Edge)으로 연다. Edge가 없으면 기본 브라우저."""
    edge = edge_path()
    if edge:
        try:
            subprocess.Popen([edge, f"--app={url}"], creationflags=CREATE_NO_WINDOW)
            return
        except OSError:
            pass
    os.startfile(url)


def running_url(root: Path) -> str | None:
    """다른 게임 도서관이 이미 서버를 띄웠으면 그 주소 (data/server.json)."""
    try:
        info = json.loads((root / "data" / "server.json").read_text(encoding="utf-8"))
        return f"http://127.0.0.1:{int(info['port'])}"
    except (OSError, ValueError, KeyError):
        return None


def alive(url: str) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(url + "/api/ping", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def live_url(root: Path) -> str | None:
    """data/server.json의 위키 서버가 정말 이 PC의 그 프로세스로 살아 있으면 주소 (남은 파일·다른 서버 무시)."""
    import urllib.request
    try:
        info = json.loads((root / "data" / "server.json").read_text(encoding="utf-8"))
        url = f"http://127.0.0.1:{int(info['port'])}"
        with urllib.request.urlopen(url + "/api/ping", timeout=2) as r:
            return url if json.loads(r.read().decode("utf-8")).get("pid") == info.get("pid") else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def wiki_target(page: str = "index.html", query: str = "") -> str:
    return f"{wiki_build.WIKI}/{quote(page)}" + (f"?{query}" if query else "")


def wiki_main(root: Path, vault: Path, target: str, model: str = "sonnet") -> int:
    """'게임 도서관 위키' 모드: 위키 서버를 띄우고 창을 연다. 이미 떠 있으면 창만 연다.
    창이 다 닫혀 10분 동안 요청이 없으면 스스로 끝난다."""
    url = live_url(root)
    if url:
        open_url(f"{url}/{target}")
        return 0
    srv = WikiServer(root, vault, model)
    try:
        rs.sync_concepts(vault)
        wiki_build.build_all(vault)
    except Exception as e:  # noqa: BLE001  위키를 못 만들어도 서버는 띄운다
        (root / "data").mkdir(parents=True, exist_ok=True)
        with (root / "data" / "wiki.log").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} build: {type(e).__name__}: {e}\n")
    srv.start()
    open_url(f"{srv.url}/{target}")
    srv.serve_until_idle()
    return 0


# 위키가 쓰는 파일 종류. mimetypes는 처음 한 번 윈도 레지스트리를 읽느라 0.1~0.5초 걸려서 첫 화면이 늦어진다.
_TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json",
          ".md": "text/markdown", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
          ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml", ".mp4": "video/mp4",
          ".webm": "video/webm", ".woff2": "font/woff2", ".ico": "image/x-icon"}


class _Server(http.server.ThreadingHTTPServer):
    """윈도에서는 SO_REUSEADDR이면 다른 프로그램이 쓰는 포트에도 겹쳐 열린다. 포트를 혼자 쓰도록 막는다."""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class WikiServer:
    def __init__(self, root: Path, vault: Path, model: str = "sonnet"):
        self.root, self.vault, self.model = root, vault, model
        self.token = secrets.token_urlsafe(24)
        self.port = 0
        self.httpd: http.server.ThreadingHTTPServer | None = None
        self.lock = threading.Lock()  # 노트 쓰기는 한 번에 하나
        self.organize = {"running": False, "game": None, "result": None, "stage": "", "kind": ""}
        self.on_changed = None  # (게임 이름|None) -> None : 앱 쪽 미분류 개수 등 갱신용
        self.last_seen = time.time()  # 마지막 요청 시각 (창이 다 닫히면 스스로 꺼지기 위해)
        self.busy = 0  # 진행 중인 Claude 대화 수

    # -------------------------------------------------- 시작 / 끝

    def start(self) -> int:
        handler = self._handler()
        for port in PORTS:
            try:
                self.httpd = _Server(("127.0.0.1", port), handler)
                break
            except OSError:
                continue
        if not self.httpd:
            raise OSError("위키 서버를 열 포트가 없습니다")
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        f = self.root / "data" / "server.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"port": self.port, "pid": os.getpid()}), encoding="utf-8")
        return self.port

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd = None
        try:
            f = self.root / "data" / "server.json"
            if json.loads(f.read_text(encoding="utf-8")).get("pid") == os.getpid():
                f.unlink()
        except (OSError, ValueError):
            pass

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def page_url(self, page: str = "index.html", query: str = "") -> str:
        return f"{self.url}/{wiki_build.WIKI}/{quote(page)}" + (f"?{query}" if query else "")

    def serve_until_idle(self, idle_minutes: float = 10) -> None:
        """위키 창이 다 닫혀서 한동안 요청이 없으면 끝낸다 (열린 창은 1분마다 신호를 보낸다)."""
        while self.httpd:
            time.sleep(15)
            if (not self.busy and not self.organize["running"]
                    and time.time() - self.last_seen > idle_minutes * 60):
                break
        self.stop()

    # -------------------------------------------------- 역사 (고치기 전 노트를 남겨 둔다)

    def note_of(self, kind: str, name: str) -> Path:
        if kind == "game":
            return rs.review_path(self.gdir(name))
        if kind == "kw":
            n = rs.safe_concept(name)
            if not n:
                raise ValueError("키워드 이름이 없습니다")
            return rs.concept_path(self.vault, n)
        raise ValueError("문서 종류가 이상합니다")

    def hist_dir(self, kind: str, name: str) -> Path:
        return self.vault / "_history" / kind / rs.safe_concept(name)

    def snapshot(self, kind: str, name: str, why: str) -> str | None:
        """노트의 지금 내용을 _history 에 남긴다. 마지막 기록과 같으면 남기지 않는다. 반환: 기록 ID"""
        try:
            note = self.note_of(kind, name)
        except ValueError:
            return None
        if not note.exists():
            return None
        text = note.read_text(encoding="utf-8")
        d = self.hist_dir(kind, name)
        d.mkdir(parents=True, exist_ok=True)
        idx = self._hist_index(d)
        if idx:
            last = d / f"{idx[0]['id']}.md"
            if last.exists() and last.read_text(encoding="utf-8") == text:
                return None
        hid = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        (d / f"{hid}.md").write_text(text, encoding="utf-8")
        idx.insert(0, {"id": hid, "why": why})
        for old in idx[60:]:  # 문서마다 최근 60개만
            (d / f"{old['id']}.md").unlink(missing_ok=True)
        (d / "index.json").write_text(json.dumps(idx[:60], ensure_ascii=False), encoding="utf-8")
        return hid

    @staticmethod
    def _hist_index(d: Path) -> list[dict]:
        try:
            return json.loads((d / "index.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def snapshot_all(self, why: str) -> list[tuple[str, str, str]]:
        """Claude가 볼트를 고치기 전에: 모든 게임·키워드 노트를 남긴다."""
        out = []
        for g in wiki_build.visible_games(self.vault):
            hid = self.snapshot("game", g.name, why)
            if hid:
                out.append(("game", g.name, hid))
        cdir = self.vault / rs.CONCEPTS
        for f in (sorted(cdir.glob("*.md")) if cdir.exists() else []):
            hid = self.snapshot("kw", f.stem, why)
            if hid:
                out.append(("kw", f.stem, hid))
        return out

    def prune_unchanged(self, snaps: list[tuple[str, str, str]]) -> None:
        """Claude가 고치지 않은 노트의 기록은 지운다."""
        for kind, name, hid in snaps:
            d = self.hist_dir(kind, name)
            f = d / f"{hid}.md"
            try:
                note = self.note_of(kind, name)
                same = note.exists() and f.exists() and note.read_text(encoding="utf-8") == f.read_text(encoding="utf-8")
            except ValueError:
                same = False
            if same:
                f.unlink(missing_ok=True)
                idx = [x for x in self._hist_index(d) if x["id"] != hid]
                (d / "index.json").write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")

    def history(self, kind: str, name: str) -> list[dict]:
        self.note_of(kind, name)
        d = self.hist_dir(kind, name)
        out = []
        for x in self._hist_index(d):
            if (d / f"{x['id']}.md").exists():
                try:
                    when = datetime.strptime(x["id"][:15], "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    when = x["id"]
                out.append({"id": x["id"], "when": when, "why": x.get("why", "")})
        return out

    def history_text(self, kind: str, name: str, hid: str) -> str:
        if not re.fullmatch(r"[\d\-]+", str(hid)):
            raise ValueError("기록 ID가 이상합니다")
        self.note_of(kind, name)
        f = self.hist_dir(kind, name) / f"{hid}.md"
        if not f.exists():
            raise ValueError("기록을 찾을 수 없습니다")
        return f.read_text(encoding="utf-8")

    def doc(self, kind: str, name: str) -> dict:
        if kind == "game":
            g = self.gdir(name)
            r = rs.get_review(g)
            return {"intro": wiki_build.read_review(g).get("intro", ""), "summary": r["summary"], "score": r["score"],
                    "compare": rs.get_compare_text(g)}
        if kind == "kw":
            p = rs.concept_path(self.vault, rs.safe_concept(name))
            return {"definition": rs.concept_definition(p), "summary": rs.concept_summary(p) if p.exists() else ""}
        raise ValueError("문서 종류가 이상합니다")

    # -------------------------------------------------- 볼트 도우미

    def gdir(self, game: str) -> Path:
        base = (self.vault / "Games").resolve()
        g = (self.vault / "Games" / str(game)).resolve()
        if g.parent != base or not g.is_dir():
            raise ValueError(f"게임을 찾을 수 없습니다: {game}")
        return g

    def cap_path(self, game: str, cid: str) -> Path:
        if not re.fullmatch(r"[\w\-]+", str(cid)):
            raise ValueError("캡처 ID가 이상합니다")
        p = self.gdir(game) / "captures" / f"{cid}.md"
        if not p.exists():
            raise ValueError("캡처를 찾을 수 없습니다")
        return p

    def media_url(self, path: str) -> str:
        if not path or not Path(path).exists():
            return ""
        try:
            rel = Path(path).resolve().relative_to(self.vault.resolve())
        except ValueError:
            return ""
        return "/" + "/".join(quote(p) for p in rel.parts)

    def cap_json(self, c: dict) -> dict:
        return {"id": c["id"], "section": c["section"], "section_by": c["section_by"], "area": c["area"],
                "comment": c["comment"], "concepts": c["concepts"], "status": c["status"],
                "img": wiki_build.thumb_url(self.vault, c["marked_image"]) or self.media_url(c["marked_image"]),
                "clip": self.media_url(c["clip"]),
                "when": wiki_build._when(c["id"]), "deferred": c["deferred"], "memo": c.get("memo", False),
                "review": c.get("review", ""), "quote": c.get("quote", ""), "source_label": c.get("source_label", ""),
                "source_url": c.get("source_url", "")}

    def tools_paths(self) -> tuple[str | None, str | None]:
        try:
            cfg = json.loads((self.root / "config" / "local.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            cfg = {}
        ff = cfg.get("ffmpeg") if cfg.get("ffmpeg") and Path(cfg["ffmpeg"]).exists() else shutil.which("ffmpeg")
        yt = cfg.get("ytdlp") if cfg.get("ytdlp") and Path(cfg["ytdlp"]).exists() else media_fetch.find_ytdlp()
        return ff, yt

    def review_info(self, game: str) -> dict:
        g = self.gdir(game)
        revs = rs.load_reviews(g)
        cur = rs.get_review(g)
        try:
            play = str(rs.fm_dict(rs.split_note(rs.review_path(g).read_text(encoding="utf-8"))[0]).get("play_status") or "")
        except OSError:
            play = ""
        return {"game": g.name, "review": revs[-1] if revs else None, "count": len(revs), "score": cur["score"],
                "play_status": play, "ytdlp": bool(self.tools_paths()[1]), "organize": self.organize}

    def media_list(self, game: str) -> dict:
        g = self.gdir(game)
        items = [dict(c, url=self.media_url(str(g / c["file"]))) for c in media_fetch.load(g)]
        return {"game": g.name, "items": items, "ytdlp": bool(self.tools_paths()[1])}

    def games(self) -> list[dict]:
        out = []
        for g in wiki_build.visible_games(self.vault):
            caps = rs.load_captures(g)
            out.append({"name": g.name, "total": len(caps),
                        "inbox": sum(1 for c in caps if c["section"] == rs.UNSORTED)})
        return out

    def board(self, game: str) -> dict:
        g = self.gdir(game)
        r = rs.get_review(g)
        return {"game": g.name, "sections": [rs.UNSORTED] + rs.SECTIONS,
                "caps": [self.cap_json(c) for c in rs.load_captures(g)],
                "score": r["score"], "summary": r["summary"], "page": wiki_build.href(g.name),
                "concepts": list(rs.concept_index(self.vault).keys()), "organize": self.organize}

    def changed(self, g: Path | None) -> None:
        """노트를 고친 뒤: 리뷰 노트·개념 노트·위키 다시 만들기."""
        if g is not None:
            rs.sync_game(g)  # 위키 전체도 다시 만든다
        else:
            rs.sync_concepts(self.vault)
            wiki_build.build_all(self.vault)
        if self.on_changed:
            try:
                self.on_changed(g.name if g is not None else None)
            except Exception:  # noqa: BLE001
                pass

    # -------------------------------------------------- 동작 (POST)

    def act(self, path: str, d: dict) -> dict:
        if path == "/api/media/add":  # 그림 받기는 오래 걸릴 수 있어 노트 잠금 밖에서
            g = self.gdir(d["game"])
            ff, yt = self.tools_paths()
            res = media_fetch.add_url(g, str(d.get("url", "")), str(d.get("label", "")), ff, yt)
            return {"ok": True, "items": [dict(c, url=self.media_url(str(g / c["file"]))) for c in res["items"]]}
        if path == "/api/media/youtube":
            g = self.gdir(d["game"])
            ff, yt = self.tools_paths()
            bag = media_fetch.Bag(g, ff)
            media_fetch.from_youtube(bag, str(d.get("q") or f"{g.name} 게임 플레이"), yt, videos=2)
            return {"ok": True, "items": [dict(c, url=self.media_url(str(g / c["file"]))) for c in bag.added]}
        if path == "/api/review/write":
            return self.write_review(d)
        if path == "/api/tools/ytdlp":  # 사용자가 위키에서 [설치]를 눌렀을 때만
            return self.install_ytdlp()
        with self.lock:
            if path == "/api/game/new":
                g = rs.create_game(self.vault, str(d.get("name", "")), str(d.get("platform", "PC")))
                wiki_build.build_all(self.vault)
                return {"ok": True, "game": g.name, "page": wiki_build.href(g.name)}
            if path == "/api/block/image":
                p = self.cap_path(d["game"], d["id"])
                g = self.gdir(d["game"])
                cand = d.get("cand") or None
                rs.set_block_image(g, p, str(cand) if cand else None, by="user")
                self.changed(g)
                return {"ok": True, "cap": self.cap_json(rs.read_capture(p))}
            if path == "/api/capture":
                p = self.cap_path(d["game"], d["id"])
                if "section" in d:
                    sec = d["section"]
                    if sec not in rs.SECTIONS + [rs.UNSORTED]:
                        raise ValueError("분류 이름이 이상합니다")
                    by = d.get("by") if d.get("by") in ("none", "claude", "manual", "user") else "user"  # 되돌리기
                    rs.set_capture_section(p, sec, by)
                    if sec != rs.UNSORTED:
                        rs.set_capture_fields(p, status="sorted")
                if "comment" in d:
                    rs.set_capture_comment(p, str(d["comment"]))
                if "concepts" in d:
                    rs.set_capture_concepts(p, [str(x) for x in d["concepts"]])
                g = self.gdir(d["game"])
                self.changed(g)
                return {"ok": True, "cap": self.cap_json(rs.read_capture(p))}
            if path == "/api/memo":
                g = self.gdir(d["game"])
                note = rs.write_memo(g, str(d.get("section", "")), str(d.get("text", "")))
                self.changed(g)
                return {"ok": True, "cap": self.cap_json(rs.read_capture(note))}
            if path == "/api/capture/restore":
                g = self.gdir(d["game"])
                if not re.fullmatch(r"[\w\-]+", str(d.get("id", ""))):
                    raise ValueError("캡처 ID가 이상합니다")
                rs.restore_capture(self.vault, g.name, str(d["id"]))
                self.changed(g)
                return {"ok": True}
            if path == "/api/capture/trash":
                p = self.cap_path(d["game"], d["id"])
                rs.trash_capture(self.vault, p)
                self.changed(self.gdir(d["game"]))
                return {"ok": True}
            if path == "/api/review":
                g = self.gdir(d["game"])
                self.snapshot("game", g.name, "위키에서 점수·요약 평가 고침")
                cur = rs.get_review(g)
                score = d.get("score", cur["score"])
                if score in ("", None):
                    score = None
                else:
                    score = max(0.0, min(10.0, round(float(score) * 2) / 2))
                rs.set_review(g, score, str(d.get("summary", cur["summary"])))
                self.changed(g)
                return {"ok": True}
            if path == "/api/game/trash":
                g = self.gdir(d["game"])
                tid = rs.trash_game(self.vault, g)
                self.changed(None)
                return {"ok": True, "id": tid}
            if path == "/api/game/restore":
                rs.restore_game(self.vault, str(d.get("id", "")))
                self.changed(None)
                return {"ok": True}
            if path == "/api/genres":
                g = self.gdir(d["game"])
                self.snapshot("game", g.name, "위키에서 장르 고침")
                v = d.get("genres") or []
                rs.set_genres(g, [str(x) for x in v] if isinstance(v, list) else [str(v)])
                self.changed(g)
                return {"ok": True}
            if path == "/api/intro":
                g = self.gdir(d["game"])
                self.snapshot("game", g.name, "위키에서 개요 고침")
                rs.set_intro(g, str(d.get("text", "")))
                self.changed(g)
                return {"ok": True}
            if path == "/api/compare":
                g = self.gdir(d["game"])
                self.snapshot("game", g.name, "위키에서 다른 게임과의 차이 고침")
                rs.set_compare_text(g, str(d.get("text", "")))
                self.changed(g)
                return {"ok": True}
            if path == "/api/concept":
                name = rs.safe_concept(d.get("name", ""))
                if not name:
                    raise ValueError("키워드 이름이 없습니다")
                self.snapshot("kw", name, "위키에서 키워드 문서 고침")
                if "definition" in d:
                    rs.set_concept_definition(self.vault, name, str(d.get("definition", "")))
                if "summary" in d:
                    rs.set_concept_summary(self.vault, name, str(d.get("summary", "")))
                self.changed(None)
                return {"ok": True, "page": wiki_build.kw_href(name)}
            if path == "/api/history/restore":
                kind, name = str(d.get("kind")), str(d.get("name", ""))
                text = self.history_text(kind, name, str(d.get("id", "")))
                self.snapshot(kind, name, "되돌리기 전 내용")
                note = self.note_of(kind, name)
                note.parent.mkdir(parents=True, exist_ok=True)
                note.write_text(text, encoding="utf-8")
                self.changed(self.gdir(name) if kind == "game" else None)
                return {"ok": True}
        if path == "/api/organize":
            return self.start_organize(d.get("game") or None)
        raise ValueError("알 수 없는 요청")

    def ensure_store(self, g: Path) -> None:
        """리뷰부터 쓴 PC 게임: 상점 정보(store.json)가 없으면 이름이 정확히 같은 스팀 게임에서 가져온다
        (스크린샷·트레일러 후보를 모으려면 앱 ID가 필요하다). 애매하면 Claude에게 맡긴다."""
        if (g / "store.json").exists():
            return
        try:
            fm = rs.fm_dict(rs.split_note(rs.review_path(g).read_text(encoding="utf-8"))[0])
            if str(fm.get("platform") or "PC") == "Mobile" or any(c.get("exe_path") for c in rs.load_captures(g)):
                return
            appid = fetch_game_info.exact_match(fetch_game_info.search_store(g.name), g.name)
            if appid:
                fetch_game_info.save(fetch_game_info.build_info(appid), g)
        except Exception:  # noqa: BLE001  못 가져오면 Claude가 2번 절차로 다시 해 본다
            pass

    def install_ytdlp(self) -> dict:
        if not self.tools_paths()[1]:
            ok, out = installer.winget_install("ytdlp")
            yt = media_fetch.find_ytdlp()
            if not yt:
                return {"ok": False, "error": "yt-dlp를 설치하지 못했어요. " + (out.strip().splitlines() or [""])[-1][:120]}
            cfgp = self.root / "config" / "local.json"
            try:
                cfg = json.loads(cfgp.read_text(encoding="utf-8-sig"))
                cfg["ytdlp"] = yt
                cfgp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            except (OSError, ValueError):
                pass
        return {"ok": True}

    def write_review(self, d: dict) -> dict:
        g = self.gdir(d["game"])
        draft = bool(d.get("draft"))
        if not draft and self.organize["running"]:
            return {"ok": False, "error": "Claude가 다른 정리를 하고 있어요. 끝난 뒤 다시 눌러 주세요."}
        score = d.get("score")
        score = None if score in ("", None) else max(0.0, min(10.0, round(float(score) * 2) / 2))
        with self.lock:
            self.snapshot("game", g.name, "리뷰 쓰기 전 내용")
            r = rs.write_review(g, d.get("id") or None, str(d.get("play_status", "")), score, str(d.get("text", "")),
                                [str(x) for x in (d.get("sources") or [])], "draft" if draft else "pending")
            rs.sync_game(g, build=False)
            wiki_build.build_all(self.vault)
        if not draft:
            self.start_review_job(g, r)
        return {"ok": True, "review": r}

    def start_review_job(self, g: Path, r: dict) -> None:
        """이미지 모으기 → Claude 정리(/organize <게임>: 정리 대기 리뷰를 템플릿 블록으로)."""
        self.organize.update(running=True, game=g.name, result=None, stage="이미지를 모으는 중", kind="review")

        def work():
            snaps = self.snapshot_all("Claude 리뷰 정리 전 내용")
            t0 = time.time()
            try:
                ff, yt = self.tools_paths()
                self.ensure_store(g)
                try:
                    media_fetch.collect(g, ff, yt, r.get("sources") or None, log=lambda *_: None)
                except Exception:  # noqa: BLE001  이미지가 없어도 글 정리는 한다
                    pass
                self.organize["stage"] = "Claude가 정리하는 중"
                res = run_organize(self.root, self.vault, g.name, self.model)
                left = [x for x in rs.load_reviews(g) if x["state"] == "pending"]
                if res.get("ok") and left:
                    res = {"ok": False, "error": "Claude가 리뷰를 정리하지 못했어요. 다시 눌러 주세요."}
                res["seconds"] = round(time.time() - t0)
            except Exception as e:  # noqa: BLE001
                res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            self.prune_unchanged(snaps)
            self.organize.update(running=False, stage="",
                                 result={k: res.get(k) for k in ("ok", "error", "seconds", "remaining")})
            if self.on_changed:
                try:
                    self.on_changed(g.name)
                except Exception:  # noqa: BLE001
                    pass
        threading.Thread(target=work, daemon=True).start()

    def start_organize(self, game: str | None) -> dict:
        if self.organize["running"]:
            return {"ok": False, "error": "이미 분류 중이에요."}
        if game:
            self.gdir(game)
        self.organize.update(running=True, game=game, result=None, stage="Claude가 분류하는 중", kind="organize")

        def work():
            snaps = self.snapshot_all("Claude 분류 전 내용")
            try:
                res = run_organize(self.root, self.vault, game, self.model)
            except Exception as e:  # noqa: BLE001
                res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            self.prune_unchanged(snaps)
            self.organize.update(running=False, stage="", result={k: res.get(k) for k in ("ok", "error", "seconds", "remaining")})
            if self.on_changed:
                try:
                    self.on_changed(game)
                except Exception:  # noqa: BLE001
                    pass
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    # -------------------------------------------------- Claude 대화

    def chat(self, d: dict, write) -> None:
        """claude -p 를 실행하고 진행 상황을 한 줄씩(JSON) 보낸다."""
        exe = find_claude()
        if not exe:
            write({"t": "done", "error": "이 PC에서 Claude Code를 찾지 못했어요. 설치 도우미에서 Claude Code를 설치해 주세요."})
            return
        msg = str(d.get("message", "")).strip()
        if not msg:
            write({"t": "done", "error": "요청 내용이 비었어요."})
            return
        page = d.get("page") or {}
        where = {"game": f"'{page.get('game')}' 게임 문서", "board": f"'{page.get('game')}' 보드 뷰",
                 "kw": f"'{page.get('kw')}' 키워드 문서"}.get(page.get("type"), "위키 " + str(page.get("title") or "대문"))
        prompt = f"[사용자가 지금 보고 있는 화면: {where}]\n\n{msg}"
        real = self.vault.resolve()
        allowed = allowed_tools(real)
        args = [exe, "-p", prompt, "--output-format", "stream-json", "--verbose", "--model", self.model,
                "--permission-mode", "dontAsk", "--strict-mcp-config", "--add-dir", str(real),
                "--append-system-prompt", CHAT_SYSTEM]
        if d.get("session") and re.fullmatch(r"[\w\-]+", str(d["session"])):
            args += ["--resume", str(d["session"])]
        args += ["--allowedTools", *allowed]
        env = dict(os.environ)
        env.pop("ANTHROPIC_API_KEY", None)  # 구독 계정으로
        log = self.root / "data" / "chat.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        session, edited, error = None, False, ""
        with self.lock:
            snaps = self.snapshot_all("Claude가 고치기 전 내용")
        try:
            proc = subprocess.Popen(args, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, env=env,
                                    text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            self.prune_unchanged(snaps)
            write({"t": "done", "error": f"Claude Code를 실행하지 못했어요: {e}"})
            return
        self.busy += 1
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                kind = ev.get("type")
                if kind == "system" and ev.get("session_id"):
                    session = ev["session_id"]
                elif kind == "assistant":
                    for block in (ev.get("message") or {}).get("content", []):
                        if block.get("type") == "text" and block.get("text", "").strip():
                            write({"t": "text", "v": block["text"]})
                        elif block.get("type") == "tool_use":
                            name = block.get("name", "")
                            edited = edited or name in ("Edit", "Write", "Bash")
                            write({"t": "tool", "v": TOOL_NAMES.get(name, name)})
                elif kind == "result":
                    session = ev.get("session_id") or session
                    if ev.get("is_error"):
                        error = str(ev.get("result") or "Claude가 오류를 냈어요.")[:600]
            proc.wait(timeout=30)
            if proc.returncode and not error:
                error = (proc.stderr.read() if proc.stderr else "")[-600:] or "Claude Code가 중간에 멈췄어요."  # type: ignore[union-attr]
        except BrokenPipeError:  # 사용자가 창을 닫음
            proc.kill()
            return
        finally:
            self.busy -= 1
            with log.open("a", encoding="utf-8") as f:
                f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} [{where}] {msg[:200]}\n edited={edited} error={error[:200]}\n")
            if edited:
                with self.lock:
                    for g in rs.list_games(self.vault):
                        rs.sync_game(g, build=False)
                    rs.sync_concepts(self.vault)
                    wiki_build.build_all(self.vault)
            self.prune_unchanged(snaps)
        if edited:
            if self.on_changed:
                try:
                    self.on_changed(None)
                except Exception:  # noqa: BLE001
                    pass
        write({"t": "done", "session": session, "changed": edited, "error": error})

    # -------------------------------------------------- HTTP

    def _handler(self):
        srv = self

        class H(http.server.BaseHTTPRequestHandler):
            server_version = "GameLibrary/1"

            def log_message(self, *a):  # 조용히
                pass

            def _host_ok(self) -> bool:
                return self.headers.get("Host", "") in (f"127.0.0.1:{srv.port}", f"localhost:{srv.port}")

            def _token_ok(self) -> bool:
                c = SimpleCookie(self.headers.get("Cookie", ""))
                return (self.headers.get("X-GL") == "1" and COOKIE in c
                        and secrets.compare_digest(c[COOKIE].value, srv.token))

            def _json(self, obj, code=200):
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if not self._host_ok():
                    return self._json({"error": "forbidden"}, 403)
                srv.last_seen = time.time()
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                try:
                    if u.path == "/":
                        self.send_response(302)
                        self.send_header("Location", f"/{wiki_build.WIKI}/index.html")
                        self.end_headers()
                        return
                    if u.path == "/api/ping":
                        return self._json({"ok": True, "app": "게임 도서관", "pid": os.getpid()})
                    if u.path == "/api/games":
                        return self._json({"games": srv.games()})
                    if u.path == "/api/board":
                        return self._json(srv.board(q.get("game", "")))
                    if u.path == "/api/organize":
                        return self._json(srv.organize)
                    if u.path == "/api/review/get":
                        return self._json(srv.review_info(q.get("game", "")))
                    if u.path == "/api/media":
                        return self._json(srv.media_list(q.get("game", "")))
                    if u.path == "/api/doc":
                        return self._json(srv.doc(q.get("type", ""), q.get("name", "")))
                    if u.path == "/api/history":
                        return self._json({"items": srv.history(q.get("kind", ""), q.get("name", ""))})
                    if u.path == "/api/history/get":
                        return self._json({"text": srv.history_text(q.get("kind", ""), q.get("name", ""), q.get("id", ""))})
                    if u.path.startswith("/api/"):
                        return self._json({"error": "없는 주소"}, 404)
                    self._static(unquote(u.path))
                except ValueError as e:
                    self._json({"error": str(e)}, 400)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_POST(self):
                if not self._host_ok() or not self._token_ok():
                    return self._json({"error": "forbidden"}, 403)
                srv.last_seen = time.time()
                u = urlparse(self.path)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    d = json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}
                except ValueError:
                    return self._json({"error": "요청 형식이 이상합니다"}, 400)
                if u.path == "/api/chat":
                    return self._chat(d)
                try:
                    self._json(srv.act(u.path, d))
                except (ValueError, KeyError, TypeError) as e:
                    self._json({"ok": False, "error": str(e)}, 400)
                except Exception as e:  # noqa: BLE001
                    self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

            def _chat(self, d):
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                def write(obj):
                    self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                    self.wfile.flush()
                try:
                    srv.chat(d, write)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def _static(self, path: str):
                base = srv.vault.resolve()
                target = (srv.vault / path.lstrip("/")).resolve()
                try:
                    target.relative_to(base)
                except ValueError:
                    return self._json({"error": "forbidden"}, 403)
                if target.is_dir():
                    target = target / "index.html"
                if (not target.is_file() or target.name.startswith(".") or "_trash" in target.parts
                        or "_history" in target.parts):
                    return self._json({"error": "없는 파일"}, 404)
                ctype = _TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                if target.suffix in (".html", ".md", ".css", ".js", ".json"):
                    ctype += "; charset=utf-8"
                st = target.stat()
                size = st.st_size
                # 사진·영상·글꼴: 바뀌지 않았으면 다시 보내지 않는다 (304). 문서(html)와 site.js는 항상 새로.
                lm = formatdate(int(st.st_mtime), usegmt=True)
                cacheable = target.suffix != ".html" and target.name != "site.js"
                if cacheable and self.headers.get("If-Modified-Since") == lm and not self.headers.get("Range"):
                    self.send_response(304)
                    self.send_header("Last-Modified", lm)
                    self.end_headers()
                    return
                start, end = 0, size - 1
                rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
                if rng and size:
                    if rng.group(1):
                        start = int(rng.group(1))
                        end = int(rng.group(2)) if rng.group(2) else size - 1
                    else:
                        start = max(0, size - int(rng.group(2) or 0))
                    end = min(end, size - 1)
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                else:
                    self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - start + 1))
                if target.name == "site.js":  # 문서 목록·최근 목록: 고칠 때마다 바뀐다
                    self.send_header("Cache-Control", "no-store")
                elif cacheable:
                    self.send_header("Last-Modified", lm)
                    # wiki.css·wiki.js·app.js는 ?v=내용 해시로 부르므로 오래 둬도 된다. 나머지는 매번 확인(304)
                    self.send_header("Cache-Control", "max-age=86400" if "v=" in self.path and target.suffix in (".css", ".js")
                                     else "no-cache")
                if target.suffix == ".html":
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Set-Cookie", f"{COOKIE}={srv.token}; Path=/; SameSite=Strict; HttpOnly")
                self.end_headers()
                with target.open("rb") as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = f.read(min(65536, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)

        return H
