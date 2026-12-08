"""창 선택 화면: 마우스가 가리키는 창에 테두리를 그리고, 왼쪽 클릭으로 선택한다."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import winutil

ACCENT = QColor("#00A495")


class _ScreenOverlay(QWidget):
    """모니터 하나를 덮는 반투명 창. 선택 중인 창만 밝게 비운다."""

    def __init__(self, picker: "WindowPicker", screen):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.picker = picker
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setCursor(Qt.CrossCursor)
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.dpr = screen.devicePixelRatio()
        self.origin = screen.geometry().topLeft()  # Qt는 모니터 원점을 물리 좌표 그대로 둔다

    def to_local(self, bounds: tuple[int, int, int, int]) -> QRectF:
        left, top, right, bottom = bounds
        ox, oy = self.origin.x(), self.origin.y()
        return QRectF((left - ox) / self.dpr, (top - oy) / self.dpr, (right - left) / self.dpr,
                      (bottom - top) / self.dpr)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        full = QPainterPath()
        full.addRect(QRectF(self.rect()))
        info = self.picker.current
        hole = self.to_local(info["bounds"]) if info else None
        if hole is not None:
            cut = QPainterPath()
            cut.addRect(hole)
            full = full.subtracted(cut)
        p.fillPath(full, QColor(0, 0, 0, 90))  # 어둡게 (완전 투명이면 클릭이 아래로 빠져서 안 됨)
        if hole is not None:
            p.fillRect(hole, QColor(0, 0, 0, 1))
            p.setPen(QPen(ACCENT, 4))
            p.drawRect(hole.adjusted(2, 2, -2, -2))
            label = f"  {info['exe'] or info['title'][:30]}  ·  {info['client_w']}×{info['client_h']}  ·  클릭해서 선택  "
            self._pill(p, label, hole.left() + 8, max(hole.top() + 8, 60))
        # 안내 문구
        hint = "  캡처할 게임 창을 클릭하세요   ·   폰 게임: P   ·   Esc / 오른쪽 클릭: 취소  "
        f = QFont(self.font())
        f.setPointSize(12)
        f.setBold(True)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(hint) + 24
        self._pill(p, hint, (self.width() - w) / 2, 18, big=True)

    def _pill(self, p: QPainter, text: str, x: float, y: float, big: bool = False) -> None:
        f = QFont(self.font())
        f.setPointSize(12 if big else 10)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        r = QRectF(x, y, fm.horizontalAdvance(text) + 24, fm.height() + (16 if big else 10))
        p.setPen(Qt.NoPen)
        p.setBrush(ACCENT if not big else QColor(20, 24, 32, 230))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(QColor("white"))
        p.drawText(r, Qt.AlignCenter, text)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.picker.current:
            self.picker.finish(self.picker.current)
        elif e.button() == Qt.RightButton:
            self.picker.finish(None)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.picker.finish(None)
        elif e.key() == Qt.Key_P:  # 안드로이드 폰 화면을 띄우고 그 창을 고른다
            self.picker.finish(None, phone=True)


class WindowPicker(QObject):
    picked = Signal(object)  # dict(winutil.window_info) 또는 None(취소)
    phone = Signal()  # P: 폰 화면 열기

    def __init__(self):
        super().__init__()
        self.current: dict | None = None
        self._hwnd = None
        self.overlays: list[_ScreenOverlay] = []
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)

    def start(self) -> None:
        self.current, self._hwnd = None, None
        self.overlays = [_ScreenOverlay(self, s) for s in QGuiApplication.screens()]
        for o in self.overlays:
            o.show()
            o.raise_()
            o.activateWindow()
        self.timer.start()

    def _tick(self) -> None:
        x, y = winutil.cursor_pos()
        hwnd = winutil.window_at(x, y)
        if hwnd != self._hwnd:
            self._hwnd = hwnd
            self.current = winutil.window_info(hwnd) if hwnd else None
            for o in self.overlays:
                o.update()

    def finish(self, info: dict | None, phone: bool = False) -> None:
        self.timer.stop()
        for o in self.overlays:
            o.close()
        self.overlays = []
        if phone:
            self.phone.emit()
            return
        if info:  # 클릭한 시점의 최신 정보
            info = winutil.window_info(info["hwnd"])
        self.picked.emit(info)
