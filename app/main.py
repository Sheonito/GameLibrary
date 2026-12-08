"""게임 도서관 캡처 앱: 창 선택 → 트레이 상주 → 단축키로 캡처 → 오버레이(마크·의견) → 볼트에 저장."""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import traceback
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu,
                               QMessageBox, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import deferred, phone, winutil
from .engine import Engine, extract_strip, log_event
from .gameinfo import GameDialog, GameMap, fetch_play, fetch_store, identify, is_multi_host
from .overlay import CaptureOverlay
from . import theme as T
from .picker import WindowPicker
from .theme import ACCENT
from .vault import Vault
from tools import review_sync

FROZEN = getattr(sys, "frozen", False)


def find_root() -> Path:
    """config/local.json이 있는 프로젝트 폴더. exe는 bin/GameRef/ 아래에 있으므로 위로 올라가며 찾는다."""
    start = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
    for d in [start, *start.parents]:
        if (d / "config" / "local.json").exists():
            return d
    return start


ROOT = find_root()
TMP = ROOT / "data" / "tmp"

WM_HOTKEY = 0x0312
CTRL, ALT, SHIFT, NOREPEAT = 0x2, 0x1, 0x4, 0x4000
# id: (수정키, 키, 표시 이름, 설명)
HOTKEYS = {1: (CTRL | SHIFT, "C", "Ctrl+Shift+C", "캡처 (마크·의견 입력)"),
           2: (CTRL | ALT, "G", "Ctrl+Alt+G", "캡처할 창 다시 선택"),
           3: (CTRL | ALT, "X", "Ctrl+Alt+X", "종료"),
           4: (CTRL | ALT, "R", "Ctrl+Alt+R", "긴 녹화 시작 / 끝")}
CAPTURE_KEY = HOTKEYS[1][2]
SIZES = [("원본 (게임 창 그대로)", None), ("1920×1080", (1920, 1080)), ("1280×720", (1280, 720))]


class OrganizeJob(QObject):
    """Claude 분류를 백그라운드에서 한 번에 하나만 돌린다."""
    done = Signal(dict)

    def __init__(self, root: Path, vault: Path, model: str):
        super().__init__()
        self.root, self.vault, self.model = root, vault, model
        self.running = False

    def start(self, game: str | None) -> bool:
        from .organizer import run_organize
        if self.running:
            return False
        self.running = True

        def work():
            try:
                res = run_organize(self.root, self.vault, game, self.model)
            except Exception as e:  # noqa: BLE001
                res = {"ok": False, "error": f"{type(e).__name__}: {e}", "remaining": -1}
            res["game"] = game
            self.running = False
            self.done.emit(res)
        threading.Thread(target=work, daemon=True).start()
        return True


def review_sync_name(vault: Vault, name: str) -> str:
    """게임 이름 → 볼트 폴더 이름."""
    return vault.game_dir(name).name


def run_bg(fn, done) -> None:
    """네트워크 같은 느린 일을 별도 스레드에서 하고, 결과를 UI 스레드로 돌려준다."""
    class _B(QObject):
        sig = Signal(object)
    b = _B()
    b.sig.connect(done)

    def work():
        try:
            res = fn()
        except Exception as e:
            log_event(ROOT, "백그라운드 오류: " + traceback.format_exc())
            res = e
        b.sig.emit(res)
    run_bg._keep = getattr(run_bg, "_keep", [])  # type: ignore[attr-defined]
    run_bg._keep.append(b)  # type: ignore[attr-defined]
    threading.Thread(target=work, daemon=True).start()


class StripBridge(QObject):
    """작업 스레드 밖(지연 캡처 마무리)에서 뽑은 필름스트립을 UI로."""
    strip = Signal(str, object, float, float)


# ---------------------------------------------------------------- 작업 스레드 (OBS·파일 저장)

class Worker(QObject):
    status = Signal(str)
    started = Signal(dict)
    snapped = Signal(dict)
    saved = Signal(dict)
    failed = Signal(str)
    game_size = Signal(str)
    stopped = Signal()
    strip = Signal(str, object, float, float)   # cap_id, [(초, jpg)], 전체 길이, 녹화 전 여유
    strip_failed = Signal(str, str)
    rec_state = Signal(str, bool)                # 긴 녹화 id, 녹화 중인지

    PRE_ROLL = 5.0   # 긴 녹화 앞에 붙이는 시작 전 영상 (초)

    def __init__(self, vault: Vault):
        super().__init__()
        self.vault = vault
        self.jobs: queue.Queue = queue.Queue()
        self.snaps: dict[str, dict] = {}
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def put(self, *job) -> None:
        self.jobs.put(job)

    def _cleanup(self, cap_id: str) -> None:
        res = self.snaps.pop(cap_id, {})
        long = res.get("long") or {}
        for f in (res.get("replay"), res.get("shot"), long.get("pre"), long.get("rec")):
            if f:
                try:
                    Path(f).unlink()
                except OSError:
                    pass
        shutil.rmtree(TMP / f"{cap_id}-strip", ignore_errors=True)

    def _start_strip(self, eng: Engine, cap_id: str, segments: list, total: float, pre: float) -> None:
        """필름스트립 프레임은 별도 스레드에서 뽑는다 (OBS 작업을 막지 않게)."""
        def emit(frames, _final):
            self.strip.emit(cap_id, frames, total, pre)

        def work():
            try:
                extract_strip(eng.ffmpeg, segments, TMP / f"{cap_id}-strip", emit,
                              cancelled=lambda: cap_id not in self.snaps)
            except Exception:
                log_event(ROOT, "필름스트립 오류: " + traceback.format_exc())
                self.strip_failed.emit(cap_id, "미리보기를 만들지 못했어요 (구간 선택은 됩니다)")
        threading.Thread(target=work, daemon=True).start()

    def _keep_deferred(self, eng: Engine, cap_id: str, p: dict, res: dict, note: Path, clip_len: float) -> None:
        """전체화면이라 카드 없이 저장한 캡처: 나중에 마크·의견·구간을 넣을 수 있게 영상을 보관한다."""
        long = res.get("long")
        media = note.parent / "media"
        if long:  # 긴 녹화는 전체를 이미 클립으로 저장했다 → 그 클립에서 다시 자른다
            vclip = media / f"{cap_id}.mp4"
            if not vclip.exists():
                return
            segs, total, pre, mode = [[str(vclip), 0.0, clip_len]], clip_len, long.get("pre_len", 0.0), "long"
        else:
            if not res.get("replay"):
                return
            dur = res.get("duration") or eng.duration(res["replay"])
            kept = deferred.keep_video(ROOT, cap_id, res["replay"])
            res["replay"] = None  # _cleanup이 지우지 않게
            segs, total, pre, mode = [[str(kept), 0.0, dur]], dur, 0.0, "replay"
        deferred.add(ROOT, {"id": cap_id, "game": p["game"], "note": str(note), "image": str(media / f"{cap_id}.png"),
                            "mode": mode, "segments": segs, "total": total, "pre": pre,
                            "exe_path": p.get("exe_path", ""), "game_size": res.get("game_size", ""),
                            "output_size": res.get("output_size", ""), "capture_mode": res.get("mode", ""),
                            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds")})

    def _clip_parts(self, eng: Engine, res: dict, clip: dict) -> list:
        """오버레이에서 고른 구간 → [(파일, 시작초, 끝초)]"""
        if not clip:
            return []
        long = res.get("long")
        total = res.get("duration") or 0.0
        if not long and res.get("replay") and not total:
            total = eng.duration(res["replay"])
        if "last" in clip:
            n = clip["last"]
            s, e = (0.0, total) if n == float("inf") else (max(0.0, total - n), total)
        else:
            s, e = clip["start"], min(clip["end"], total or clip["end"])
        if not long:
            return [(res["replay"], s, e)] if res.get("replay") else []
        parts, pre = [], long.get("pre_len", 0.0)
        if s < pre and long.get("pre"):
            parts.append((long["pre"], long["pre_start"] + s, long["pre_start"] + min(e, pre)))
        if e > pre and long.get("rec"):
            parts.append((long["rec"], max(0.0, s - pre), e - pre))
        return parts

    def _save(self, eng: Engine, cap_id: str, p: dict) -> dict:
        res = self.snaps.get(cap_id, {})
        shot = res.get("shot")
        if not shot:  # OBS 정지 화면 실패 → 단축키 순간 화면 즉시 캡처로 대신
            shot = str(TMP / f"{cap_id}-preview.png")
            p["preview"].save(shot)
        clip, clip_len = None, 0.0
        parts = self._clip_parts(eng, res, p.get("clip") or ({"last": p["clip_seconds"]} if p.get("clip_seconds") else {}))
        if parts:
            dst = TMP / f"{cap_id}.mp4"
            clip_len = eng.cut(parts, dst)
            if clip_len:
                clip = str(dst)
        note = self.vault.write_capture(p["game"], {
            "id": cap_id, "shot": shot, "marks": p["marks"], "comment": p["comment"], "section": p["section"],
            "star": p["star"], "clip": clip, "clip_seconds": clip_len, "game_size": res.get("game_size", ""),
            "output_size": res.get("output_size", ""), "mode": res.get("mode", ""), "exe_path": p["exe_path"],
            "deferred": p.get("deferred", False)})
        if p.get("deferred"):
            try:
                self._keep_deferred(eng, cap_id, p, res, note, clip_len)
            except Exception:
                log_event(ROOT, "지연 캡처 보관 오류: " + traceback.format_exc())
        try:
            review_sync.sync_game(self.vault.game_dir(p["game"]))
        except Exception:
            log_event(ROOT, "동기화 오류: " + traceback.format_exc())
        self._cleanup(cap_id)
        if shot.endswith("-preview.png"):
            Path(shot).unlink(missing_ok=True)
        return {"id": cap_id, "note": str(note), "clip": bool(clip), "wanted_clip": bool(parts or p.get("clip")),
                "deferred": p.get("deferred", False)}

    def _run(self) -> None:
        eng = Engine(ROOT)
        last_size = None
        while True:
            try:
                job = self.jobs.get(timeout=1.0)
            except queue.Empty:
                if eng.item_id is not None:  # 게임 화면 크기 변화 감지
                    try:
                        s = eng.source_size()
                        if s != last_size:
                            last_size = s
                            self.game_size.emit(s)
                    except Exception:
                        pass
                continue
            kind = job[0]
            try:
                if kind == "retarget" and eng.cl is None:  # 앞선 시작이 실패했으면 처음부터 다시 연결
                    job = ("start", job[1], job[2])
                    kind = "start"
                if kind == "start":
                    self.status.emit("OBS 준비 중…")
                    info = eng.start_session(job[1], job[2])
                    log_event(ROOT, f"세션 시작: {job[1]['exe']} {job[1]['client_w']}x{job[1]['client_h']} → {info}")
                    self.started.emit(info)
                elif kind == "retarget":
                    self.status.emit("창 확인 중…")
                    eng.apply_size(job[2] or (job[1]["client_w"], job[1]["client_h"]))
                    eng.set_target(job[1])
                    log_event(ROOT, f"대상 변경: {job[1]['exe']} ({eng.mode})")
                    self.started.emit({"size": eng.size, "replay": eng.replay_active(), "mode": eng.mode})
                elif kind == "size":
                    eng.apply_size(job[1])
                    self.started.emit({"size": eng.size, "replay": eng.replay_active(), "mode": eng.mode})
                elif kind == "snap":
                    res = eng.snap(TMP, job[1])
                    self.snaps[job[1]] = res
                    self.snapped.emit(res)
                    if res.get("replay") and res.get("duration"):
                        self._start_strip(eng, job[1], [(res["replay"], 0.0, res["duration"], 0.0)],
                                          res["duration"], 0.0)
                    else:
                        self.strip_failed.emit(job[1], "직전 영상이 없어요 · 사진만 저장됩니다")
                elif kind == "rec_start":
                    try:
                        info = eng.start_record()
                    except Exception:
                        self.rec_state.emit(job[1], False)
                        raise
                    self.snaps[job[1]] = {"long": {"pre": info["pre"], "pre_dur": info["pre_duration"]}}
                    log_event(ROOT, f"긴 녹화 시작: {job[1]}")
                    self.rec_state.emit(job[1], True)
                elif kind == "rec_stop":
                    rec_id = job[1]
                    res = self.snaps.setdefault(rec_id, {"long": {}})
                    long = res["long"]
                    shot = eng.screenshot(TMP, rec_id)  # 끝낸 순간의 게임 화면 (패널 등이 안 섞이게)
                    rec = eng.stop_record()
                    pre_dur = long.get("pre_dur", 0.0)
                    pre_len = min(self.PRE_ROLL, pre_dur) if long.get("pre") else 0.0
                    rec_dur = eng.duration(rec) if rec else 0.0
                    long.update({"rec": rec, "pre_len": pre_len, "pre_start": pre_dur - pre_len})
                    res.update({"id": rec_id, "mode": eng.mode, "shot": shot, "duration": pre_len + rec_dur,
                                "output_size": f"{eng.size[0]}x{eng.size[1]}"})
                    try:
                        res["game_size"] = eng.source_size()
                    except Exception:
                        res["game_size"] = ""
                    log_event(ROOT, f"긴 녹화 끝: {rec_id} {rec_dur:.1f}s (+앞 {pre_len:.1f}s)")
                    self.rec_state.emit(rec_id, False)
                    self.snapped.emit(res)
                    if rec:
                        segs = ([(long["pre"], long["pre_start"], pre_dur, 0.0)] if pre_len else []) +                                [(rec, 0.0, rec_dur, pre_len)]
                        self._start_strip(eng, rec_id, segs, pre_len + rec_dur, pre_len)
                    else:
                        self.strip_failed.emit(rec_id, "녹화 파일을 찾지 못했어요")
                elif kind == "save":
                    out = self._save(eng, job[1], job[2])
                    log_event(ROOT, f"저장: {out}")
                    self.saved.emit(out)
                elif kind == "discard":
                    self._cleanup(job[1])
                elif kind == "stop":
                    try:
                        eng.stop()
                    finally:
                        self.stopped.emit()
                    return
            except Exception as e:
                log_event(ROOT, "오류: " + traceback.format_exc())
                self.failed.emit(f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- 단축키

class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, on_hotkey):
        super().__init__()
        self.on_hotkey = on_hotkey

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                self.on_hotkey(int(msg.wParam))
                return True, 0
        return False, 0


# ---------------------------------------------------------------- 패널

PANEL_QSS = f"""
#card {{ background: {T.PAPER}; border: 1px solid {T.LINE}; border-radius: 6px; }}
#head {{ background: {T.BRAND}; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QLabel {{ color: {T.TEXT}; font-size: 10pt; }}
QLabel#title {{ color: white; font-size: 12pt; font-weight: 800; }}
QLabel#status {{ color: white; font-weight: 600; }}
QLabel#dim {{ color: {T.DIM}; }}
QLabel#key {{ color: {T.TEXT}; background: {T.SOFT}; border: 1px solid {T.LINE}; border-radius: 3px; padding: 1px 6px;
             font-family: Consolas; }}
QFrame#line {{ background: {T.LINE}; max-height: 1px; min-height: 1px; }}
{T.BUTTONS}
QPushButton#min {{ color: white; background: transparent; border: none; font-size: 13pt; padding: 0 8px; }}
QPushButton#min:hover {{ background: rgba(255, 255, 255, 40); }}
QPushButton#small {{ padding: 1px 8px; font-size: 9pt; min-height: 0; }}
"""


class Panel(QWidget):
    def __init__(self, app: "App"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)  # 다시 보일 때 게임 포커스를 뺏지 않음
        self.setStyleSheet(PANEL_QSS)
        card = QFrame(self)
        card.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(card)
        cardlay = QVBoxLayout(card)
        cardlay.setContentsMargins(1, 1, 1, 1)
        cardlay.setSpacing(0)
        headf = QFrame()
        headf.setObjectName("head")
        cardlay.addWidget(headf)
        bodyw = QWidget()
        cardlay.addWidget(bodyw)
        lay = QVBoxLayout(bodyw)
        lay.setContentsMargins(16, 12, 14, 14)
        lay.setSpacing(8)

        head = QHBoxLayout(headf)
        head.setContentsMargins(14, 8, 8, 8)
        title = QLabel("게임 도서관")
        title.setObjectName("title")
        self.status = QLabel("준비 중…")
        self.status.setObjectName("status")
        mini = QPushButton("—")
        mini.setObjectName("min")
        mini.setToolTip("숨기기 (오른쪽 아래 아이콘을 누르면 다시 열림)")
        mini.clicked.connect(self.hide)
        head.addWidget(title)
        head.addSpacing(8)
        head.addWidget(self.status, 1)
        head.addWidget(mini)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self.game = QLabel("-")
        self.mode = QLabel("-")
        self.game_size = QLabel("-")
        self.count = QLabel("0건")
        self.inbox = QLabel("-")
        self.size_box = QComboBox()
        for label, _ in SIZES:
            self.size_box.addItem(label)
        self.size_box.currentIndexChanged.connect(self.app.on_size_changed)
        gamew = QWidget()
        gl = QHBoxLayout(gamew)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(6)
        gl.addWidget(self.game, 1)
        self.change = QPushButton("바꾸기")
        self.change.setObjectName("small")
        self.change.setToolTip("지금 창의 게임 이름을 바꿉니다 (에뮬레이터에서 다른 게임을 켰을 때 등)")
        self.change.clicked.connect(self.app.change_game)
        gl.addWidget(self.change)
        for r, (name, w) in enumerate([("게임", gamew), ("캡처 방식", self.mode), ("게임 화면", self.game_size),
                                       ("저장 해상도", self.size_box), ("이번 세션", self.count),
                                       ("미분류", self.inbox)]):
            lbl = QLabel(name)
            lbl.setObjectName("dim")
            grid.addWidget(lbl, r, 0)
            grid.addWidget(w, r, 1)
        lay.addLayout(grid)
        lay.addWidget(self._line())

        keys = QGridLayout()
        keys.setHorizontalSpacing(12)
        keys.setVerticalSpacing(6)
        for r, (_, (_m, _k, label, desc)) in enumerate(HOTKEYS.items()):
            kl = QLabel(label)
            kl.setObjectName("key")
            keys.addWidget(kl, r, 0, Qt.AlignLeft)
            keys.addWidget(QLabel(desc), r, 1)
        keys.setColumnStretch(1, 1)
        lay.addLayout(keys)
        lay.addWidget(self._line())

        self.auto_org = QCheckBox("Claude로 자동 분류 (캡처 직후 · 종료할 때)")
        self.auto_org.setToolTip("캡처를 저장하면 바로 Claude Code가 의견을 보고 분류·영역·키워드를 정하고 알려 줍니다.\n"
                                 "종료할 때 남은 미분류도 나눈 뒤 보드 뷰를 띄웁니다.")
        self.auto_org.setChecked(self.app.settings.get("organize_on_quit", True))
        self.auto_org.toggled.connect(lambda v: self.app.set_setting("organize_on_quit", v))
        lay.addWidget(self.auto_org)
        self.no_card = QCheckBox("이 게임은 카드 없이 바로 저장 (전체화면 게임용)")
        self.no_card.setToolTip("캡처 카드가 뜨면 게임이 최소화되는 경우에 켜세요. 소리만 나고 저장되며,\n"
                                "마크·의견·영상 구간은 나중에 [마무리하기]로 넣습니다.")
        self.no_card.toggled.connect(self.app.set_no_card)
        lay.addWidget(self.no_card)
        self.def_btn = QPushButton("")
        self.def_btn.setObjectName("primary")
        self.def_btn.setToolTip("전체화면에서 카드 없이 저장한 캡처에 마크·의견·영상 구간을 넣습니다.")
        self.def_btn.clicked.connect(lambda: self.app.open_deferred())
        self.def_btn.setVisible(False)
        lay.addWidget(self.def_btn)

        btns = QHBoxLayout()
        b1 = QPushButton("창 다시 선택")
        b1.clicked.connect(self.app.repick)
        b2 = QPushButton("정리")
        b2.setToolTip("위키의 보드 뷰: 캡처를 분류별로 보고 고치고, 점수·요약 평가를 적는 화면")
        b2.clicked.connect(self.app.open_board)
        b2.setObjectName("primary")
        b3 = QPushButton("종료")
        b3.setObjectName("danger")
        b3.clicked.connect(self.app.quit)
        for b in (b1, b2, b3):
            btns.addWidget(b)
        lay.addLayout(btns)
        self.setFixedWidth(340)

    def _line(self) -> QFrame:
        f = QFrame()
        f.setObjectName("line")
        return f

    def place(self) -> None:
        self.adjustSize()
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 12, area.bottom() - self.height() - 12)

    def toggle(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.place()
            self.show()
            self.raise_()


# ---------------------------------------------------------------- 앱

def make_icon(active: bool) -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(ACCENT)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)
    p.setBrush(QColor("white"))
    p.drawEllipse(18, 18, 28, 28)
    p.setBrush(QColor("#E5484D") if active else ACCENT)
    p.drawEllipse(25, 25, 14, 14)
    p.end()
    return QIcon(pm)


def logical_rect(px: int, py: int, pw: int, ph: int) -> QRect:
    """물리 픽셀 영역 → Qt 논리 좌표. Qt는 모니터 원점은 물리 좌표 그대로, 크기는 배율로 나눠 쓴다."""
    screen = QGuiApplication.primaryScreen()
    cx, cy = px + pw // 2, py + ph // 2
    for s in QGuiApplication.screens():
        g, d = s.geometry(), s.devicePixelRatio()
        if g.x() <= cx < g.x() + g.width() * d and g.y() <= cy < g.y() + g.height() * d:
            screen = s
            break
    g, d = screen.geometry(), screen.devicePixelRatio()
    return QRect(round(g.x() + (px - g.x()) / d), round(g.y() + (py - g.y()) / d), round(pw / d), round(ph / d))


class App(QObject):
    def __init__(self, qapp: QApplication):
        super().__init__()
        self.qapp = qapp
        cfg_vault = __import__("json").loads((ROOT / "config" / "local.json").read_text(encoding="utf-8-sig"))["vault"]
        self.vault = Vault(Path(cfg_vault))
        self.settings_file = ROOT / "config" / "settings.json"
        try:
            self.settings = __import__("json").loads(self.settings_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.settings = {}
        self.job = OrganizeJob(ROOT, self.vault.path, self.settings.get("organize_model", "sonnet"))
        self.job.done.connect(self.on_organized)
        self.quitting = False
        self.stopped_engine = False
        self.games = GameMap(ROOT)
        self.window: dict | None = None
        self.game: dict | None = None      # {"name", "appid"}
        self.session = False
        self.ready = False
        self.saved_count = 0
        self.overlay: CaptureOverlay | None = None
        self.overlay_id: str | None = None
        self.last_id = ""
        self.recording: dict | None = None   # 긴 녹화 {"id", "t0", "live"}
        self.def_queue: list[dict] = []
        self.def_then = None
        self.def_total = 0
        self.msg_action = None               # 트레이 알림을 눌렀을 때 할 일
        self.last_fs = ""
        self.bridge = StripBridge()
        self.bridge.strip.connect(self.on_strip)
        self.fs_timer = QTimer(self)
        self.fs_timer.timeout.connect(self.watch_fullscreen)
        self.rec_timer = QTimer(self)
        self.rec_timer.timeout.connect(self.tick_record)
        self.phone_proc = None               # scrcpy (폰 화면)
        self.phone_t0 = 0.0
        self.phone_busy = False
        self.phone_timer = QTimer(self)      # 폰 화면 창이 뜨기를 기다림
        self.phone_timer.timeout.connect(self._phone_tick)
        self.phone_poll = QTimer(self)       # 폰에서 지금 켜진 게임 확인
        self.phone_poll.timeout.connect(self.check_phone)
        self.phone_serial: str | None = None  # 지금 폰 화면을 띄운 기기: USB 기기 번호 또는 무선 ip:port
        self.phone_connecting = False        # 기기 찾는 중 (USB → 무선 자동 연결)
        self.phone_watch_busy = False
        self.phone_seen_prev: str | None = "?"  # 지난번 자동 감지 결과 ("?" = 아직 모름)
        self.phone_watch = QTimer(self)     # 무선: 전에 페어링한 폰이 Wi-Fi에 나타나면 자동으로 폰 화면
        self.phone_watch.timeout.connect(self._phone_watch_tick)
        if self.settings.get(phone.SETTING):
            self.phone_watch.start(5000)

        self.worker = Worker(self.vault)
        self.worker.status.connect(self.on_status)
        self.worker.started.connect(self.on_started)
        self.worker.snapped.connect(self.on_snapped)
        self.worker.saved.connect(self.on_saved)
        self.worker.failed.connect(self.on_failed)
        self.worker.game_size.connect(self.on_game_size)
        self.worker.stopped.connect(self.after_stop)
        self.worker.strip.connect(self.on_strip)
        self.worker.strip_failed.connect(self.on_strip_failed)
        self.worker.rec_state.connect(self.on_rec_state)

        self.panel = Panel(self)
        self.picker = WindowPicker()
        self.picker.picked.connect(self.on_picked)
        self.picker.phone.connect(self.open_phone)

        self.tray = QSystemTrayIcon(make_icon(False))
        self.tray.setToolTip("게임 도서관 — 캡처할 창을 고르는 중")
        menu = QMenu()
        for text, slot in [("패널 열기/숨기기", self.panel.toggle), ("캡처할 창 다시 선택", self.repick),
                           ("폰 화면 열기 (안드로이드)", self.open_phone),
                           ("위키 열기", self.open_wiki), ("보드 뷰", self.open_board),
                           ("노트 폴더 열기", self.open_notes),
                           ("종료", self.quit)]:
            act = QAction(text, menu)
            act.triggered.connect(slot)
            menu.addAction(act)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray)
        self.tray.messageClicked.connect(self.on_message_clicked)

        self.hk_filter = HotkeyFilter(self.on_hotkey)
        qapp.installNativeEventFilter(self.hk_filter)
        hwnd = int(self.panel.winId())
        failed = [label for hid, (mod, k, label, _) in HOTKEYS.items()
                  if not winutil.user32.RegisterHotKey(hwnd, hid, mod | NOREPEAT, ord(k))]
        self.hotkey_warning = ", ".join(failed)

    # -------------------------------------------------- 시작 / 창 선택

    def begin(self) -> None:
        deferred.cleanup(ROOT)
        self.update_deferred()
        shutil.rmtree(TMP, ignore_errors=True)  # 지난 실행에서 남은 임시 파일
        TMP.mkdir(parents=True, exist_ok=True)
        self.picker.start()

    def repick(self) -> None:
        if self.overlay:
            return
        self.panel.hide()
        self.picker.start()

    def on_picked(self, info: dict | None) -> None:
        if info is None:
            if not self.session:
                self.qapp.quit()  # 처음 창 선택에서 취소하면 종료
            elif self.window:
                self.panel.place()
                self.panel.show()
            return
        is_phone = phone.is_phone_window(info)
        if is_phone:  # 폰 화면: 게임은 폰에서 켜진 앱으로 구분한다 (아래 check_phone)
            prev = self.window if phone.is_phone_window(self.window) else None
            info["phone"] = True
            info["exe_path"] = prev["exe_path"] if prev else phone.KEY_PREFIX
        changed_exe = not self.window or self.window.get("exe_path") != info.get("exe_path")
        self.window = info
        self.panel.mode.setText("확인 중…")
        size = SIZES[self.panel.size_box.currentIndex()][1]
        if not self.session:
            self.session = True
            self.tray.show()
            self.worker.start()
            self.worker.put("start", info, size)
        else:
            self.worker.put("retarget", info, size)
        self.panel.status.setText("준비 중…")
        self.panel.place()
        self.panel.show()
        if is_phone:
            if changed_exe:
                self.game = None
                self.panel.game.setText("폰에서 켜진 게임 확인 중…")
            self.phone_poll.start(4000)
            self.check_phone()
            return
        self.phone_poll.stop()
        if changed_exe or not self.game or is_multi_host(info):
            self.identify_game(info)

    def ask_host_game(self, info: dict) -> None:
        """에뮬레이터·MSW·브라우저: 실행 파일이 같아도 게임이 다를 수 있어 매번 확인한다."""
        hist, default = self.games.host_choices(info)
        guess = default or (self.game or {}).get("name") or info.get("title") or Path(info.get("exe", "")).stem
        dlg = GameDialog(info, {"exact": None, "candidates": hist, "guess": guess, "host": True})
        dlg.exec()
        choice = dlg.choice()
        if not choice["name"]:
            choice["name"] = guess
        self.games.put(info.get("exe_path", ""), choice["name"], choice["appid"], info.get("title", ""))
        self.set_game(choice)

    def change_game(self) -> None:
        """패널의 [바꾸기]: 지금 창의 게임 이름을 다시 고른다."""
        info = self.window
        if not info or self.overlay or phone.is_phone_window(info):
            return
        hist, _default = self.games.host_choices(info)
        names = {h["name"] for h in hist}
        cur = self.game or {}
        if cur.get("name") and cur["name"] not in names:
            hist = [{"name": cur["name"], "appid": cur.get("appid")}] + hist
        dlg = GameDialog(info, {"exact": None, "candidates": hist, "guess": cur.get("name", ""), "host": True})
        dlg.exec()
        choice = dlg.choice()
        if not choice["name"]:
            return
        self.games.put(info.get("exe_path", ""), choice["name"], choice["appid"], info.get("title", ""))
        self.set_game(choice)

    def identify_game(self, info: dict) -> None:
        if is_multi_host(info):
            self.ask_host_game(info)
            return
        known = self.games.get(info.get("exe_path", ""))
        if known:
            self.set_game({"name": known["name"], "appid": known.get("appid")})
            return
        self.game = None
        self.panel.game.setText("확인 중…")
        run_bg(lambda: identify(info), lambda res: self.on_identified(info, res))

    def on_identified(self, info: dict, res) -> None:
        if isinstance(res, Exception):
            res = {"exact": None, "candidates": [], "guess": info.get("title") or info.get("exe", "")}
        if res.get("exact"):
            choice = res["exact"]
        else:
            dlg = GameDialog(info, res)
            dlg.exec()
            choice = dlg.choice()
        self.games.put(info.get("exe_path", ""), choice["name"], choice["appid"], info.get("title", ""))
        self.set_game(choice)

    def set_game(self, game: dict) -> None:
        self.game = game
        self.panel.no_card.blockSignals(True)
        self.panel.no_card.setChecked(self.no_card())
        self.panel.no_card.blockSignals(False)
        self.panel.game.setText(game["name"])
        package = phone.package_of((self.window or {}).get("exe_path", ""))
        self.panel.game.setToolTip(f"안드로이드: {package}" if package else
                                   f"{self.window['exe'] if self.window else ''}  스팀 ID: {game.get('appid') or '없음'}")
        self.update_status()
        self.update_inbox()

        def prepare():
            store = None
            gdir = self.vault.game_dir(game["name"])
            if package:
                try:
                    store = fetch_play(gdir, package)
                except Exception as e:  # 상점에 없는 앱·오프라인: 리뷰 노트만 만든다
                    log_event(ROOT, f"Google Play 정보 실패: {e}")
            elif game.get("appid"):
                try:
                    store = fetch_store(gdir, game["appid"])
                except Exception as e:  # 오프라인 등: 리뷰 노트만 만든다 (/organize가 나중에 채움)
                    log_event(ROOT, f"스팀 정보 실패: {e}")
            return self.vault.ensure_review(game["name"], game.get("appid"), store)
        run_bg(prepare, lambda note: log_event(ROOT, f"리뷰 노트: {note}"))

    def on_size_changed(self, idx: int) -> None:
        if not self.session or not self.window:
            return
        size = SIZES[idx][1] or (self.window["client_w"], self.window["client_h"])
        self.panel.status.setText("저장 해상도 변경 중…")
        self.worker.put("size", size)

    # -------------------------------------------------- 캡처

    def on_hotkey(self, hid: int) -> None:
        if hid == 1:
            self.capture()
        elif hid == 2:
            self.repick()
        elif hid == 3:
            self.quit()
        elif hid == 4:
            self.toggle_record()

    def new_id(self) -> str:
        cap_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        if cap_id == self.last_id or cap_id.startswith(self.last_id + "-"):
            cap_id = f"{cap_id}-{datetime.now().strftime('%f')[:3]}"
        self.last_id = cap_id
        return cap_id

    def grab_game(self):
        """게임 창 안쪽의 지금 화면 (QImage, 물리 좌표 rect). 최소화면 None."""
        x, y, w, h = winutil.client_rect_screen(self.window["hwnd"])
        if w < 16 or h < 16:
            return None, (x, y, w, h)
        raw = winutil.grab_rect(x, y, w, h)
        return QImage(raw, w, h, w * 4, QImage.Format_RGB32).copy(), (x, y, w, h)

    # -------------------------------------------------- 긴 녹화

    def toggle_record(self) -> None:
        if not self.session:
            return
        if self.recording is None:
            if not self.ready or not self.game:
                self.tray.showMessage("게임 도서관", "아직 준비 중이에요.", QSystemTrayIcon.Warning, 3000)
                return
            if self.overlay:
                return
            self.recording = {"id": self.new_id(), "t0": datetime.now(), "live": False}
            self.worker.put("rec_start", self.recording["id"])
            self.panel.status.setText("● 녹화 시작 중…")
            return
        if not self.recording.get("live"):
            return  # 아직 시작 처리 중
        if self.overlay:
            self.tray.showMessage("게임 도서관", "캡처 입력을 먼저 마쳐 주세요 (Enter 저장 / Esc 취소).",
                                  QSystemTrayIcon.Warning, 3000)
            return
        self.stop_record(open_overlay=True)

    def stop_record(self, open_overlay: bool) -> None:
        rec = self.recording
        self.recording = None
        self.rec_timer.stop()
        rec_id = rec["id"]
        secs = (datetime.now() - rec["t0"]).total_seconds()
        img, (x, y, w, h) = self.grab_game()
        self.worker.put("rec_stop", rec_id)
        base = {"game": self.game["name"], "exe_path": self.window.get("exe_path", ""),
                "preview": img if img is not None else QImage(16, 16, QImage.Format_RGB32)}
        if not open_overlay or img is None or self.deferred_mode():
            winutil.shutter(ROOT / "data" / "shutter.wav")
            self.worker.put("save", rec_id, {**base, "marks": [], "comment": "", "section": None, "star": False,
                                             "clip": {"last": float("inf")}, "clip_seconds": 0, "deferred": True})
            self.update_status()
            return
        sub = f"긴 녹화 {int(secs // 60)}:{int(secs % 60):02d}"
        self.open_overlay(rec_id, base, img, (x, y, w, h), [], mode="long", subtitle=sub)
        self.overlay.strip.set_error("녹화 마무리 중…")

    def tick_record(self) -> None:
        if not self.recording:
            return
        secs = int((datetime.now() - self.recording["t0"]).total_seconds())
        text = f"● 녹화 중 {secs // 60}:{secs % 60:02d}"
        self.panel.status.setText(text + "  (Ctrl+Alt+R 끝)")
        self.tray.setToolTip(f"게임 도서관 — {text}\nCtrl+Alt+R로 끝내기")

    def on_rec_state(self, rec_id: str, active: bool) -> None:
        if active and self.recording and self.recording["id"] == rec_id:
            self.recording["live"] = True
            self.recording["t0"] = datetime.now()
            self.rec_timer.start(1000)
            self.tick_record()
            self.tray.showMessage("게임 도서관", "긴 녹화를 시작했어요. 끝낼 때 Ctrl+Alt+R", QSystemTrayIcon.Information, 2500)
        elif not active and self.recording and self.recording["id"] == rec_id:
            self.recording = None  # 시작 실패
            self.rec_timer.stop()
            self.update_status()

    def on_strip(self, cap_id: str, frames, total: float, pre: float) -> None:
        if self.overlay and self.overlay_id == cap_id:
            self.overlay.set_strip(frames, total, pre)

    def on_strip_failed(self, cap_id: str, text: str) -> None:
        if self.overlay and self.overlay_id == cap_id:
            self.overlay.strip_failed(text)

    def capture(self) -> None:
        if not self.session or self.overlay:
            return
        if not self.ready or not self.game:
            text = ("폰에서 게임을 켜 주세요. 켜진 게임을 확인하면 캡처할 수 있어요."
                    if self.ready and (self.window or {}).get("phone") else
                    "아직 준비 중이에요. 패널에서 게임 이름 확인을 마쳐 주세요.")
            self.tray.showMessage("게임 도서관", text, QSystemTrayIcon.Warning, 3000)
            return
        # 단축키 순간 화면을 바로 찍어 둔다 (OBS 원본이 오면 교체, 실패하면 이걸로 저장). 게임은 멈추지 않는다.
        preview, (x, y, w, h) = self.grab_game()
        if preview is None:
            self.tray.showMessage("게임 도서관", "게임 창이 최소화되어 있어요.", QSystemTrayIcon.Warning, 3000)
            return
        cap_id = self.new_id()
        marks = []
        cx, cy = winutil.cursor_pos()
        if winutil.cursor_visible() and x <= cx < x + w and y <= cy < y + h:
            marks.append(((cx - x) / w, (cy - y) / h))  # 커서 위치에 기본 마크
        self.worker.put("snap", cap_id)

        base = {"game": self.game["name"], "exe_path": self.window.get("exe_path", ""), "preview": preview}
        if self.deferred_mode():
            # 전체화면 독점 게임 위에는 오버레이를 띄울 수 없다 → 바로 저장하고 소리로만 알린다
            winutil.shutter(ROOT / "data" / "shutter.wav")
            self.worker.put("save", cap_id, {**base, "marks": marks, "comment": "", "section": None, "star": False,
                                             "clip_seconds": 0, "deferred": True})
            return

        self.open_overlay(cap_id, base, preview, (x, y, w, h), marks)

    def open_overlay(self, cap_id: str, base: dict, preview: QImage, rect, marks, mode: str = "replay",
                     subtitle: str = "") -> None:
        ov = CaptureOverlay(logical_rect(*rect), preview, self.game["name"], marks, mode, subtitle)
        ov.saved.connect(lambda p: self.finish_capture(cap_id, {**base, **p}))
        ov.cancelled.connect(lambda: self.cancel_capture(cap_id))
        self.overlay, self.overlay_id = ov, cap_id
        self.panel_was_visible = self.panel.isVisible()
        self.panel.hide()  # 패널이 카드를 가리지 않도록 캡처 중엔 숨김
        ov.show_and_focus()
        winutil.user32.SetForegroundWindow(int(ov.winId()))
        ov.activateWindow()
        ov.edit.setFocus()

    def _close_overlay(self) -> None:
        if self.overlay:
            self.overlay.close()
            self.overlay.deleteLater()
        self.overlay, self.overlay_id = None, None
        if getattr(self, "panel_was_visible", False):
            self.panel.show()
        if self.recording:
            self.tick_record()
        if self.window:
            winutil.set_foreground(self.window["hwnd"])  # 게임으로 복귀

    def finish_capture(self, cap_id: str, payload: dict) -> None:
        self._close_overlay()
        self.panel.status.setText("저장 중…")
        self.worker.put("save", cap_id, payload)

    def cancel_capture(self, cap_id: str) -> None:
        self._close_overlay()
        self.worker.put("discard", cap_id)

    def on_snapped(self, res: dict) -> None:
        if self.overlay and self.overlay_id == res["id"] and res.get("shot"):
            img = QImage(res["shot"])
            if not img.isNull():
                self.overlay.set_image(img)  # OBS가 가져온 게임 원본 화면으로 교체

    def on_saved(self, out: dict) -> None:
        self.saved_count += 1
        self.panel.count.setText(f"{self.saved_count}건 저장")
        if out.get("wanted_clip") and not out.get("clip"):
            self.tray.showMessage("게임 도서관", "사진은 저장했지만 영상 자르기에 실패했어요.", QSystemTrayIcon.Warning, 4000)
        if out.get("deferred") and not getattr(self, "told_deferred", False):
            self.told_deferred = True  # 세션에 한 번만
            self.tray.showMessage("게임 도서관", "카드 없이 저장했어요. 전체화면에서 나오면 마크·의견·영상 구간을 넣을 수 있어요 "
                                  "(패널의 [마무리하기]).", QSystemTrayIcon.Information, 4000)
        self.update_status("저장됨 · ")
        self.update_inbox()
        self.update_deferred()
        if not out.get("deferred") and out.get("note"):
            self.classify_soon(out["note"])

    # -------------------------------------------------- 캡처 직후 분류 (Claude)

    def classify_soon(self, note: str) -> None:
        """저장한 캡처를 바로 분류한다. 분류가 돌고 있으면 끝난 뒤 한 번 더 돌린다 (그 사이 캡처를 모아서)."""
        if not self.settings.get("organize_on_quit", True):
            return
        self.cls_notes = getattr(self, "cls_notes", []) + [note]
        game = Path(note).parent.parent.name  # Games/<게임>/captures/<id>.md
        if not self.job.start(game):
            self.cls_again = game

    def tell_classified(self, res: dict) -> None:
        notes = [n for n in getattr(self, "cls_notes", []) if Path(n).parent.parent.name == (res.get("game") or "")]
        if not notes:
            return
        caps = []
        for n in notes:
            try:
                caps.append(review_sync.read_capture(Path(n)))
            except Exception:  # noqa: BLE001  캡처가 지워졌을 수 있음
                pass
        done = [c for c in caps if c["status"] != "inbox"]
        self.cls_notes = [n for n in self.cls_notes if n not in notes] + [
            n for n, c in zip(notes, caps) if c["status"] == "inbox"]
        if not done:
            return
        if len(done) == 1:
            c = done[0]
            line = " · ".join(x for x in [c["section"], c["area"]] + [f"#{k}" for k in c["concepts"]] if x)
            self.tray.showMessage("Claude가 분류했어요", line or c["section"], QSystemTrayIcon.Information, 4000)
        else:
            from collections import Counter
            cnt = Counter(c["section"] for c in done)
            self.tray.showMessage(f"Claude가 {len(done)}건 분류했어요", " · ".join(f"{k} {v}" for k, v in cnt.items()),
                                  QSystemTrayIcon.Information, 4000)

    # -------------------------------------------------- 지연 모드 (전체화면 독점)

    def no_card(self) -> bool:
        exe = (self.window or {}).get("exe_path", "")
        return bool(exe) and exe in self.settings.get("no_card_exes", [])

    def set_no_card(self, on: bool) -> None:
        exe = (self.window or {}).get("exe_path", "")
        if not exe:
            return
        lst = [e for e in self.settings.get("no_card_exes", []) if e != exe] + ([exe] if on else [])
        self.set_setting("no_card_exes", lst)

    def deferred_mode(self) -> bool:
        return self.no_card() or winutil.fullscreen_state() == "전체화면 독점(D3D)"

    def update_deferred(self) -> int:
        n = len(deferred.pending(ROOT))
        self.panel.def_btn.setText(f"전체화면 캡처 {n}건 마무리하기")
        self.panel.def_btn.setVisible(n > 0)
        if self.panel.isVisible():
            self.panel.place()
        return n

    def watch_fullscreen(self) -> None:
        """전체화면 게임에서 빠져나오면 (Alt+Tab, 창모드 전환) 마무리할 캡처를 알려준다."""
        st = winutil.fullscreen_state()
        left = self.last_fs == "전체화면 독점(D3D)" and st != self.last_fs
        self.last_fs = st
        if left and not self.overlay:
            n = len(deferred.pending(ROOT))
            if n:
                self.msg_action = self.open_deferred
                self.tray.showMessage("게임 도서관", f"전체화면에서 찍은 캡처 {n}건이 있어요. 눌러서 마크·의견·영상 구간을 넣으세요.",
                                      QSystemTrayIcon.Information, 6000)

    def on_message_clicked(self) -> None:
        act, self.msg_action = self.msg_action, None
        if act:
            act()

    def open_deferred(self, then=None) -> None:
        """마무리 안 된 지연 캡처를 하나씩 연다. then: 다 끝나면 (또는 없으면) 부를 함수."""
        if self.overlay:
            return
        self.def_queue = deferred.pending(ROOT)
        self.def_total = len(self.def_queue)
        self.def_then = then
        self.panel_was_visible = self.panel.isVisible()
        self.panel.hide()
        self._next_deferred()

    def _next_deferred(self) -> None:
        if not self.def_queue:
            self.overlay, self.overlay_id = None, None
            if getattr(self, "panel_was_visible", False) and not self.quitting:
                self.panel.show()
            self.update_deferred()
            then, self.def_then = self.def_then, None
            if then:
                then()
            return
        item = self.def_queue.pop(0)
        img = QImage(item["image"])
        if img.isNull():
            return self._next_deferred()
        area = QGuiApplication.primaryScreen().availableGeometry()
        s = min(area.width() * 0.94 / img.width(), area.height() * 0.94 / img.height())
        w, h = int(img.width() * s), int(img.height() * s)
        rect = QRect(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h)
        k = self.def_total - len(self.def_queue)
        when = item.get("captured_at", "")[11:16]
        ov = CaptureOverlay(rect, img, item["game"], [], item.get("mode", "replay"),
                            f"전체화면 캡처 {k}/{self.def_total} · {when}", editor=True)
        ov.saved.connect(lambda p: self._finish_deferred(item, p))
        ov.cancelled.connect(lambda: self._skip_deferred())
        self.overlay, self.overlay_id = ov, item["id"]
        ov.show_and_focus()
        winutil.user32.SetForegroundWindow(int(ov.winId()))
        tmp = TMP / f"{item['id']}-strip"
        cid = item["id"]

        def strip():
            from .engine import Engine
            eng = Engine(ROOT)
            extract_strip(eng.ffmpeg, deferred.strip_segments(item), tmp,
                          lambda fr, _f: self.bridge.strip.emit(cid, fr, item["total"], item.get("pre", 0.0)),
                          cancelled=lambda: self.overlay_id != cid)
        threading.Thread(target=strip, daemon=True).start()

    def _close_editor(self) -> None:
        if self.overlay:
            self.overlay.close()
            self.overlay.deleteLater()
        self.overlay, self.overlay_id = None, None

    def _finish_deferred(self, item: dict, p: dict) -> None:
        self._close_editor()

        def done(res):
            if isinstance(res, Exception):
                self.tray.showMessage("게임 도서관", f"마무리 저장 실패: {res}", QSystemTrayIcon.Warning, 5000)
            elif not self.quitting:  # 종료 중이면 뒤이어 한꺼번에 분류한다
                self.classify_soon(item["note"])
            self.update_inbox()
            self.update_deferred()
        run_bg(lambda: deferred.finish(ROOT, self.vault, item, p), done)
        self._next_deferred()

    def _skip_deferred(self) -> None:
        self._close_editor()
        self._next_deferred()

    def update_inbox(self) -> None:
        if self.game:
            from .organizer import inbox_count
            n = inbox_count(self.vault.path, review_sync_name(self.vault, self.game["name"]))
            self.panel.inbox.setText(f"{n}건" + (" (보드 뷰에서 분류)" if n else ""))

    def update_status(self, prefix: str = "") -> None:
        if not self.ready:
            return
        if self.recording and self.recording.get("live"):
            self.tick_record()
            return
        if not self.game:
            self.panel.status.setText("게임 이름 확인 중")
        else:
            self.panel.status.setText(prefix + "캡처 대기 중")

    # -------------------------------------------------- 기타

    def open_notes(self) -> None:
        target = self.vault.game_dir(self.game["name"]) if self.game else self.vault.path
        os.startfile(target if target.exists() else self.vault.path)

    def set_setting(self, key: str, value) -> None:
        self.settings[key] = value
        self.settings_file.write_text(__import__("json").dumps(self.settings, ensure_ascii=False, indent=2),
                                      encoding="utf-8")

    # -------------------------------------------------- 폰 화면 (안드로이드, scrcpy)

    def open_phone(self) -> None:
        """폰 화면 창을 띄우고, 뜨면 그 창을 캡처 대상으로 고른다."""
        if self.overlay:
            return
        if not phone.available(ROOT):
            QMessageBox.warning(None, "게임 도서관", "폰 화면 도구(scrcpy)가 프로그램 폴더에 없어요.\n"
                                "게임 도서관을 다시 설치해 주세요.")
            return self._phone_back()
        p = self.phone_proc
        if p and p.poll() is None:  # 이미 떠 있으면 그 창을 바로 고른다
            hwnd = winutil.window_of_pid(p.pid)
            if hwnd:
                winutil.set_foreground(hwnd)
                return self.on_picked(winutil.window_info(hwnd))
        if self.phone_connecting:
            return
        self.panel.hide()
        self.tray.show()
        self.tray.setToolTip("게임 도서관 — 폰 찾는 중")
        self.phone_connecting = True
        last = self.settings.get(phone.SETTING)
        run_bg(lambda: phone.pick(ROOT, last), self._phone_picked)  # USB가 있으면 USB, 없으면 무선 자동 연결

    def _phone_picked(self, res) -> None:
        self.phone_connecting = False
        if isinstance(res, Exception):
            return self._phone_failed(("폰 연결 도구를 실행하지 못했어요", f"{type(res).__name__}: {res}"))
        if res.get("fail"):
            return self._phone_failed(res["fail"])
        self._phone_launch(res["serial"])

    def _phone_launch(self, serial: str) -> None:
        """기기를 정했으면 scrcpy로 그 기기의 화면을 띄운다."""
        self.phone_serial = serial
        wireless = phone.is_wireless(serial)
        if wireless:  # 다음에 자동으로 다시 붙을 수 있게 기억 (주소 + mDNS 이름)
            run_bg(lambda: phone.remember_info(ROOT, serial), self._phone_remember)
        self.tray.setToolTip("게임 도서관 — 폰 화면 여는 중")
        try:
            self.phone_proc = phone.start(ROOT, serial)
        except OSError as e:
            QMessageBox.warning(None, "게임 도서관", f"폰 화면 도구를 실행하지 못했어요.\n{e}")
            return self._phone_back()
        log_event(ROOT, f"폰 화면 여는 중 ({'무선' if wireless else 'USB'})")
        self.phone_t0 = __import__("time").monotonic()
        self.phone_timer.start(300)

    def _phone_tick(self) -> None:
        p = self.phone_proc
        if p is None:
            self.phone_timer.stop()
            return
        if p.poll() is not None:  # 연결 실패로 끝남
            self.phone_timer.stop()
            self.phone_proc = None
            serial = self.phone_serial
            run_bg(lambda: phone.diagnose(ROOT, serial), self._phone_failed)
            return
        hwnd = winutil.window_of_pid(p.pid)
        if hwnd and winutil.client_size(hwnd)[0] > 50:
            self.phone_timer.stop()
            log_event(ROOT, "폰 화면 열림")
            QTimer.singleShot(400, lambda: self.on_picked(winutil.window_info(hwnd)))  # 창 크기가 자리 잡게
        elif __import__("time").monotonic() - self.phone_t0 > 30:
            self.phone_timer.stop()
            self._phone_failed(("폰 화면이 뜨지 않아요", "폰 잠금을 풀고 [다시 시도]를 눌러 주세요."))

    def _phone_failed(self, res) -> None:
        title, text = res if isinstance(res, tuple) else ("폰 화면을 띄우지 못했어요", str(res))
        log_event(ROOT, f"폰 화면 실패: {title}")
        box = QMessageBox()
        box.setWindowTitle("게임 도서관 — 폰 화면")
        box.setWindowFlag(Qt.WindowStaysOnTopHint)
        box.setIcon(QMessageBox.Information)
        box.setText(f"<b>{title}</b>")
        box.setInformativeText(text)
        retry = box.addButton("다시 시도", QMessageBox.AcceptRole)
        wifi = box.addButton("무선으로 연결", QMessageBox.ActionRole)
        box.addButton("취소", QMessageBox.RejectRole)
        box.setDefaultButton(retry)
        box.exec()
        if box.clickedButton() is retry:
            self.open_phone()
        elif box.clickedButton() is wifi:
            self.open_wireless()
        else:
            self._phone_back()

    def open_wireless(self) -> None:
        """무선 연결 창 (처음 한 번 페어링: QR 또는 페어링 코드). 연결되면 바로 폰 화면."""
        from .wireless import WirelessDialog
        first = not self.settings.get(phone.SETTING)
        dlg = WirelessDialog(ROOT)
        self.phone_watch.stop()  # 창이 떠 있는 동안 자동 감지와 겹치지 않게
        ok = dlg.exec() and dlg.serial
        if self.settings.get(phone.SETTING) or ok:
            self.phone_watch.start(5000)
        if not ok:
            return self._phone_back()
        log_event(ROOT, "무선 연결 성공")
        if first:
            self.tray.showMessage("게임 도서관", "무선 연결 완료! 다음부터는 폰에서 '무선 디버깅'만 켜면 "
                                  "PC에 폰 화면이 자동으로 떠요.", QSystemTrayIcon.Information, 6000)
        self._phone_launch(dlg.serial)

    def _phone_remember(self, info) -> None:
        if isinstance(info, Exception) or not info.get("addr"):
            return
        if info["addr"] != self.settings.get(phone.SETTING):
            self.set_setting(phone.SETTING, info["addr"])
        if info.get("name") and info["name"] != self.settings.get(phone.SETTING + "_name"):
            self.set_setting(phone.SETTING + "_name", info["name"])
        if not self.phone_watch.isActive():
            self.phone_watch.start(5000)

    def _phone_watch_tick(self) -> None:
        """무선 자동 감지: 창을 고르는 중이거나 폰 화면이 끊겼을 때만, 전에 페어링한 폰이 나타나면 폰 화면을 연다.
        PC 게임을 캡처하는 중에는 건드리지 않는다 (트레이 '폰 화면 열기'로)."""
        if self.phone_watch_busy:
            return
        if (self.phone_connecting or self.overlay or self.quitting
                or (self.phone_proc and self.phone_proc.poll() is None) or (self.recording or {}).get("live")):
            self.phone_seen_prev = "?"  # 폰 화면이 떠 있던 동안은 '이미 붙어 있음'으로 친다
            return
        choosing = bool(self.picker.overlays)
        phone_dropped = bool(self.window and self.window.get("phone"))
        if not (choosing or phone_dropped):
            self.phone_seen_prev = "?"  # 다시 지켜보기 시작할 땐 그때 상태부터 (이미 켜져 있던 폰으로 끼어들지 않게)
            return
        self.phone_watch_busy = True
        last, name = self.settings.get(phone.SETTING), self.settings.get(phone.SETTING + "_name")
        run_bg(lambda: phone.watch_once(ROOT, last, name), self._phone_seen)

    def _phone_seen(self, serial) -> None:
        """폰이 '새로 나타났을 때'만 연다: 무선 디버깅을 켰거나 Wi-Fi 범위로 들어옴.
        이미 붙어 있던 폰이면 열지 않는다 (사용자가 폰 화면 창을 닫았는데 다시 뜨면 곤란)."""
        self.phone_watch_busy = False
        serial = None if isinstance(serial, Exception) else serial
        prev, self.phone_seen_prev = self.phone_seen_prev, serial
        if not serial or prev is not None or self.phone_connecting or self.overlay:
            return
        if self.phone_proc and self.phone_proc.poll() is None:
            return
        log_event(ROOT, f"무선 폰 감지: {serial}")
        if self.picker.overlays:
            self.picker.finish(None, phone=True)  # 창 선택을 닫고 → open_phone
        elif self.window and self.window.get("phone"):
            self.open_phone()

    def _phone_back(self) -> None:
        """폰 화면을 못 띄웠을 때: 아직 창을 안 골랐으면 창 선택으로, 아니면 패널로."""
        if not self.session:
            self.picker.start()
        elif self.window:
            self.panel.place()
            self.panel.show()

    def check_phone(self) -> None:
        if self.phone_busy or not (self.window or {}).get("phone"):
            return
        self.phone_busy = True
        serial = self.phone_serial
        run_bg(lambda: phone.foreground_package(ROOT, serial), self.on_phone_app)

    def on_phone_app(self, pkg) -> None:
        self.phone_busy = False
        if not (self.window or {}).get("phone"):
            return
        if isinstance(pkg, Exception) or not pkg:
            if not self.game:
                self.panel.game.setText("폰 연결 확인 중…")
            return
        if phone.is_system(pkg):  # 홈 화면·설정 등: 하던 게임은 그대로
            if not self.game:
                self.panel.game.setText("폰에서 게임을 켜 주세요")
            return
        key = phone.KEY_PREFIX + pkg
        if self.window.get("exe_path") == key or self.overlay or (self.recording and self.recording.get("live")):
            return  # 같은 게임이거나, 캡처 카드·긴 녹화 중이면 끝난 뒤에 바꾼다
        log_event(ROOT, f"폰 게임: {pkg}")
        self.window["exe_path"] = key
        self.identify_game(self.window)

    def open_wiki_page(self, page: str = "index.html", query: str = "") -> None:
        """위키 창을 연다. 위키 서버가 떠 있으면 그 창만, 아니면 '게임 도서관 --wiki'로 서버째 띄운다."""
        from . import webapp
        target = webapp.wiki_target(page, query)
        url = webapp.live_url(ROOT)
        if url:
            webapp.open_url(f"{url}/{target}")
            return
        subprocess.Popen(wiki_command(target), cwd=str(ROOT), creationflags=CREATE_NO_WINDOW)

    def open_wiki(self) -> None:
        self.open_wiki_page()

    def open_board(self) -> None:
        from urllib.parse import quote
        game = review_sync_name(self.vault, self.game["name"]) if self.game else None
        self.open_wiki_page("board.html", f"game={quote(game)}" if game else "")

    def on_organized(self, res: dict) -> None:
        self.update_inbox()
        if self.quitting:
            if not res.get("ok"):
                self.tray.showMessage("게임 도서관", "자동 분류 실패: " + (res.get("error") or "")[:150],
                                      QSystemTrayIcon.Warning, 5000)
            self.open_board()  # 점수·요약 평가는 위키 보드 뷰에서 (캡처 앱은 여기서 끝난다)
            self.qapp.quit()
            return
        if res.get("ok"):
            self.tell_classified(res)
        else:
            self.tray.showMessage("게임 도서관", "분류 실패: " + (res.get("error") or "")[:150], QSystemTrayIcon.Warning, 5000)
        again, self.cls_again = getattr(self, "cls_again", None), None
        if again:  # 분류하는 동안 새로 찍은 캡처
            self.job.start(again)

    def after_stop(self) -> None:
        """OBS를 멈춘 뒤: 미분류가 있고 자동 분류가 켜져 있으면 분류 → 보드 뷰, 아니면 종료."""
        if self.stopped_engine:
            return
        self.stopped_engine = True
        self.fs_timer.stop()
        if deferred.pending(ROOT):
            self.tray.showMessage("게임 도서관", "전체화면에서 찍은 캡처에 마크·의견을 넣어 주세요. (Esc: 나중에)",
                                  QSystemTrayIcon.Information, 4000)
            self.open_deferred(then=self.after_deferred)
            return
        self.after_deferred()

    def after_deferred(self) -> None:
        from .organizer import inbox_count
        game = review_sync_name(self.vault, self.game["name"]) if self.game else None
        if self.settings.get("organize_on_quit", True) and game and inbox_count(self.vault.path, game):
            self.tray.setToolTip("게임 도서관 — 분류 중")
            self.tray.showMessage("게임 도서관", "Claude가 이번 캡처를 분류하고 있어요. 끝나면 보드 뷰가 열려요.",
                                  QSystemTrayIcon.Information, 4000)
            if not self.job.start(game):
                pass  # 이미 분류 중이면 그 결과를 기다린다
            return
        self.qapp.quit()

    def on_tray(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.panel.toggle()

    def quit(self) -> None:
        if self.overlay or self.quitting:
            return
        self.quitting = True
        self.panel.hide()
        self.tray.setToolTip("게임 도서관 — 종료 중")
        if self.recording and self.recording.get("live"):
            self.stop_record(open_overlay=False)  # 녹화는 통째로 저장 (의견은 보드 뷰에서)
        if self.session:
            self.worker.put("stop")
            QTimer.singleShot(15000, self.after_stop)  # 저장이 밀려 있어도 15초 뒤엔 다음 단계로
        else:
            self.qapp.quit()

    def on_status(self, text: str) -> None:
        self.panel.status.setText(text)

    def on_started(self, info: dict) -> None:
        if not self.fs_timer.isActive():
            self.fs_timer.start(2000)
        w, h = info["size"]
        self.panel.size_box.blockSignals(True)
        self.panel.size_box.setItemText(0, f"원본 ({self.window['client_w']}×{self.window['client_h']})")
        self.panel.size_box.blockSignals(False)
        self.ready = bool(info.get("replay"))
        mode = info.get("mode", "-")
        self.panel.mode.setText(mode)
        if mode == "잡히지 않음":
            self.panel.status.setText("게임 화면이 안 잡힘")
        elif not self.ready:
            self.panel.status.setText("버퍼 시작 실패")
        else:
            self.update_status()
        self.panel.place()
        self.tray.setIcon(make_icon(self.ready))
        self.tray.setToolTip(f"게임 도서관 — {self.window['exe']} ({w}×{h})\n{CAPTURE_KEY} 캡처")
        msg = f"{CAPTURE_KEY}로 캡처합니다. 안내는 오른쪽 아래 아이콘을 누르면 다시 볼 수 있어요."
        if self.hotkey_warning:
            msg = f"단축키 {self.hotkey_warning} 등록 실패 (다른 프로그램이 사용 중). " + msg
        self.tray.showMessage("게임 도서관 준비 완료", msg, QSystemTrayIcon.Information, 4000)

    def on_failed(self, text: str) -> None:
        self.panel.status.setText("오류")
        self.tray.showMessage("게임 도서관 오류", text[:200], QSystemTrayIcon.Critical, 6000)

    def on_game_size(self, size: str) -> None:
        self.panel.game_size.setText(size.replace("x", "×") if size != "0x0" else "잡히지 않음 (창을 다시 선택)")


CREATE_NO_WINDOW = 0x08000000


def wiki_command(target: str) -> list[str]:
    if FROZEN:
        return [sys.executable, "--wiki", target]
    return [sys.executable, str(ROOT / "GameRef.py"), "--wiki", target]


def wiki_mode(args: list[str]) -> int:
    from .wikimode import wiki_mode as run
    return run(args)


def main() -> int:
    if "--wiki" in sys.argv:
        return wiki_mode(sys.argv)
    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setFont(QFont("Malgun Gothic", 9))
    if not winutil.single_instance():
        QMessageBox.information(None, "게임 도서관", "이미 실행 중입니다.\n오른쪽 아래 아이콘을 눌러 주세요.")
        return 0
    if not (ROOT / "config" / "local.json").exists():
        # 아직 설치(설정) 전: 같은 폴더의 설치 도우미를 대신 연다
        here = Path(sys.executable).resolve().parent if FROZEN else ROOT
        setup = here / "게임 도서관 설치.exe"
        if setup.exists():
            subprocess.Popen([str(setup)], cwd=str(here))
            return 0
        QMessageBox.critical(None, "게임 도서관", "아직 설정되지 않았습니다.\n'게임 도서관 설치'를 먼저 실행해 주세요.")
        return 1
    app = App(qapp)
    app.begin()
    return qapp.exec()
