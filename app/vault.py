"""Obsidian 볼트에 리뷰 노트와 캡처 노트를 쓴다. 구조는 docs/DESIGN.md 7장."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

MARK_COLOR = QColor("#00A495")


def safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s).strip().rstrip(".")
    return s or "Unknown"


def q(value) -> str:
    """YAML 값 (JSON 형식은 YAML로도 유효하다)."""
    return json.dumps(value, ensure_ascii=False)


def render_marks(src: Path, marks: list[tuple[float, float]], dst: Path) -> None:
    """정지 화면에 ①②③ 마크를 새긴 이미지를 만든다. 마크 좌표는 0~1."""
    img = QImage(str(src))
    if img.isNull():
        raise RuntimeError(f"이미지를 열 수 없습니다: {src}")
    img = img.convertToFormat(QImage.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    r = max(14.0, img.width() * 0.016)
    font = QFont("Malgun Gothic")
    font.setBold(True)
    font.setPixelSize(int(r * 1.15))
    p.setFont(font)
    for n, (x, y) in enumerate(marks, start=1):
        c = QPointF(x * img.width(), y * img.height())
        p.setPen(QPen(QColor(0, 0, 0, 110), r * 0.5))  # 밝은 배경에서도 보이도록 바깥 그림자
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, r + r * 0.25, r + r * 0.25)
        p.setPen(QPen(QColor("white"), r * 0.22))
        p.setBrush(MARK_COLOR)
        p.drawEllipse(c, r, r)
        p.setPen(QColor("white"))
        p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignCenter, str(n))
    p.end()
    img.save(str(dst))


class Vault:
    def __init__(self, path: Path):
        self.path = path

    def game_dir(self, name: str) -> Path:
        return self.path / "Games" / safe_name(name)

    def ensure_review(self, name: str, appid: int | None, store: dict | None) -> Path:
        """리뷰 노트가 없으면 템플릿으로 만든다. 이미 있으면 건드리지 않는다."""
        gdir = self.game_dir(name)
        note = gdir / f"{safe_name(name)}.md"
        if note.exists():
            return note
        gdir.mkdir(parents=True, exist_ok=True)
        text = (self.path / "_templates" / "game-review.md").read_text(encoding="utf-8")
        today = datetime.now().strftime("%Y-%m-%d")
        values = {"title": name, "steam_appid": appid if appid else "", "created": today, "updated": today}
        if store:
            values.update({"genres": store.get("genres", []), "developers": store.get("developers", []),
                           "publishers": store.get("publishers", []), "release_date": store.get("release_date", "")})
        head, body = text.split("\n---\n", 1)
        lines = []
        for line in head.splitlines():
            key = line.split(":", 1)[0]
            lines.append(f"{key}: {q(values[key])}" if key in values and ":" in line else line)
        body = body.replace("{{title}}", name)
        note.write_text("\n".join(lines) + "\n---\n" + body, encoding="utf-8")
        return note

    def write_capture(self, game: str, cap: dict) -> Path:
        """cap: id, shot(원본 이미지 경로), marks, comment, section, star, clip(경로|None), clip_seconds,
        game_size, output_size, mode, exe_path, deferred"""
        cid = cap["id"]
        cdir = self.game_dir(game) / "captures"
        media = cdir / "media"
        media.mkdir(parents=True, exist_ok=True)

        image = media / f"{cid}.png"
        if Path(cap["shot"]).resolve() != image.resolve():  # 지연 캡처를 마무리할 때는 같은 파일
            shutil.copyfile(cap["shot"], image)
        marked = media / f"{cid}-marked.png"
        render_marks(image, cap["marks"], marked)
        clip_rel = ""
        if cap.get("clip"):
            clip_dst = media / f"{cid}.mp4"
            shutil.move(cap["clip"], clip_dst)
            clip_rel = f"media/{cid}.mp4"

        section = cap.get("section") or "미분류"
        now = datetime.fromisoformat(cap["captured_at"]) if cap.get("captured_at") else datetime.now().astimezone()
        fm = [
            "---",
            "type: capture",
            f"id: {q(cid)}",
            f"game: {q(f'[[{safe_name(game)}]]')}",
            f"session: {now.strftime('%Y-%m-%d')}",
            f"section: {section}",
            f"section_by: {'manual' if cap.get('section') else 'none'}",
            f"star: {'true' if cap.get('star') else 'false'}",
            'area: ""',
            "status: inbox",
            f"media: {'clip' if clip_rel else 'screenshot'}",
            f"image: media/{cid}.png",
            f"marked_image: media/{cid}-marked.png",
            f"clip: {q(clip_rel)}",
            f"clip_seconds: {cap['clip_seconds'] if clip_rel else ''}".rstrip(),
        ]
        if cap["marks"]:
            fm.append("marks:")
            fm += [f"  - {{n: {n}, x: {x:.4f}, y: {y:.4f}}}" for n, (x, y) in enumerate(cap["marks"], start=1)]
        else:
            fm.append("marks: []")
        fm += [
            f"game_resolution: {q(cap.get('game_size', ''))}",
            f"output_resolution: {q(cap.get('output_size', ''))}",
            f"capture_mode: {q(cap.get('mode', ''))}",
            f"exe_path: {q(cap.get('exe_path', ''))}",
            f"captured_at: {now.isoformat(timespec='seconds')}",
        ]
        if cap.get("deferred"):
            fm.append("deferred: true  # 전체화면 독점 중이라 오버레이 없이 저장됨. 마크/코멘트는 나중에")
        fm.append("---")

        body = ["", f"![[{cid}-marked.png]]", ""]
        if clip_rel:
            body += [f"![[{cid}.mp4]]", ""]
        body.append(cap.get("comment", "").strip())
        note = cdir / f"{cid}.md"
        note.write_text("\n".join(fm + body) + "\n", encoding="utf-8")
        return note
