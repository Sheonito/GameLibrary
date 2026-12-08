"""지연 모드 (전체화면 독점 게임): 오버레이 없이 저장한 캡처를 나중에 마크·의견·영상 구간으로 마무리한다.

캡처할 때 직전 영상(리플레이)은 볼트가 아니라 이 PC의 data/deferred/ 에 보관한다 (OneDrive에 큰 원본이 올라가지 않게).
마무리하면 고른 구간만 볼트에 클립으로 저장하고 원본은 지운다. 마무리하지 않은 원본은 14일 뒤 지운다.

data/deferred/<id>.json:
  {id, game, note, image, mode(replay|long), segments: [[파일, 시작초, 끝초], …], total, pre, captured_at}
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

KEEP_DAYS = 14


def folder(root: Path) -> Path:
    return root / "data" / "deferred"


def add(root: Path, item: dict) -> None:
    d = folder(root)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{item['id']}.json").write_text(json.dumps(item, ensure_ascii=False, indent=1), encoding="utf-8")


def pending(root: Path) -> list[dict]:
    """마무리 안 된 캡처 (노트가 지워졌으면 같이 정리)."""
    out = []
    for f in sorted(folder(root).glob("*.json")):
        try:
            item = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not Path(item.get("note", "")).exists():
            remove(root, item.get("id", f.stem))
            continue
        out.append(item)
    return out


def remove(root: Path, cid: str) -> None:
    d = folder(root)
    for f in d.glob(f"{cid}*"):  # json + 이 PC에 보관한 원본 영상
        try:
            f.unlink()
        except OSError:
            pass


def cleanup(root: Path, days: int = KEEP_DAYS) -> None:
    d = folder(root)
    if not d.exists():
        return
    limit = time.time() - days * 86400
    for f in d.glob("*.json"):
        if f.stat().st_mtime < limit:
            remove(root, f.stem)


def keep_video(root: Path, cid: str, src: str) -> Path:
    d = folder(root)
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"{cid}.mp4"
    shutil.move(src, dst)
    return dst


def parts_for(item: dict, start: float, end: float) -> list[tuple[str, float, float]]:
    """타임라인 구간 → 실제 파일 조각들."""
    out, off = [], 0.0
    for f, s, e in item["segments"]:
        length = e - s
        a, b = max(start, off), min(end, off + length)
        if b - a > 0.05:
            out.append((f, s + (a - off), s + (b - off)))
        off += length
    return out


def finish(root: Path, vault, item: dict, p: dict) -> dict:
    """마무리: 고른 구간을 클립으로 자르고, 마크·의견·분류를 넣어 캡처 노트를 다시 쓴다.
    p: 오버레이 저장 값 {marks, comment, section, star, clip: {start, end} | {last: N} | {}}"""
    from tools import review_sync
    from .engine import Engine

    eng = Engine(root)
    cid = item["id"]
    note = Path(item["note"])
    media = note.parent / "media"
    old_clip = media / f"{cid}.mp4"
    clip = p.get("clip") or {}
    if "last" in clip:
        n = clip["last"]
        clip = {"start": 0.0 if n == float("inf") else max(0.0, item["total"] - n), "end": item["total"]}
    tmp = root / "data" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    new_clip, length = None, 0.0
    if clip:
        parts = parts_for(item, clip["start"], clip["end"])
        whole = (item["mode"] == "long" and len(parts) == 1 and parts[0][0] == str(old_clip)
                 and parts[0][1] <= 0.05 and parts[0][2] >= item["total"] - 0.05)
        if whole:  # 긴 녹화 전체 그대로
            new_clip = tmp / f"{cid}-keep.mp4"
            shutil.copyfile(old_clip, new_clip)
            length = round(item["total"], 1)
        elif parts:
            new_clip = tmp / f"{cid}-edit.mp4"
            length = eng.cut(parts, new_clip)
            if not length:
                raise RuntimeError("영상 구간을 자르지 못했습니다.")
    if old_clip.exists():
        old_clip.unlink()
    vault.write_capture(item["game"], {
        "id": cid, "shot": item["image"], "marks": p.get("marks", []), "comment": p.get("comment", ""),
        "section": p.get("section"), "star": p.get("star", False), "clip": str(new_clip) if new_clip else None,
        "clip_seconds": length, "game_size": item.get("game_size", ""), "output_size": item.get("output_size", ""),
        "mode": item.get("capture_mode", ""), "exe_path": item.get("exe_path", ""), "deferred": False,
        "captured_at": item.get("captured_at")})
    remove(root, cid)
    review_sync.sync_game(note.parent.parent)
    return {"id": cid, "clip": bool(new_clip), "seconds": length}


def strip_segments(item: dict) -> list[tuple[str, float, float, float]]:
    out, off = [], 0.0
    for f, s, e in item["segments"]:
        out.append((f, s, e, off))
        off += e - s
    return out
