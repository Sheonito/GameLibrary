"""무선으로 폰 연결 (안드로이드 11+ 무선 디버깅): 처음 한 번 페어링하는 창.

기본은 QR: 창에 뜬 QR을 폰의 '무선 디버깅 → QR 코드로 기기 페어링'으로 찍으면 끝 (입력할 것 없음).
QR이 안 되면 '페어링 코드로 기기 페어링'의 IP 주소·포트와 6자리 코드를 적는다.
페어링 → mDNS로 폰의 연결 주소 찾기 → adb connect. mDNS로 못 찾으면 무선 디버깅 화면의 주소를 물어본다.
한 번 페어링하면 다음부터는 자동으로 연결된다 (phone.pick, phone.watch_once).
"""

from __future__ import annotations

import re
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout)

from . import phone, qr
from . import theme as T

QSS = f"""
QDialog {{ background: {T.PAPER}; }}
#head {{ background: {T.BRAND}; }}
QLabel {{ color: {T.TEXT}; font-size: 10pt; }}
QLabel#title {{ color: white; font-size: 12pt; font-weight: 800; }}
QLabel#sub {{ color: rgba(255, 255, 255, 220); font-size: 9pt; }}
QLabel#step {{ color: white; background: {T.BRAND}; border-radius: 10px; font-weight: 800; font-size: 9pt;
              min-width: 20px; max-width: 20px; min-height: 20px; max-height: 20px; }}
QLabel#dim {{ color: {T.DIM}; font-size: 9pt; }}
QLabel#field {{ font-weight: 700; }}
QLabel#status {{ color: {T.BRAND}; font-weight: 700; }}
QLabel#error {{ color: {T.DANGER}; }}
QLabel#qr {{ background: white; border: 1px solid {T.LINE}; }}
QFrame#box {{ background: {T.SOFT}; border: 1px solid {T.LINE}; border-radius: 4px; }}
QFrame#line {{ background: {T.LINE}; max-height: 1px; min-height: 1px; }}
QLineEdit {{ color: {T.TEXT}; background: {T.PAPER}; border: 1px solid {T.LINE}; border-radius: 4px; padding: 5px 8px;
            font-size: 11pt; font-family: Consolas, 'Malgun Gothic'; }}
QLineEdit:focus {{ border: 1px solid {T.BRAND}; }}
QLineEdit:disabled {{ color: #AAAAAA; background: {T.SOFT}; }}
{T.BUTTONS}
QPushButton#link {{ color: {T.LINK}; background: transparent; border: none; padding: 2px 0; text-align: left; }}
QPushButton#link:hover {{ text-decoration: underline; background: transparent; }}
"""

QR_STEPS = [
    "폰과 PC를 <b>같은 Wi-Fi</b>(같은 공유기)에 연결하세요.",
    "폰 <b>설정 → 개발자 옵션 → 무선 디버깅</b>을 켜세요.<br>"
    "<span style='color:#888'>개발자 옵션이 없으면: 설정 → 휴대전화 정보 → 소프트웨어 정보 → '빌드 번호' 7번 누르기</span>",
    "<b>무선 디버깅</b>을 눌러 들어가서 <b>'QR 코드로 기기 페어링'</b>을 누르고, 왼쪽 QR을 찍으세요.",
]
CODE_STEPS = ("무선 디버깅 화면에서 <b>'페어링 코드로 기기 페어링'</b>을 누르고, "
              "폰에 뜬 창의 <b>IP 주소 및 포트</b>와 <b>6자리 코드</b>를 적은 뒤 [연결]을 누르세요.")
WAITING = "폰에서 QR을 찍기를 기다리는 중…"


def qr_pixmap(text: str, px: int = 6) -> QPixmap:
    m = qr.encode(text)
    n, quiet = len(m), 4
    size = (n + quiet * 2) * px
    pm = QPixmap(size, size)
    pm.fill(Qt.white)
    p = QPainter(pm)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("black"))
    for y, row in enumerate(m):
        for x, dark in enumerate(row):
            if dark:
                p.drawRect((x + quiet) * px, (y + quiet) * px, px, px)
    p.end()
    return pm


class _Bg(QObject):
    done = Signal(object)


def _run_bg(fn, done) -> _Bg:
    bg = _Bg()
    bg.done.connect(done)

    def work():
        try:
            res = fn()
        except Exception as e:  # adb 실행 자체가 안 될 때
            res = {"fail": ("폰 연결 도구를 실행하지 못했어요", f"{type(e).__name__}: {e}")}
        bg.done.emit(res)
    threading.Thread(target=work, daemon=True).start()
    return bg


class WirelessDialog(QDialog):
    """성공하면 self.serial (ip:port 등)을 채우고 accept()."""

    def __init__(self, root: Path, start_qr: bool = True):
        super().__init__(None, Qt.WindowStaysOnTopHint)
        self.root = root
        self.serial: str | None = None
        self.busy = False      # 코드 페어링/연결 중
        self.paired = False
        self.closed = False
        self.qr_gen = 0        # QR을 새로 만들 때마다 +1 (옛 QR 기다림의 결과는 버린다)
        self._keep: list[_Bg] = []
        self.setWindowTitle("게임 도서관 — 무선으로 폰 연결")
        self.setStyleSheet(QSS)
        self.setMinimumWidth(560)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QFrame()
        head.setObjectName("head")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(18, 12, 18, 12)
        hl.setSpacing(2)
        t = QLabel("무선으로 폰 연결")
        t.setObjectName("title")
        s = QLabel("USB 케이블 없이 Wi-Fi로 폰 화면을 띄워요. 처음 한 번만 하면 다음부터는 자동으로 연결돼요.")
        s.setObjectName("sub")
        s.setWordWrap(True)
        hl.addWidget(t)
        hl.addWidget(s)
        outer.addWidget(head)

        body = QVBoxLayout()
        body.setContentsMargins(18, 14, 18, 14)
        body.setSpacing(10)
        outer.addLayout(body)

        # ---- QR (기본)
        top = QHBoxLayout()
        top.setSpacing(16)
        self.qr_label = QLabel()
        self.qr_label.setObjectName("qr")
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setFixedSize(206, 206)
        top.addWidget(self.qr_label, 0, Qt.AlignTop)
        right = QVBoxLayout()
        right.setSpacing(8)
        steps = QGridLayout()
        steps.setHorizontalSpacing(10)
        steps.setVerticalSpacing(8)
        for i, text in enumerate(QR_STEPS):
            n = QLabel(str(i + 1))
            n.setObjectName("step")
            n.setAlignment(Qt.AlignCenter)
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lbl.setTextFormat(Qt.RichText)
            steps.addWidget(n, i, 0, Qt.AlignTop)
            steps.addWidget(lbl, i, 1)
        steps.setColumnStretch(1, 1)
        right.addLayout(steps)
        self.qr_status = QLabel(WAITING)
        self.qr_status.setObjectName("status")
        self.qr_status.setWordWrap(True)
        right.addWidget(self.qr_status)
        right.addStretch(1)
        top.addLayout(right, 1)
        body.addLayout(top)
        note = QLabel("안드로이드 11 이상에서 돼요. Windows가 'adb'의 네트워크 액세스를 물으면 [허용]을 눌러 주세요.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        body.addWidget(note)

        line = QFrame()
        line.setObjectName("line")
        body.addWidget(line)
        self.toggle = QPushButton("QR이 안 되면: 페어링 코드로 연결 ▸")
        self.toggle.setObjectName("link")
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.clicked.connect(lambda: self.show_code(not self.box.isVisible()))
        body.addWidget(self.toggle, 0, Qt.AlignLeft)

        # ---- 페어링 코드 (예비)
        self.box = QFrame()
        self.box.setObjectName("box")
        g = QGridLayout(self.box)
        g.setContentsMargins(14, 12, 14, 12)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(6)
        how = QLabel(CODE_STEPS)
        how.setWordWrap(True)
        how.setTextFormat(Qt.RichText)
        g.addWidget(how, 0, 0, 1, 2)
        self.pair_addr = QLineEdit()
        self.pair_addr.setPlaceholderText("예: 192.168.0.12:37123")
        self.code = QLineEdit()
        self.code.setPlaceholderText("예: 482913")
        self.code.setMaxLength(6)
        self.code.setFixedWidth(120)
        g.addWidget(self._field("IP 주소 및 포트"), 1, 0)
        g.addWidget(self._field("6자리 코드"), 1, 1)
        g.addWidget(self.pair_addr, 2, 0)
        g.addWidget(self.code, 2, 1)
        # mDNS로 연결 주소를 못 찾았을 때만 보인다
        self.conn_label = self._field("무선 디버깅 화면의 IP 주소 및 포트")
        self.conn_addr = QLineEdit()
        self.conn_addr.setPlaceholderText("예: 192.168.0.12:41235")
        self.conn_hint = self._dim("페어링 창을 닫고 '무선 디버깅' 화면 맨 위에 보이는 'IP 주소 및 포트'를 적어 주세요. "
                                   "(페어링 창과 포트가 달라요)")
        g.addWidget(self.conn_label, 3, 0, 1, 2)
        g.addWidget(self.conn_addr, 4, 0, 1, 2)
        g.addWidget(self.conn_hint, 5, 0, 1, 2)
        g.setColumnStretch(0, 1)
        body.addWidget(self.box)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.status)

        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton("연결")
        self.ok_btn.setObjectName("primary")
        self.ok_btn.clicked.connect(self.go)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.ok_btn)
        body.addLayout(row)

        self.show_conn(False)
        self.show_code(False)
        self.new_qr(start_qr)

    # ---------------------------------------------------------------- 화면

    @staticmethod
    def _field(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("field")
        return lbl

    @staticmethod
    def _dim(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("dim")
        lbl.setWordWrap(True)
        return lbl

    def show_code(self, on: bool) -> None:
        self.box.setVisible(on)
        self.ok_btn.setVisible(on)
        self.ok_btn.setDefault(on)
        self.toggle.setText("QR이 안 되면: 페어링 코드로 연결 " + ("▾" if on else "▸"))
        if on:
            (self.conn_addr if self.paired else self.pair_addr).setFocus()
        self.relayout()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        QTimer.singleShot(0, self.relayout)  # 화면에 뜬 뒤 실제 글자 너비로 다시 맞춤

    def show_conn(self, on: bool) -> None:
        for w in (self.conn_label, self.conn_addr, self.conn_hint):
            w.setVisible(on)
        self.relayout()

    def relayout(self) -> None:
        """칸을 보이거나 숨긴 뒤 창 크기 맞추기. 줄바꿈 글자는 너비가 정해진 다음에야 높이가 맞으므로 한 번 더."""
        self.layout().activate()
        self.adjustSize()
        QTimer.singleShot(0, self.adjustSize)

    def say(self, text: str, error: bool = False) -> None:
        self.status.setObjectName("error" if error else "status")
        self.status.setStyleSheet("")  # objectName이 바뀌었으니 스타일 다시 적용
        self.status.setText(text)
        self.relayout()

    def fail(self, title: str, text: str) -> None:
        self.say(f"<b>{title}</b><br>" + text.replace("\n", "<br>"), error=True)

    # ---------------------------------------------------------------- QR

    def new_qr(self, start: bool = True) -> None:
        """새 QR을 만들고, 폰이 찍을 때까지 백그라운드에서 기다린다."""
        self.qr_gen += 1
        gen = self.qr_gen
        name, pw, text = phone.qr_pairing()
        self.qr_text = text
        self.qr_label.setPixmap(qr_pixmap(text))
        self.qr_status.setText(WAITING)
        if start:
            stop = lambda: self.closed or self.serial is not None or gen != self.qr_gen  # noqa: E731
            self._keep.append(_run_bg(lambda: phone.qr_pair_and_connect(self.root, name, pw, stop),
                                      lambda res: self.on_qr(gen, res)))

    def on_qr(self, gen: int, res: dict) -> None:
        if gen != self.qr_gen or self.closed or self.serial or res.get("stopped"):
            return
        if res.get("serial") or res.get("need_addr"):
            return self.on_done(res)
        self.fail(*res.get("fail", ("연결하지 못했어요", "")))
        self.new_qr()  # 새 QR로 다시 기다린다
        self.qr_status.setText("새 QR을 만들었어요. 폰에서 다시 찍어 주세요.")

    # ---------------------------------------------------------------- 페어링 코드

    def go(self) -> None:
        if self.busy:
            return
        pair_addr = phone.clean_addr(self.pair_addr.text())
        code = self.code.text().strip()
        conn = phone.clean_addr(self.conn_addr.text()) if self.conn_addr.isVisible() else ""
        if conn and not phone.ADDR_RE.match(conn):
            return self.fail("주소 모양이 달라요", "숫자.숫자.숫자.숫자:포트 모양으로 적어 주세요. 예: 192.168.0.12:41235")
        if self.paired and conn:
            pair_addr, code = "", ""  # 페어링은 이미 끝남 (코드는 한 번 쓰면 끝)
        elif self.paired:
            return self.fail("연결 주소를 적어 주세요", "무선 디버깅 화면 맨 위의 'IP 주소 및 포트'예요.")
        if pair_addr or not conn:
            if not phone.ADDR_RE.match(pair_addr):
                return self.fail("IP 주소 및 포트를 확인해 주세요",
                                 "페어링 창에 보이는 값을 그대로 적어 주세요. 예: 192.168.0.12:37123")
            if not re.fullmatch(r"\d{6}", code):
                return self.fail("6자리 코드를 확인해 주세요", "페어링 창에 보이는 숫자 6개를 적어 주세요.")
        self.set_busy(True)
        self.say("페어링하는 중…" if pair_addr else "연결하는 중…")

        def work():
            res = phone.pair_and_connect(self.root, pair_addr, code, conn)
            res["paired"] = bool(pair_addr) and "fail" not in res
            return res
        self._keep.append(_run_bg(work, self.on_code_done))

    def on_code_done(self, res: dict) -> None:
        self.set_busy(False)
        self.on_done(res)

    def set_busy(self, on: bool) -> None:
        self.busy = on
        self.ok_btn.setEnabled(not on)
        for w in (self.pair_addr, self.code, self.conn_addr):
            w.setEnabled(not on and not (self.paired and w is not self.conn_addr))

    # ---------------------------------------------------------------- 결과

    def on_done(self, res: dict) -> None:
        if self.serial or self.closed:
            return
        if res.get("paired"):
            self.paired = True
            self.qr_gen += 1  # 페어링 끝: QR 기다림은 그만
            self.qr_status.setText("페어링 완료!")
            self.pair_addr.setEnabled(False)
            self.code.setEnabled(False)
        if res.get("serial"):
            self.serial = res["serial"]
            self.say("연결됐어요! 폰 화면을 띄울게요.")
            return self.accept()
        if res.get("need_addr"):
            self.show_conn(True)
            self.show_code(True)
            self.say("페어링은 됐어요. 폰을 자동으로 찾지 못해서 연결 주소가 한 번 더 필요해요.<br>"
                     "아래 칸을 채우고 [연결]을 눌러 주세요.")
            self.conn_addr.setFocus()
            return
        self.fail(*res.get("fail", ("연결하지 못했어요", "")))

    def done(self, r: int) -> None:  # accept/reject 모두: 백그라운드 QR 기다림을 멈춘다
        if self.busy and r == QDialog.Rejected:
            return  # 코드로 연결하는 중엔 닫지 않는다 (잠깐이면 끝남)
        self.closed = True
        super().done(r)
