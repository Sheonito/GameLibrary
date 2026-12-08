"""캡처 노트 → 리뷰 노트 자동 영역 동기화 (표준 라이브러리만 사용).

캡처 노트(captures/*.md)가 원본이다. 리뷰 노트의 훅/핵심 재미/차별점/장점/아쉬운 점 블록과 점수 블록은
이 스크립트가 캡처 노트로부터 다시 만든다. 마커 밖(요약 평가 등)과 게임 소개 블록은 건드리지 않는다.

사용:
  python tools/review_sync.py                 # 모든 게임
  python tools/review_sync.py --game "Hades"  # 한 게임
출력: JSON 한 줄
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = ["훅", "핵심 재미", "차별점", "장점", "아쉬운 점"]
BLOCKS = {"훅": "hook", "핵심 재미": "core-fun", "차별점": "unique", "장점": "pros", "아쉬운 점": "cons"}
ALIASES = {"단점": "아쉬운 점"}  # 예전 이름
UNSORTED = "미분류"
CONCEPTS = "Concepts"


# ---------------------------------------------------------------- frontmatter (우리가 쓰는 단순한 형식)

def split_note(text: str) -> tuple[str, str]:
    text = text.replace("\r\n", "\n")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end >= 0:
            return text[4:end], text[end + 5:]
    return "", text


def join_note(head: str, body: str) -> str:
    return f"---\n{head}\n---\n{body}"


def parse_value(raw: str):
    v = raw.strip()
    if not v:
        return ""
    if not v.startswith(('"', "[", "{")) and " #" in v:
        v = v.split(" #", 1)[0].strip()
    try:
        return json.loads(v)
    except ValueError:
        if v.startswith("'") and v.endswith("'"):
            return v[1:-1]
        return v


def fm_dict(head: str) -> dict:
    out = {}
    for line in head.splitlines():
        if not line or line[0] in " -#\t" or ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip()] = parse_value(v)
    return out


def fm_set(head: str, key: str, value: str) -> str:
    """key 줄을 'key: value'로 바꾼다 (value는 이미 YAML 형식 문자열). 없으면 끝에 추가."""
    lines = head.splitlines()
    for i, line in enumerate(lines):
        if line.split(":", 1)[0].strip() == key and line[:1] not in (" ", "-"):
            lines[i] = f"{key}: {value}".rstrip()
            return "\n".join(lines)
    lines.append(f"{key}: {value}".rstrip())
    return "\n".join(lines)


def q(value) -> str:
    return json.dumps(value, ensure_ascii=False)


# ---------------------------------------------------------------- 캡처 노트

def read_capture(path: Path) -> dict:
    head, body = split_note(path.read_text(encoding="utf-8"))
    fm = fm_dict(head)
    comment_lines = [l for l in body.splitlines() if l.strip() and not l.strip().startswith("![[")]
    section = str(fm.get("section") or UNSORTED).strip()
    section = ALIASES.get(section, section)
    if section not in SECTIONS:
        section = UNSORTED
    cid = str(fm.get("id") or path.stem)
    memo = str(fm.get("media") or "") == "note"  # 위키에서 쓴 사진 없는 메모 블록
    return {
        "id": cid, "path": str(path), "section": section, "section_by": str(fm.get("section_by") or "none"),
        "star": fm.get("star") in (True, "true"), "area": str(fm.get("area") or ""),
        "status": str(fm.get("status") or "inbox"), "media": str(fm.get("media") or "screenshot"),
        "session": str(fm.get("session") or ""), "comment": "\n".join(comment_lines).strip(),
        "marked_image": "" if memo else str(path.parent / str(fm.get("marked_image") or f"media/{cid}-marked.png")),
        "image": "" if memo else str(path.parent / str(fm.get("image") or f"media/{cid}.png")),
        "memo": memo,
        "clip": str(path.parent / fm["clip"]) if fm.get("clip") else "",
        "deferred": fm.get("deferred") in (True, "true"),
        "concepts": [str(x).strip() for x in (fm.get("concepts") or []) if str(x).strip()]
        if isinstance(fm.get("concepts"), list) else [],
        "game": game_of(path),
    }


def game_of(cap_path: Path) -> str:
    """캡처 노트 경로 → 게임 폴더 이름 (Games/<게임>/captures/<id>.md)."""
    return Path(cap_path).parent.parent.name


def load_captures(game_dir: Path) -> list[dict]:
    cdir = game_dir / "captures"
    if not cdir.exists():
        return []
    return [read_capture(p) for p in sorted(cdir.glob("*.md"))]


def set_capture_section(path: Path, section: str, by: str = "user") -> None:
    """보드 뷰에서 옮겼을 때: section 변경. 미분류로 옮기면 자동 분류 대상으로 되돌린다."""
    head, body = split_note(Path(path).read_text(encoding="utf-8"))
    if section == UNSORTED:
        head = fm_set(head, "section", UNSORTED)
        head = fm_set(head, "section_by", "none")
        head = fm_set(head, "status", "inbox")
    else:
        head = fm_set(head, "section", section)
        head = fm_set(head, "section_by", by)
    Path(path).write_text(join_note(head, body), encoding="utf-8")


def set_capture_concepts(path: Path, concepts: list[str]) -> None:
    """개념 목록 저장 (순서 유지, 중복 제거)."""
    seen, out = set(), []
    for c in concepts:
        c = safe_concept(c)
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    head, body = split_note(Path(path).read_text(encoding="utf-8"))
    head = fm_set(head, "concepts", q(out))
    Path(path).write_text(join_note(head, body), encoding="utf-8")


def set_capture_comment(path: Path, text: str) -> None:
    """의견(본문) 바꾸기. 이미지 줄(![[…]])은 그대로 둔다."""
    head, body = split_note(Path(path).read_text(encoding="utf-8"))
    embeds = [l for l in body.splitlines() if l.strip().startswith("![[")]
    body = "\n" + "\n".join(embeds) + "\n\n" + text.strip() + "\n"
    Path(path).write_text(join_note(head, body), encoding="utf-8")


def trash_capture(vault: Path, path: Path) -> Path:
    """캡처를 vault/_trash/<게임>/ 로 옮긴다 (노트 + 이미지·영상). 지우지 않으므로 되살릴 수 있다."""
    c = read_capture(Path(path))
    dst = vault / "_trash" / c["game"]
    (dst / "media").mkdir(parents=True, exist_ok=True)
    for f in [c["image"], c["marked_image"], c["clip"]]:
        if f and Path(f).exists():
            shutil.move(f, dst / "media" / Path(f).name)
    target = dst / Path(path).name
    shutil.move(str(path), target)
    return target


def restore_capture(vault: Path, game: str, cid: str) -> Path:
    """휴지통(vault/_trash/<게임>/)에서 캡처를 되살린다 (노트 + 이미지·영상)."""
    src = vault / "_trash" / game
    note = src / f"{cid}.md"
    if not note.exists():
        raise ValueError("휴지통에서 캡처를 찾지 못했습니다")
    dst = vault / "Games" / game / "captures"
    (dst / "media").mkdir(parents=True, exist_ok=True)
    for f in (src / "media").glob(f"{cid}*"):
        shutil.move(str(f), dst / "media" / f.name)
    target = dst / note.name
    shutil.move(str(note), target)
    return target


def trash_game(vault: Path, game_dir: Path) -> str:
    """게임 폴더(노트·캡처·영상 전부)를 vault/_trash/_games/<이름>__<시각>/ 으로 옮긴다. 지우지 않으므로 되살릴 수 있다."""
    root = vault / "_trash" / "_games"
    root.mkdir(parents=True, exist_ok=True)
    tid = f"{game_dir.name}__{datetime.now():%Y%m%d-%H%M%S}"
    shutil.move(str(game_dir), str(root / tid))
    return tid


def restore_game(vault: Path, tid: str) -> Path:
    """휴지통의 게임 폴더를 vault/Games/ 로 되돌린다."""
    if not tid or any(ch in tid for ch in "/\\") or ".." in tid or "__" not in tid:
        raise ValueError("되살릴 게임을 알 수 없습니다")
    src = vault / "_trash" / "_games" / tid
    if not src.is_dir():
        raise ValueError("휴지통에서 게임을 찾지 못했습니다")
    dst = vault / "Games" / tid.rsplit("__", 1)[0]
    if dst.exists():
        raise ValueError("같은 이름의 게임이 이미 있어서 되살리지 못했습니다")
    shutil.move(str(src), str(dst))
    return dst


def write_memo(game_dir: Path, section: str, text: str) -> Path:
    """사진 없는 메모 블록: 캡처 노트와 같은 꼴(media: note)이라 옮기기·고치기·휴지통이 똑같이 된다."""
    if section not in SECTIONS + [UNSORTED]:
        raise ValueError("분류 이름이 이상합니다")
    text = text.strip()
    if not text:
        raise ValueError("메모가 비어 있습니다")
    cdir = game_dir / "captures"
    cdir.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    while True:
        cid = now.strftime("%Y%m%d-%H%M%S")
        if not (cdir / f"{cid}.md").exists():
            break
        now = now + timedelta(seconds=1)
    head = "\n".join([
        "---", "type: capture", f"id: {q(cid)}", f"game: {q('[[' + game_dir.name + ']]')}",
        f"session: {now:%Y-%m-%d}", f"section: {section}", "section_by: user", "star: false", 'area: ""',
        f"status: {'inbox' if section == UNSORTED else 'sorted'}", "media: note", 'image: ""', 'marked_image: ""',
        'clip: ""', "clip_seconds:", "marks: []", "concepts: []", 'exe_path: ""',
        f"captured_at: {now.astimezone().isoformat(timespec='seconds')}", "---", ""])
    path = cdir / f"{cid}.md"
    path.write_text(head + "\n" + text + "\n", encoding="utf-8")
    return path


def set_capture_fields(path: Path, **fields) -> None:
    head, body = split_note(Path(path).read_text(encoding="utf-8"))
    for k, v in fields.items():
        head = fm_set(head, k, v if isinstance(v, str) and k in ("section", "section_by", "status") else
                      ("true" if v is True else "false" if v is False else q(v)))
    Path(path).write_text(join_note(head, body), encoding="utf-8")


# ---------------------------------------------------------------- 리뷰 노트

def review_path(game_dir: Path) -> Path:
    return game_dir / f"{game_dir.name}.md"


def capture_line(c: dict) -> str:
    first = c["comment"].splitlines()[0] if c["comment"] else "(의견 없음)"
    if len(first) > 80:
        first = first[:79] + "…"
    parts = [f"- (메모) {first}" if c.get("memo") else f"- ![[{c['id']}-marked.png|240]] {first}"]
    if c["star"]:
        parts[0] += " ★"
    if c["area"]:
        parts.append(f"`{c['area']}`")
    parts.append(("🎬 " if c["media"] in ("clip", "recording") else "") + f"[[{c['id']}|원본]]")
    return " · ".join(parts)


def replace_block(text: str, name: str, content: str) -> str:
    pat = re.compile(rf"(<!-- auto:{re.escape(name)} -->)\n?(.*?)(<!-- /auto:{re.escape(name)} -->)", re.S)
    inner = (content + "\n") if content else ""
    return pat.sub(lambda m: f"{m.group(1)}\n{inner}{m.group(3)}", text, count=1)


def ensure_hook_block(body: str) -> str:
    if "<!-- auto:hook -->" in body:
        return body
    block = "## 훅\n<!-- auto:hook -->\n<!-- /auto:hook -->\n\n"
    if "## 핵심 재미" in body:
        return body.replace("## 핵심 재미", block + "## 핵심 재미", 1)
    return body.rstrip("\n") + "\n\n" + block


def fmt_score(score) -> str:
    try:
        s = float(score)
    except (TypeError, ValueError):
        return "–"
    return f"{s:g}"


def get_review(game_dir: Path) -> dict:
    """{'score': float|None, 'summary': str}"""
    p = review_path(game_dir)
    if not p.exists():
        return {"score": None, "summary": ""}
    head, body = split_note(p.read_text(encoding="utf-8"))
    fm = fm_dict(head)
    try:
        score = float(fm.get("score"))
    except (TypeError, ValueError):
        score = None
    m = re.search(r"^## 요약 평가[ \t]*\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    return {"score": score, "summary": m.group(1).strip() if m else ""}


def set_review(game_dir: Path, score: float | None, summary: str) -> None:
    p = review_path(game_dir)
    head, body = split_note(p.read_text(encoding="utf-8"))
    head = fm_set(head, "score", "" if score is None else f"{score:g}")
    text = summary.strip()
    if re.search(r"^## 요약 평가[ \t]*$", body, re.M):
        body = re.sub(r"(^## 요약 평가[ \t]*\n)(.*?)(?=^## |\Z)",
                      lambda m: m.group(1) + ("\n" + text + "\n\n" if text else "\n\n"), body, count=1, flags=re.S | re.M)
    else:
        body = body.rstrip("\n") + f"\n\n## 요약 평가\n\n{text}\n"
    p.write_text(join_note(head, body), encoding="utf-8")
    sync_game(game_dir)


COMPARE = "다른 게임과의 차이"
SEC_RE = r"^## {t}[ \t]*\n(.*?)(?=^## |\Z)"


def _section(body: str, title: str) -> str:
    m = re.search(SEC_RE.format(t=re.escape(title)), body, re.S | re.M)
    return m.group(1).strip() if m else ""


def get_compare_text(game_dir: Path) -> str:
    p = review_path(game_dir)
    if not p.exists():
        return ""
    return _section(split_note(p.read_text(encoding="utf-8"))[1], COMPARE)


def get_compare(game_dir: Path) -> list[tuple[str, str]]:
    """리뷰 노트의 '## 다른 게임과의 차이' → [(게임, 문단)]. '### [[게임]]' 소제목마다 한 덩어리."""
    out = []
    for part in re.split(r"^### ", get_compare_text(game_dir), flags=re.M)[1:]:
        title, _, text = part.partition("\n")
        title = re.sub(r"^\[\[([^\]|]+)(?:\|[^\]]*)?\]\]$", r"\1", title.strip())
        title = re.sub(r"와\(과\) 비교$|과 비교$|와 비교$", "", title).strip()
        if title and text.strip():
            out.append((title, text.strip()))
    return out


def set_compare_text(game_dir: Path, text: str) -> None:
    """'## 다른 게임과의 차이' 본문을 통째로 바꾼다 ('### [[게임]]' 소제목 + 문단)."""
    p = review_path(game_dir)
    head, body = split_note(p.read_text(encoding="utf-8"))
    text = text.strip()
    if re.search(rf"^## {COMPARE}[ \t]*$", body, re.M):
        body = re.sub(rf"(^## {COMPARE}[ \t]*\n)(.*?)(?=^## |\Z)",
                      lambda m: m.group(1) + ("\n" + text + "\n\n" if text else "\n"), body, count=1, flags=re.S | re.M)
    elif text:
        body = body.rstrip("\n") + f"\n\n## {COMPARE}\n\n{text}\n"
    p.write_text(join_note(head, body), encoding="utf-8")


def set_genres(game_dir: Path, genres: list[str]) -> None:
    """사람이 위키에서 장르를 고칠 때. genres_by: user 를 남겨서 /organize가 다시 덮어쓰지 않게 한다."""
    p = review_path(game_dir)
    head, body = split_note(p.read_text(encoding="utf-8"))
    clean = []
    for g in genres:
        g = str(g).strip()
        if g and g not in clean:
            clean.append(g[:30])
    head = fm_set(head, "genres", json.dumps(clean[:8], ensure_ascii=False))
    head = fm_set(head, "genres_by", "user")
    p.write_text(join_note(head, body), encoding="utf-8")


def set_intro(game_dir: Path, text: str) -> None:
    """리뷰 노트의 게임 소개(auto:intro 블록)를 사람이 고쳐 쓸 때."""
    p = review_path(game_dir)
    t = p.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "<!-- auto:intro -->" not in t:
        head, body = split_note(t)
        body = body.rstrip("\n") + "\n\n## 개요\n<!-- auto:intro -->\n<!-- /auto:intro -->\n"
        t = join_note(head, body)
    p.write_text(replace_block(t, "intro", text.strip()), encoding="utf-8")


def migrate_sections(game_dir: Path) -> None:
    """캡처 노트의 예전 분류 이름(단점)을 새 이름(아쉬운 점)으로."""
    cdir = game_dir / "captures"
    for p in (cdir.glob("*.md") if cdir.exists() else []):
        t = p.read_text(encoding="utf-8")
        if "\nsection: 단점" in t or '\nsection: "단점"' in t:
            head, body = split_note(t)
            p.write_text(join_note(fm_set(head, "section", "아쉬운 점"), body), encoding="utf-8")


def sync_game(game_dir: Path, build: bool = True) -> dict:
    note = review_path(game_dir)
    migrate_sections(game_dir)
    caps = load_captures(game_dir)
    counts = {s: 0 for s in SECTIONS + [UNSORTED]}
    for c in caps:
        counts[c["section"]] += 1
    if not note.exists():
        return {"game": game_dir.name, "note": False, "counts": counts}
    old = note.read_text(encoding="utf-8").replace("\r\n", "\n")
    head, body = split_note(old)
    body = ensure_hook_block(body)
    body = body.replace("## 단점\n<!-- auto:cons -->", "## 아쉬운 점\n<!-- auto:cons -->")  # 예전 이름
    body = body.replace("## 게임 소개\n<!-- auto:intro -->", "## 개요\n<!-- auto:intro -->")
    for sec, block in BLOCKS.items():
        body = replace_block(body, block, "\n".join(capture_line(c) for c in caps if c["section"] == sec))
    fm = fm_dict(head)
    body = replace_block(body, "score", f"**점수: {fmt_score(fm.get('score'))} / 10**")
    sessions = sorted({c["session"] for c in caps if c["session"]} | set(fm.get("sessions") or []))
    head = fm_set(head, "sessions", q(sessions))
    new = join_note(head, body)
    if new != old:
        head = fm_set(head, "updated", datetime.now().strftime("%Y-%m-%d"))
        note.write_text(join_note(head, body), encoding="utf-8")
    try:
        sync_concepts(game_dir.parent.parent)
    except Exception as e:
        print(f"concepts: {e}", file=sys.stderr)
    try:  # 나무위키 스타일 HTML 위키도 함께 갱신
        if not build:
            raise StopIteration
        try:
            from . import wiki_build
        except ImportError:
            import wiki_build  # type: ignore[no-redef]
        wiki_build.build_after_sync(game_dir.parent.parent, game_dir)
    except StopIteration:
        pass
    except Exception as e:  # 위키 실패가 노트 저장을 막지 않게
        print(f"wiki: {e}", file=sys.stderr)
    return {"game": game_dir.name, "note": True, "changed": new != old, "counts": counts}


# ---------------------------------------------------------------- 개념 노트 (여러 게임의 사례를 한 주제로)

def safe_concept(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f#^\[\]]', " ", str(name))  # 파일 이름에 못 쓰는 글자는 띄어쓰기로
    return re.sub(r"\s+", " ", name).strip().rstrip(".").strip()


def concept_path(vault: Path, name: str) -> Path:
    return vault / CONCEPTS / f"{safe_concept(name)}.md"


def all_captures(vault: Path) -> list[dict]:
    return [c for g in list_games(vault) for c in load_captures(g)]


def concept_index(vault: Path) -> dict[str, list[dict]]:
    """{개념: [캡처…]} — 캡처 노트에 붙은 개념 + 이미 있는 개념 노트(사례 0건 포함)."""
    idx: dict[str, list[dict]] = {}
    cdir = vault / CONCEPTS
    if cdir.exists():
        for f in sorted(cdir.glob("*.md")):
            idx.setdefault(f.stem, [])
    for c in all_captures(vault):
        for name in c["concepts"]:
            idx.setdefault(name, []).append(c)
    return dict(sorted(idx.items()))


CONCEPT_TEMPLATE = """---
type: concept
title: {title}
created: {today}
updated: {today}
games: []
cases: 0
---

# {name}

## 정의


## 정리
여러 게임에서 본 사례를 바탕으로, 내 기획에 가져갈 점을 적어 두세요.

## 사례
<!-- auto:cases -->
<!-- /auto:cases -->
"""


CONCEPT_HINT = "여러 게임에서 본 사례를 바탕으로"


def concept_summary(note: Path) -> str:
    """개념 노트의 '## 정리' 본문 (템플릿 안내문만 있으면 빈 문자열)."""
    _, body = split_note(note.read_text(encoding="utf-8").replace("\r\n", "\n"))
    m = re.search(r"^## 정리[ \t]*\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    text = m.group(1).strip() if m else ""
    return "" if text.startswith(CONCEPT_HINT) else text


def _note_section(note: Path, title: str) -> str:
    _, body = split_note(note.read_text(encoding="utf-8").replace("\r\n", "\n"))
    return _section(body, title)


def concept_definition(note: Path) -> str:
    """키워드 노트의 '## 정의' (한두 문장). 각주와 말풍선에 쓴다."""
    return _note_section(note, "정의") if note.exists() else ""


def concept_related(note: Path) -> list[str]:
    """'## 관련 키워드' 의 [[이름]] 들 (Claude나 사람이 적은 것)."""
    if not note.exists():
        return []
    return [safe_concept(x) for x in re.findall(r"\[\[([^\]|]+)", _note_section(note, "관련 키워드"))]


def set_concept_definition(vault: Path, name: str, text: str) -> Path:
    """'## 정의' 를 바꾼다 (없으면 노트를 만들고, '## 정리' 앞에 넣는다)."""
    note = concept_path(vault, name)
    if not note.exists():
        note.parent.mkdir(parents=True, exist_ok=True)
        today = datetime.now().strftime("%Y-%m-%d")
        note.write_text(CONCEPT_TEMPLATE.format(title=q(name), name=name, today=today), encoding="utf-8")
    t = note.read_text(encoding="utf-8").replace("\r\n", "\n")
    text = text.strip()
    if re.search(r"^## 정의[ \t]*$", t, re.M):
        t = re.sub(r"(^## 정의[ \t]*\n)(.*?)(?=^## |\Z)", lambda m: m.group(1) + text + "\n\n", t, count=1,
                   flags=re.S | re.M)
    elif re.search(r"^## 정리[ \t]*$", t, re.M):
        t = re.sub(r"^## 정리[ \t]*$", lambda m: f"## 정의\n{text}\n\n" + m.group(0), t, count=1, flags=re.M)
    else:
        t = t.rstrip("\n") + f"\n\n## 정의\n{text}\n"
    note.write_text(t, encoding="utf-8")
    return note


def set_concept_summary(vault: Path, name: str, text: str) -> Path:
    """개념 노트의 '## 정리'를 바꾼다 (없으면 노트를 만든다)."""
    note = concept_path(vault, name)
    if not note.exists():
        note.parent.mkdir(parents=True, exist_ok=True)
        today = datetime.now().strftime("%Y-%m-%d")
        note.write_text(CONCEPT_TEMPLATE.format(title=q(name), name=name, today=today), encoding="utf-8")
    t = note.read_text(encoding="utf-8").replace("\r\n", "\n")
    body_text = text.strip() or CONCEPT_HINT + ", 내 기획에 가져갈 점을 적어 두세요."
    if re.search(r"^## 정리[ \t]*$", t, re.M):
        t = re.sub(r"(^## 정리[ \t]*\n)(.*?)(?=^## |\Z)", lambda m: m.group(1) + body_text + "\n\n", t, count=1,
                   flags=re.S | re.M)
    else:
        t = t.rstrip("\n") + f"\n\n## 정리\n{body_text}\n"
    note.write_text(t, encoding="utf-8")
    return note


def sync_concepts(vault: Path) -> dict:
    """캡처 노트의 concepts 칸에서 Concepts/<개념>.md 의 사례 목록을 다시 만든다. '정리'는 사람의 영역."""
    idx = concept_index(vault)
    for name, caps in list(idx.items()):
        note = concept_path(vault, name)
        today = datetime.now().strftime("%Y-%m-%d")
        if not caps and (not note.exists() or not (concept_summary(note) or concept_definition(note))):
            if note.exists():  # 사례가 다 빠졌고 정리도 안 쓴 개념은 지운다
                note.unlink()
            del idx[name]
            continue
        if not note.exists():
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(CONCEPT_TEMPLATE.format(title=q(name), name=name, today=today), encoding="utf-8")
        old = note.read_text(encoding="utf-8").replace("\r\n", "\n")
        head, body = split_note(old)
        if "<!-- auto:cases -->" not in body:
            body = body.rstrip("\n") + "\n\n## 사례\n<!-- auto:cases -->\n<!-- /auto:cases -->\n"
        lines = []
        for game in sorted({c["game"] for c in caps}):
            lines.append(f"### [[{game}]]")
            lines += [capture_line(c) for c in caps if c["game"] == game]
            lines.append("")
        body = replace_block(body, "cases", "\n".join(lines).rstrip())
        games = sorted({c["game"] for c in caps})
        head = fm_set(head, "games", q([f"[[{g}]]" for g in games]))
        head = fm_set(head, "cases", str(len(caps)))
        new = join_note(head, body)
        if new != old:
            head = fm_set(head, "updated", today)
            note.write_text(join_note(head, body), encoding="utf-8")
    return {name: len(caps) for name, caps in idx.items()}


def list_games(vault: Path) -> list[Path]:
    gdir = vault / "Games"
    return sorted(d for d in gdir.iterdir() if d.is_dir()) if gdir.exists() else []


def default_vault() -> Path:
    try:
        cfg = json.loads((ROOT / "config" / "local.json").read_text(encoding="utf-8-sig"))
        return Path(cfg["vault"])
    except (OSError, KeyError, ValueError):
        return ROOT / "vault"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", type=Path, default=None)
    ap.add_argument("--game", default=None)
    a = ap.parse_args()
    vault = a.vault or default_vault()
    games = [vault / "Games" / a.game] if a.game else list_games(vault)
    out = [sync_game(g) for g in games if g.exists()]
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps({"ok": True, "games": out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
