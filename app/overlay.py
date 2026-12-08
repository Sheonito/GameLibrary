"""캡처 오버레이: 게임 창 위에 원본 크기 그대로 겹쳐 뜬다.

- 배경은 투명해서 게임이 멈추지 않고 계속 보인다 (단축키 순간의 화면은 따로 저장되어 있음).
- 찍을 때 하는 건 마크(클릭)와 의견 1~3줄뿐. 분류·영역·키워드는 저장 직후 Claude가 정한다.
- 영상은 기본으로 붙이지 않는다. Ctrl+1/2/3(또는 '영상 붙이기')을 누르면 필름스트립이 펼쳐진다.
- 키: Enter 저장, Esc 취소, Ctrl+0~3 영상, Tab 캡처한 순간 화면 ↔ 실시간, Ctrl+↑/↓ 카드 위치.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPen, QShortcut
from . import theme as T
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

ACCENT = QColor(T.BRAND)
SECTIONS = [(None, "자동"), ("훅", "훅"), ("핵심 재미", "핵심 재미"), ("차별점", "차별점"), ("장점", "장점"),
            ("아쉬운 점", "아쉬운 점")]
CLIPS = [(0, "사진만"), (5, "5초"), (10, "10초"), (30, "30초")]
CLIPS_LONG = [(0, "사진만"), (float("inf"), "전체 녹화")]

QSS = f"""
#card {{ background: rgba(255, 255, 255, 214); border: 1px solid rgba(160, 160, 160, 150);
         border-top: 4px solid {T.BRAND}; border-radius: 4px; }}
QLabel {{ color: {T.TEXT}; font-size: 10pt; background: transparent; }}
QLabel#title {{ color: {T.TEXT}; font-size: 11pt; font-weight: 800; }}
QLabel#hint {{ color: #666666; font-size: 9pt; }}
QLabel#warn {{ color: {T.DANGER}; font-size: 9pt; font-weight: 700; }}
QLabel#group {{ color: #666666; font-size: 9pt; font-weight: 600; }}
QLabel#pill {{ color: white; background: rgba(0, 164, 149, 215); border-radius: 3px; padding: 4px 12px;
              font-size: 9pt; font-weight: 600; }}
QPushButton {{ color: {T.TEXT}; background: rgba(255, 255, 255, 190); border: 1px solid rgba(160, 160, 160, 170);
              border-radius: 3px; padding: 4px 10px; font-size: 9.5pt; }}
QPushButton:hover {{ background: rgba(245, 245, 245, 235); }}
QPushButton:checked {{ background: {T.BRAND}; border-color: {T.BRAND}; color: white; font-weight: 700; }}
QPushButton#star:checked {{ background: {T.STAR}; border-color: {T.STAR}; }}
QPushButton#save {{ background: {T.BRAND}; border-color: {T.BRAND}; color: white; font-weight: 700; padding: 6px 16px; }}
QPushButton#save:hover {{ background: {T.BRAND_HOVER}; }}
QPushButton#plain {{ padding: 6px 12px; }}
QPushButton#link {{ background: transparent; border: none; color: #4f5d5a; padding: 4px 2px; font-size: 9pt; text-align: left; }}
QPushButton#link:hover {{ color: {T.BRAND}; text-decoration: underline; }}
QPlainTextEdit {{ color: {T.TEXT}; background: rgba(255, 255, 255, 225); border: 1px solid rgba(160, 160, 160, 170);
                  border-radius: 3px; padding: 6px; font-size: 11.5pt; }}
QPlainTextEdit:focus {{ border: 1px solid {T.BRAND}; }}
"""


def draw_marks(p: QPainter, rect: QRectF, marks, min_r: float = 12.0) -> None:
    """마크 ①②③ (vault.render_marks와 같은 모양·비율)."""
    r = max(min_r, rect.width() * 0.016)
    f = QFont("Malgun Gothic")
    f.setBold(True)
    f.setPixelSize(max(6, int(r * 1.15)))
    p.setFont(f)
    for n, (x, y) in enumerate(marks, start=1):
        c = QPointF(rect.x() + x * rect.width(), rect.y() + y * rect.height())
        p.setPen(QPen(QColor(0, 0, 0, 110), r * 0.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, r * 1.25, r * 1.25)
        p.setPen(QPen(QColor("white"), r * 0.22))
        p.setBrush(ACCENT)
        p.drawEllipse(c, r, r)
        p.setPen(QColor("white"))
        p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignCenter, str(n))


class Thumb(QWidget):
    """카드 안의 작은 미리보기: 실제로 저장될 화면(단축키 순간) + 마크."""

    def __init__(self, overlay: "CaptureOverlay"):
        super().__init__()
        self.ov = overlay
        self.setFixedSize(176, 99)
        self.setToolTip("저장될 화면 (단축키를 누른 순간). Tab으로 크게 보기")

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        hover = self.ov.hover_image
        img = hover if hover is not None else self.ov.image
        if img.isNull():
            return
        s = min(self.width() / img.width(), self.height() / img.height())
        w, h = img.width() * s, img.height() * s
        t = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        p.drawImage(t, img)
        p.setPen(QPen(QColor(T.LINE), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(t)
        if hover is None:
            draw_marks(p, t, self.ov.marks, min_r=4.0)


def fmt_t(sec: float) -> str:
    sec = max(0.0, sec)
    return f"{int(sec // 60)}:{sec % 60:04.1f}" if sec >= 60 else f"{sec:.1f}초"


class FilmStrip(QWidget):
    """최근 영상(또는 긴 녹화)의 필름스트립. 드래그로 저장할 구간을 고른다.

    타임라인은 0 ~ total초. replay 모드: 끝 = 단축키 누른 순간. long 모드: 0 ~ pre 는 녹화 전 여유 구간.
    - 빈 곳 드래그: 새 구간 · 구간 양 끝 드래그: 길이 조절 · 구간 안 드래그: 이동
    - 클릭: 그 지점 앞뒤 5초 · 오른쪽 클릭: 구간 없애기 (사진만)
    """
    changed = Signal()
    hovered = Signal(object)   # QImage 또는 None (마우스가 떠남)

    H = 58

    def __init__(self, mode: str = "replay"):
        super().__init__()
        self.mode = mode
        self.total = 0.0
        self.pre = 0.0
        self.frames: list[tuple[float, QImage]] = []
        self.sel: tuple[float, float] | None = None
        self.pending_last: float | None = None   # 영상이 오기 전에 고른 "마지막 N초"
        self.loading = "영상 불러오는 중…"
        self.drag: tuple[str, float, tuple[float, float] | None] | None = None
        self.hover_x: float | None = None
        self.setFixedHeight(self.H + 18)
        self.setMouseTracking(True)
        self.setCursor(Qt.IBeamCursor)
        self.setToolTip("드래그: 저장할 구간 고르기 · 양 끝 드래그: 길이 조절 · 오른쪽 클릭: 사진만")

    # ---- 데이터
    def set_frames(self, frames: list[tuple[float, str]], total: float, pre: float = 0.0) -> None:
        self.total, self.pre = max(0.1, total), pre
        self.frames = []
        for t, path in frames:
            img = QImage(path)
            if not img.isNull():
                self.frames.append((t, img))
        self.loading = "" if self.frames else "미리보기를 만들지 못했어요 (구간 선택은 됩니다)"
        if self.pending_last is not None:
            self.set_last(self.pending_last)
        self.update()

    def set_error(self, text: str) -> None:
        self.loading = text
        self.update()

    def ready(self) -> bool:
        return self.total > 0

    def set_last(self, seconds: float | None) -> None:
        """마지막 N초 (None/0 = 구간 없음)."""
        if not seconds:
            self.sel, self.pending_last = None, None
        elif seconds == float("inf"):
            self.pending_last = seconds if not self.ready() else None
            self.sel = (0.0, self.total) if self.ready() else None
        elif not self.ready():
            self.pending_last = seconds
        else:
            self.pending_last = None
            self.sel = (max(0.0, self.total - seconds), self.total)
        self.update()
        self.changed.emit()

    def frame_at(self, t: float) -> QImage | None:
        if not self.frames:
            return None
        best = min(self.frames, key=lambda fr: abs(fr[0] - t))
        return best[1]

    # ---- 좌표
    def _area(self) -> QRectF:
        return QRectF(1, 1, self.width() - 2, self.H)

    def _t(self, x: float) -> float:
        a = self._area()
        return max(0.0, min(self.total, (x - a.x()) / a.width() * self.total))

    def _x(self, t: float) -> float:
        a = self._area()
        return a.x() + t / self.total * a.width()

    def label(self, t: float) -> str:
        if self.mode == "long":
            return ("녹화 전 " + fmt_t(self.pre - t)) if t < self.pre else fmt_t(t - self.pre)
        return "지금" if self.total - t < 0.05 else "−" + fmt_t(self.total - t)

    # ---- 그리기
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        a = self._area()
        p.fillRect(a, QColor(40, 42, 46, 235))
        if not self.ready() or not self.frames:
            p.setPen(QColor(220, 220, 220))
            p.drawText(a, Qt.AlignCenter, self.loading or "")
            if not self.ready():
                return
        if self.frames:
            fw, fh = self.frames[0][1].width(), self.frames[0][1].height()
            tw = max(24.0, a.height() * fw / max(1, fh))
            n = max(1, int(a.width() // tw) + 1)
            tw = a.width() / n
            for i in range(n):
                img = self.frame_at((i + 0.5) * tw / a.width() * self.total)
                if img is None:
                    continue
                tile = QRectF(a.x() + i * tw, a.y(), tw, a.height())
                s = max(tile.width() / img.width(), tile.height() / img.height())
                src_w, src_h = tile.width() / s, tile.height() / s
                p.drawImage(tile, img, QRectF((img.width() - src_w) / 2, (img.height() - src_h) / 2, src_w, src_h))
        if self.mode == "long" and self.pre > 0:
            p.fillRect(QRectF(a.x(), a.y(), self._x(self.pre) - a.x(), a.height()), QColor(0, 0, 0, 120))
        # 고른 구간 밖은 어둡게
        if self.sel:
            x0, x1 = self._x(self.sel[0]), self._x(self.sel[1])
            p.fillRect(QRectF(a.x(), a.y(), x0 - a.x(), a.height()), QColor(0, 0, 0, 150))
            p.fillRect(QRectF(x1, a.y(), a.right() - x1, a.height()), QColor(0, 0, 0, 150))
            p.setPen(QPen(ACCENT, 3))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(x0, a.y() + 1.5, max(2.0, x1 - x0), a.height() - 3))
            p.setBrush(ACCENT)
            p.setPen(Qt.NoPen)
            for x in (x0, x1):
                p.drawRoundedRect(QRectF(x - 4, a.y() + a.height() / 2 - 12, 8, 24), 2, 2)
        else:
            p.fillRect(a, QColor(0, 0, 0, 70))
        # 아래 시간 표시
        f = QFont("Malgun Gothic")
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(T.TEXT))
        y = a.bottom() + 2
        p.drawText(QRectF(a.x(), y, 200, 15), Qt.AlignLeft, self.label(0))
        p.drawText(QRectF(a.right() - 200, y, 200, 15), Qt.AlignRight, self.label(self.total))
        if self.sel:
            txt = f"{self.label(self.sel[0])} ~ {self.label(self.sel[1])}  ·  {fmt_t(self.sel[1] - self.sel[0])}"
            p.setPen(QColor(T.BRAND))
            p.drawText(QRectF(a.x(), y, a.width(), 15), Qt.AlignCenter, txt)
        if self.mode == "replay":
            p.setPen(QPen(QColor(T.DANGER), 2))
            p.drawLine(QPointF(a.right() - 1, a.y()), QPointF(a.right() - 1, a.bottom()))
        if self.hover_x is not None:
            p.setPen(QPen(QColor(255, 255, 255, 220), 1))
            p.drawLine(QPointF(self.hover_x, a.y()), QPointF(self.hover_x, a.bottom()))

    # ---- 마우스
    def _hit(self, x: float) -> str:
        if not self.sel:
            return "new"
        x0, x1 = self._x(self.sel[0]), self._x(self.sel[1])
        if abs(x - x0) <= 7:
            return "start"
        if abs(x - x1) <= 7:
            return "end"
        if x0 < x < x1:
            return "move"
        return "new"

    def mousePressEvent(self, e):
        if not self.ready():
            return
        x = e.position().x()
        if e.button() == Qt.RightButton:
            self.set_last(None)
            return
        if e.button() != Qt.LeftButton:
            return
        kind = self._hit(x)
        self.drag = (kind, self._t(x), self.sel, x)

    def mouseMoveEvent(self, e):
        x = e.position().x()
        self.hover_x = x if self.ready() else None
        if self.ready():
            self.hovered.emit(self.frame_at(self._t(x)))
            self.setCursor(Qt.SizeHorCursor if self._hit(x) in ("start", "end") else
                           Qt.OpenHandCursor if self._hit(x) == "move" else Qt.IBeamCursor)
        if self.drag and abs(x - self.drag[3]) >= 3:
            kind, t0, old, _ = self.drag
            t = self._t(x)
            if kind == "new":
                self.sel = (min(t0, t), max(t0, t))
            elif kind == "start" and old:
                self.sel = (min(t, old[1] - 0.2), old[1])
            elif kind == "end" and old:
                self.sel = (old[0], max(t, old[0] + 0.2))
            elif kind == "move" and old:
                d = max(-old[0], min(self.total - old[1], t - t0))
                self.sel = (old[0] + d, old[1] + d)
            self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, e):
        if not self.drag:
            return
        kind, t0, _, x0 = self.drag
        self.drag = None
        if abs(e.position().x() - x0) < 3 and kind == "new":  # 클릭: 그 지점 앞뒤 5초
            self.sel = (max(0.0, t0 - 5), min(self.total, t0 + 5))
        elif self.sel and self.sel[1] - self.sel[0] < 0.5:
            c = sum(self.sel) / 2
            self.sel = (max(0.0, c - 0.25), min(self.total, c + 0.25))
        self.changed.emit()
        self.update()

    def leaveEvent(self, _):
        self.hover_x = None
        self.hovered.emit(None)
        self.update()


class CommentEdit(QPlainTextEdit):
    submit = Signal()
    toggle_view = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not (e.modifiers() & Qt.ShiftModifier):
            self.submit.emit()
            return
        if e.key() == Qt.Key_Tab:
            self.toggle_view.emit()
            return
        super().keyPressEvent(e)


def chip(text: str, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setCheckable(True)
    b.setFocusPolicy(Qt.NoFocus)
    if tip:
        b.setToolTip(tip)
    return b


class CaptureOverlay(QWidget):
    saved = Signal(dict)     # {marks, comment, section, star, clip_seconds}
    cancelled = Signal()

    def __init__(self, geometry: QRect, image: QImage, game: str, marks: list[tuple[float, float]],
                 mode: str = "replay", subtitle: str = "", editor: bool = False):
        """geometry: 게임 창 안쪽 영역 (Qt 논리 좌표). 오버레이가 정확히 그 위에 겹친다.
        mode: replay (Ctrl+Shift+C, 직전 영상) / long (긴 녹화를 끝냈을 때)
        editor: 전체화면에서 카드 없이 저장한 캡처를 나중에 마무리하는 창 (게임 위가 아니라 화면 가운데)"""
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(QSS)
        self.setGeometry(geometry)
        self.setCursor(Qt.CrossCursor)
        self.image = image
        self.hover_image: QImage | None = None
        self.marks = marks
        self.mode = mode
        self.editor = editor
        self.frozen = editor     # True: 단축키 순간의 화면을 크게 보여줌
        self.card_top = True     # 게임 UI(체력·스킬바·대사창)가 주로 아래에 있어서 카드는 위에
        self._esc_armed = False

        self.pill = QLabel(self)
        self.pill.setObjectName("pill")
        self._update_pill()

        self.card = QFrame(self)
        self.card.setObjectName("card")
        self.card.setCursor(Qt.ArrowCursor)
        outer = QVBoxLayout(self.card)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)
        cl = QHBoxLayout()
        cl.setSpacing(12)
        outer.addLayout(cl)
        self.thumb = Thumb(self)
        cl.addWidget(self.thumb, 0, Qt.AlignTop)
        right = QVBoxLayout()
        right.setSpacing(7)
        cl.addLayout(right, 1)

        head = QHBoxLayout()
        title = QLabel(f"{game}" + (f"  ·  {subtitle}" if subtitle else ""))
        title.setObjectName("title")
        head.addWidget(title)
        head.addStretch(1)
        self.move_btn = QPushButton("카드 아래로 ▼")
        self.move_btn.setObjectName("plain")
        self.move_btn.setFocusPolicy(Qt.NoFocus)
        self.move_btn.setToolTip("카드가 가리는 곳에 마크를 찍을 때")
        self.move_btn.clicked.connect(lambda: self.set_card_top(not self.card_top))
        head.addWidget(self.move_btn)
        right.addLayout(head)

        self.edit = CommentEdit()
        self.edit.setPlaceholderText("무엇이 좋았는지, 아쉬웠는지 1~3줄 (분류는 Claude가 해요)")
        self.edit.setFixedHeight(64)
        self.edit.submit.connect(self._save)
        self.edit.toggle_view.connect(self.toggle_view)
        right.addWidget(self.edit)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.clips = CLIPS_LONG if mode == "long" else CLIPS
        self.clip_btn = QPushButton("")
        self.clip_btn.setObjectName("link")
        self.clip_btn.setFocusPolicy(Qt.NoFocus)
        self.clip_btn.setCursor(Qt.PointingHandCursor)
        self.clip_btn.clicked.connect(self._toggle_clip)
        row.addWidget(self.clip_btn)
        row.addStretch(1)
        self.msg = QLabel("")  # Esc를 한 번 눌렀을 때의 확인 문구 자리
        self.msg.setObjectName("hint")
        row.addWidget(self.msg)
        cancel = QPushButton("나중에" if editor else "취소")
        cancel.setObjectName("plain")
        cancel.setFocusPolicy(Qt.NoFocus)
        cancel.setToolTip("Esc")
        cancel.clicked.connect(self.cancelled.emit)
        save = QPushButton("저장")
        save.setObjectName("save")
        save.setFocusPolicy(Qt.NoFocus)
        save.setToolTip("Enter")
        save.clicked.connect(self._save)
        row.addWidget(cancel)
        row.addWidget(save)
        right.addLayout(row)

        self.strip = FilmStrip(mode)
        self.strip.changed.connect(self._sync_chips)
        self.strip.hovered.connect(self._on_hover)
        outer.addWidget(self.strip)
        # 직전 영상(replay)은 영상을 고를 때만 필름스트립을 보인다. 긴 녹화·마무리 창은 구간 고르기가 일이라 처음부터 보인다.
        self.strip_always = mode == "long" or editor
        self.strip.setVisible(self.strip_always)
        self.pick_clip(1 if mode == "long" else 0)

        for i in range(len(self.clips)):
            QShortcut(QKeySequence(f"Ctrl+{i}"), self, activated=lambda i=i: self.pick_clip(i))
        QShortcut(QKeySequence("Ctrl+Up"), self, activated=lambda: self.set_card_top(True))
        QShortcut(QKeySequence("Ctrl+Down"), self, activated=lambda: self.set_card_top(False))
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self._esc)
        self._layout()

    # -------------------------------------------------- 배치

    def _layout(self) -> None:
        W, H = self.width(), self.height()
        cw = min(W - 24, 980)
        self.card.setFixedWidth(cw)
        self.card.adjustSize()
        ch = self.card.sizeHint().height()
        x = (W - cw) // 2
        self.card.setGeometry(x, 12 if self.card_top else H - ch - 12, cw, ch)
        self.pill.adjustSize()
        py = H - self.pill.height() - 10 if self.card_top else 10
        self.pill.move((W - self.pill.width()) // 2, py)

    def resizeEvent(self, _):
        self._layout()

    def set_card_top(self, top: bool) -> None:
        self.card_top = top
        self.move_btn.setText("카드 아래로 ▼" if top else "카드 위로 ▲")
        self._layout()

    def _update_pill(self) -> None:
        if self.editor:
            self.pill.setText("● 전체화면에서 찍은 장면   ·   클릭: 마크   ·   오른쪽 클릭: 지우기")
        elif self.frozen:
            self.pill.setText("● 캡처한 순간의 화면")
        else:
            self.pill.setText("● 캡처 중 (게임은 계속 진행)   ·   클릭: 마크   ·   오른쪽 클릭: 지우기")
        self.pill.adjustSize()

    def toggle_view(self) -> None:
        if self.editor:
            return
        self.frozen = not self.frozen
        self._update_pill()
        self._layout()
        self.update()

    # -------------------------------------------------- 그리기 / 마우스

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        if self.frozen and not self.image.isNull():
            p.drawImage(r, self.image)
        else:
            p.fillRect(r, QColor(0, 0, 0, 1))  # 완전 투명이면 클릭이 게임으로 빠져나가므로 알파 1
        p.setPen(QPen(ACCENT, 3))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r.adjusted(1.5, 1.5, -1.5, -1.5))
        draw_marks(p, r, self.marks)

    def mousePressEvent(self, e):
        pos = e.position()
        x, y = pos.x() / max(1, self.width()), pos.y() / max(1, self.height())
        if e.button() == Qt.LeftButton:
            self.marks.append((x, y))
        elif e.button() == Qt.RightButton and self.marks:
            W, H = self.width(), self.height()
            i = min(range(len(self.marks)),
                    key=lambda k: ((self.marks[k][0] - x) * W) ** 2 + ((self.marks[k][1] - y) * H) ** 2)
            self.marks.pop(i)
        self.update()
        self.thumb.update()
        self.edit.setFocus()

    # -------------------------------------------------- 외부

    def show_and_focus(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.edit.setFocus()
        from . import winutil
        winutil.set_ime_hangul(int(self.winId()))  # 게임이 영문으로 바꿔 둔 입력기를 한글로

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.thumb.update()
        if self.frozen:
            self.update()

    def _esc(self) -> None:
        if self.editor:  # 지워지는 것 없음 (나중에 다시 열 수 있음)
            self.cancelled.emit()
            return
        if (self.edit.toPlainText().strip() or self.mode == "long") and not self._esc_armed:
            self._esc_armed = True
            self.msg.setObjectName("warn")
            self.msg.setText("녹화가 지워져요. Esc 한 번 더 = 취소" if self.mode == "long" else
                             "의견이 있어요. Esc 한 번 더 = 취소")
            self.msg.style().unpolish(self.msg)
            self.msg.style().polish(self.msg)
            return
        self.cancelled.emit()

    # -------------------------------------------------- 영상 구간

    def pick_clip(self, i: int) -> None:
        self.strip.set_last(self.clips[i][0])
        if self.clips[i][0] and not self.strip.isVisible():
            self.strip.setVisible(True)
            self._layout()
        elif not self.clips[i][0] and self.strip.isVisible() and not self.strip_always:
            self.strip.setVisible(False)
            self._layout()
        self._sync_chips()

    def _toggle_clip(self) -> None:
        has = bool(self.clip_choice())
        self.pick_clip(0 if has else (1 if self.mode == "long" else 2))

    def _sync_chips(self) -> None:
        st = self.strip
        if st.sel is None and st.pending_last is None:
            on = 0
        elif st.pending_last is not None:
            on = next((i for i, (v, _) in enumerate(self.clips) if v == st.pending_last), -1)
        else:
            s, e = st.sel
            on = -1
            for i, (v, _) in enumerate(self.clips):
                if v == float("inf") and s <= 0.05 and e >= st.total - 0.05:
                    on = i
                elif v and v != float("inf") and e >= st.total - 0.05 and abs((e - s) - min(v, st.total)) < 0.05:
                    on = i
        if on == 0:
            text = ("영상 없음 · Ctrl+1 = 전체 녹화" if self.mode == "long" else
                    "영상 없음 · 영상 붙이기 (Ctrl+1/2/3 = 5/10/30초)")
        elif on < 0:
            text = "영상: 직접 고른 구간 · 사진만 (Ctrl+0)"
        else:
            text = f"영상: {self.clips[on][1]} · 필름스트립을 끌어 구간 조정 · 사진만 (Ctrl+0)"
        self.clip_btn.setText(text)

    def _on_hover(self, img) -> None:
        self.hover_image = img
        self.thumb.update()

    def set_strip(self, frames: list, total: float, pre: float = 0.0) -> None:
        self.strip.set_frames(frames, total, pre)
        self._sync_chips()

    def strip_failed(self, text: str) -> None:
        self.strip.set_error(text)

    def clip_choice(self) -> dict:
        """저장할 영상: {"start", "end"} (타임라인 초) / {"last": N} (영상이 아직 안 왔을 때) / {} 사진만"""
        st = self.strip
        if st.sel:
            return {"start": round(st.sel[0], 3), "end": round(st.sel[1], 3)}
        if st.pending_last:
            return {"last": st.pending_last}
        return {}

    def _save(self) -> None:
        clip = self.clip_choice()
        self.saved.emit({
            "marks": list(self.marks),
            "comment": self.edit.toPlainText().strip(),
            "section": None,  # 분류는 저장 직후 Claude가 (의견을 보고)
            "star": False,  # 배울점(★)은 따로 표시하지 않기로 함 (예전 캡처의 값은 그대로 둔다)
            "clip": clip,
            "clip_seconds": (clip["end"] - clip["start"]) if "end" in clip else clip.get("last", 0),
        })
