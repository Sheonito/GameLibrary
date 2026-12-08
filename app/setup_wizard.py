"""게임 도서관 설치 도우미 화면: 시작 → 기록 저장 위치 → 필요한 프로그램 → 설치."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import installer as I
from . import theme as T

STEPS = ["시작", "기록 저장 위치", "필요한 프로그램", "설치"]

QSS = f"""
QWidget#root {{ background: {T.BG}; }}
#bar {{ background: {T.BRAND}; }}
QLabel {{ color: {T.TEXT}; font-size: 10pt; }}
QLabel#logo {{ color: white; font-size: 15pt; font-weight: 800; }}
QLabel#step {{ color: rgba(255,255,255,170); font-size: 9.5pt; padding: 0 6px; }}
QLabel#step[on="true"] {{ color: white; font-weight: 800; }}
QLabel#h {{ font-size: 15pt; font-weight: 800; }}
QLabel#dim {{ color: {T.DIM}; font-size: 9pt; }}
QLabel#ok {{ color: {T.BRAND}; font-weight: 700; }}
QLabel#bad {{ color: {T.DANGER}; font-weight: 700; }}
QLabel#warn {{ color: {T.STAR}; font-weight: 700; }}
QFrame#paper {{ background: {T.PAPER}; border: 1px solid {T.LINE}; }}
QFrame#notice {{ background: {T.PAPER}; border: 1px solid {T.LINE}; border-top: 5px solid {T.BRAND}; }}
QFrame#alert {{ background: #FFF8EC; border: 1px solid #F0D9A8; border-top: 5px solid {T.STAR}; }}
QFrame#row {{ border-bottom: 1px solid {T.LINE}; }}
QRadioButton {{ color: {T.TEXT}; font-size: 10pt; spacing: 8px; }}
QLineEdit {{ color: {T.TEXT}; background: {T.PAPER}; border: 1px solid {T.LINE}; border-radius: 3px; padding: 5px; }}
QPlainTextEdit {{ color: {T.TEXT}; background: {T.PAPER}; border: 1px solid {T.LINE}; font-family: Consolas;
                 font-size: 9pt; }}
{T.BUTTONS}
"""


def label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    lb.setTextFormat(Qt.RichText)
    lb.setOpenExternalLinks(True)
    return lb


def box(name: str = "notice") -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName(name)
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 10, 14, 12)
    lay.setSpacing(6)
    return f, lay


def restyle(w: QWidget, name: str) -> None:
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)


class Bg(QObject):
    """백그라운드 작업 결과를 UI 스레드로."""
    done = Signal(object, object)   # (태그, 결과)
    log = Signal(str)

    def run(self, tag, fn):
        def work():
            try:
                res = fn()
            except Exception as e:  # noqa: BLE001
                res = e
                self.log.emit(traceback.format_exc())
            self.done.emit(tag, res)
        threading.Thread(target=work, daemon=True).start()


class Wizard(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(QSS)
        self.setWindowTitle("게임 도서관 설치 도우미")
        self.resize(820, 640)

        self.pkg = I.package_root()
        self.installed = I.installed_root_of(self.pkg)
        self.old_cfg = I.read_config(self.installed) if self.installed else {}
        self.old_vault = Path(self.old_cfg["vault"]) if self.old_cfg.get("vault") else None
        self.st: dict = {}
        self.busy: set[str] = set()
        self.bg = Bg()
        self.bg.done.connect(self._bg_done)
        self.bg.log.connect(lambda t: self.log_box.appendPlainText(t) if hasattr(self, "log_box") else None)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("bar")
        bar.setFixedHeight(56)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(20, 0, 20, 0)
        bl.addWidget(label("게임 도서관 설치 도우미", "logo", False))
        bl.addStretch(1)
        self.step_labels = []
        for i, s in enumerate(STEPS):
            lb = label(f"{i + 1}. {s}", "step", False)
            self.step_labels.append(lb)
            bl.addWidget(lb)
        root.addWidget(bar)

        self.pages = QStackedWidget()
        root.addWidget(self.pages, 1)
        for build in (self._page_start, self._page_vault, self._page_programs, self._page_install):
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(26, 20, 26, 10)
            lay.setSpacing(12)
            build(lay)
            self.pages.addWidget(w)

        nav = QFrame()
        nav.setObjectName("paper")
        nl = QHBoxLayout(nav)
        nl.setContentsMargins(20, 10, 20, 10)
        self.cancel_btn = QPushButton("닫기")
        self.cancel_btn.clicked.connect(self.close)
        nl.addWidget(self.cancel_btn)
        nl.addStretch(1)
        self.back_btn = QPushButton("이전")
        self.back_btn.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.next_btn = QPushButton("다음")
        self.next_btn.setObjectName("primary")
        self.next_btn.clicked.connect(self._next)
        nl.addWidget(self.back_btn)
        nl.addWidget(self.next_btn)
        root.addWidget(nav)
        self.go(0)

    # -------------------------------------------------- 페이지 1: 시작

    def _page_start(self, lay: QVBoxLayout) -> None:
        lay.addWidget(label("게임 도서관을 이 PC에 준비합니다", "h"))
        lay.addWidget(label(
            "게임을 하면서 <b>Ctrl+Shift+C</b>로 장면을 캡처하고 의견을 남기면, 게임별 리뷰 노트와 "
            "나무위키 스타일 위키로 정리해 주는 도구입니다.<br><br>"
            "설치 도우미가 하는 일:<br>"
            "&nbsp;1. 기록을 저장할 위치를 고릅니다 (OneDrive에 두면 다른 PC와 공유)<br>"
            "&nbsp;2. 필요한 프로그램(OBS Studio, FFmpeg)을 확인하고 없으면 설치합니다<br>"
            "&nbsp;3. OBS 연결 설정, 바탕 화면·시작 메뉴 바로가기를 만듭니다"))
        f, fl = box()
        if self.installed:
            fl.addWidget(label(f"<b>이 PC에는 이미 설치되어 있어요.</b><br>{self.installed}<br>"
                               "기록 위치를 옮기거나 필요한 프로그램을 다시 확인할 수 있어요. 기존 기록은 지워지지 않습니다."))
            self.dir_edit = None
        else:
            fl.addWidget(label("<b>프로그램 설치 위치</b>"))
            row = QHBoxLayout()
            self.dir_edit = QLineEdit(str(I.default_install_dir()))
            row.addWidget(self.dir_edit, 1)
            b = QPushButton("변경")
            b.clicked.connect(self._pick_install_dir)
            row.addWidget(b)
            fl.addLayout(row)
            fl.addWidget(label("관리자 권한 없이 내 계정에만 설치됩니다.", "dim"))
        lay.addWidget(f)
        lay.addStretch(1)

    def _pick_install_dir(self):
        d = QFileDialog.getExistingDirectory(self, "설치할 폴더", self.dir_edit.text())
        if d:
            self.dir_edit.setText(str(Path(d) / I.APP_NAME) if Path(d).name != I.APP_NAME else d)

    def install_root(self) -> Path:
        return self.installed if self.installed else Path(self.dir_edit.text().strip())

    def exe_dir(self) -> Path:
        return self.pkg if self.installed else self.install_root()

    # -------------------------------------------------- 페이지 2: 기록 저장 위치

    def _page_vault(self, lay: QVBoxLayout) -> None:
        lay.addWidget(label("기록 저장 위치", "h"))
        lay.addWidget(label("캡처 이미지·영상, 리뷰 노트, 위키가 저장되는 폴더입니다. "
                            "<b>OneDrive 안에 두면</b> 다른 PC에서도 같은 기록을 이어서 쓸 수 있어요."))
        self.vault_area = QVBoxLayout()
        self.vault_area.setSpacing(8)
        lay.addLayout(self.vault_area)
        self.copy_old = QCheckBox()
        self.copy_old.setVisible(False)
        lay.addWidget(self.copy_old)
        lay.addStretch(1)

    def build_vault_options(self) -> None:
        while self.vault_area.count():
            it = self.vault_area.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.vgroup = QButtonGroup(self)
        self.vpaths: dict[int, Path | None] = {}
        drives = I.onedrive_folders()
        docs = I.documents_dir()
        f, fl = box("paper")
        fl.setSpacing(10)

        def add(text: str, path: Path | None, sub: str = "", checked: bool = False):
            rb = QRadioButton(text)
            i = len(self.vpaths)
            self.vgroup.addButton(rb, i)
            self.vpaths[i] = path
            rb.setChecked(checked)
            rb.toggled.connect(self._vault_changed)
            item = QVBoxLayout()
            item.setSpacing(1)
            item.addWidget(rb)
            if sub:
                s = label(sub, "dim")
                s.setContentsMargins(26, 0, 0, 0)
                item.addWidget(s)
            fl.addLayout(item)

        first = True
        if self.old_vault and self.old_vault.exists():
            add(f"지금 위치 그대로   {self.old_vault}", self.old_vault, checked=True)
            first = False
        for name, od in drives:
            p = od / I.VAULT_NAME
            info = I.vault_summary(p)
            sub = "추천 · 다른 PC와 자동으로 공유됩니다."
            if info["is_vault"]:
                sub = f"<b>다른 PC에서 쓰던 기록이 있어요 (게임 {info['games']}개)</b> — 이어서 씁니다."
            add(f"{name}에 저장   {p}", p, sub, checked=first)
            first = False
        in_od = any(str(docs).lower().startswith(str(od).lower()) for _, od in drives)
        add(f"이 PC의 문서 폴더   {docs / I.VAULT_NAME}", docs / I.VAULT_NAME,
            "OneDrive로 백업되는 문서 폴더입니다." if in_od else "이 PC에만 저장됩니다. 나중에 설치 도우미를 다시 실행해 OneDrive로 옮길 수 있어요.",
            checked=first)
        add("직접 고르기 (Google Drive, NAS, USB 등)", None)
        row = QHBoxLayout()
        row.setContentsMargins(26, 0, 0, 0)
        self.custom_edit = QLineEdit()
        self.custom_edit.setPlaceholderText("폴더를 고르세요")
        self.custom_edit.textChanged.connect(self._vault_changed)
        row.addWidget(self.custom_edit, 1)
        b = QPushButton("찾아보기")
        b.clicked.connect(self._pick_vault_dir)
        row.addWidget(b)
        fl.addLayout(row)

        if not drives:
            a, al = box("alert")
            al.addWidget(label("<b>이 PC에는 OneDrive가 연결되어 있지 않아요.</b>"))
            al.addWidget(label("다른 PC와 기록을 공유하려면 OneDrive에 로그인한 뒤 [다시 확인]을 누르세요. "
                               "지금은 문서 폴더에 저장해 두고, 나중에 OneDrive를 연결한 다음 설치 도우미를 다시 실행해 "
                               "옮겨도 됩니다 (기존 기록은 복사됩니다)."))
            r2 = QHBoxLayout()
            b1 = QPushButton("OneDrive 열기 / 설치")
            b1.clicked.connect(I.open_onedrive_setup)
            b2 = QPushButton("다시 확인")
            b2.clicked.connect(self.build_vault_options)
            r2.addWidget(b1)
            r2.addWidget(b2)
            r2.addStretch(1)
            al.addLayout(r2)
            self.vault_area.addWidget(a)
        else:
            r2 = QHBoxLayout()
            r2.addStretch(1)
            b2 = QPushButton("다시 확인")
            b2.clicked.connect(self.build_vault_options)
            r2.addWidget(b2)
            fl.addLayout(r2)
        self.vault_area.addWidget(f)
        self._vault_changed()

    def _pick_vault_dir(self):
        d = QFileDialog.getExistingDirectory(self, "기록을 저장할 폴더")
        if d:
            p = Path(d)
            self.custom_edit.setText(str(p if p.name == I.VAULT_NAME or I.vault_summary(p)["is_vault"] else p / I.VAULT_NAME))
            self.vgroup.button(len(self.vpaths) - 1).setChecked(True)

    def vault_path(self) -> Path | None:
        i = self.vgroup.checkedId()
        if i < 0:
            return None
        p = self.vpaths.get(i)
        if p is None:
            t = self.custom_edit.text().strip()
            return Path(t) if t else None
        return p

    def _vault_changed(self, *_):
        v = self.vault_path()
        old = self.old_vault
        show = bool(old and v and old.exists() and v.resolve() != old.resolve() and I.vault_summary(old)["games"]
                    and not I.vault_summary(v)["games"])
        self.copy_old.setVisible(show)
        if show:
            self.copy_old.setText(f"지금까지의 기록(게임 {I.vault_summary(old)['games']}개)을 새 위치로 복사 (원래 위치에도 그대로 남음)")
            self.copy_old.setChecked(True)
        self._update_nav()

    # -------------------------------------------------- 페이지 3: 필요한 프로그램

    def _page_programs(self, lay: QVBoxLayout) -> None:
        lay.addWidget(label("필요한 프로그램", "h"))
        f, fl = box("paper")
        fl.setSpacing(0)
        self.rows = {}
        for key, name, desc, need in [
            ("obs", "OBS Studio", "게임 화면과 직전 영상을 캡처합니다.", True),
            ("ffmpeg", "FFmpeg", "저장할 영상 구간을 잘라냅니다.", True),
            ("claude", "Claude Code", "캡처를 훅·핵심 재미·차별점·장점·아쉬운 점으로 자동 분류합니다. (Claude 구독 계정 필요)", False),
            ("python", "Python", "분류할 때 Claude가 스팀 게임 소개·대표 이미지를 가져오는 데 씁니다.", False),
        ]:
            row = QFrame()
            row.setObjectName("row")
            g = QGridLayout(row)
            g.setContentsMargins(4, 10, 4, 10)
            g.addWidget(label(f"<b>{name}</b> {'<span style=color:#D9534F>필수</span>' if need else '<span style=color:#888>선택</span>'}"), 0, 0)
            g.addWidget(label(desc, "dim"), 1, 0)
            st = label("확인 중…", "dim", False)
            g.addWidget(st, 0, 1, 2, 1, Qt.AlignRight | Qt.AlignVCenter)
            btn = QPushButton("설치")
            btn.setFixedWidth(120)
            btn.clicked.connect(lambda _=False, k=key: self._install(k))
            g.addWidget(btn, 0, 2, 2, 1, Qt.AlignVCenter)
            g.setColumnStretch(0, 1)
            fl.addWidget(row)
            self.rows[key] = (st, btn)
        lay.addWidget(f)
        n, nl = box()
        nl.addWidget(label("[설치]를 누르면 Windows의 winget으로 내려받아 설치하며, 각 프로그램의 사용 약관에 동의하는 것으로 "
                           "처리됩니다. 관리자 권한 확인 창이 뜨면 <b>예</b>를 눌러 주세요. 설치에는 몇 분 걸릴 수 있어요.", "dim"))
        r = QHBoxLayout()
        r.addStretch(1)
        b = QPushButton("다시 확인")
        b.clicked.connect(self.check_programs)
        r.addWidget(b)
        nl.addLayout(r)
        lay.addWidget(n)
        lay.addStretch(1)

    def check_programs(self) -> None:
        self.bg.run("status", I.status)

    def _show_status(self) -> None:
        st = self.st
        win = st.get("winget")
        for key, (lb, btn) in self.rows.items():
            found = st.get(key)
            btn.setVisible(True)
            btn.setObjectName("")
            if key in self.busy:
                lb.setText("설치 중…")
                restyle(lb, "warn")
                btn.setEnabled(False)
                continue
            btn.setEnabled(True)
            if found and key == "claude" and not st.get("claude_login"):
                lb.setText("설치됨 · 로그인 필요")
                restyle(lb, "warn")
                btn.setText("로그인")
            elif found:
                lb.setText("✔ 준비됨")
                restyle(lb, "ok")
                btn.setVisible(False)
            else:
                lb.setText("없음")
                restyle(lb, "bad" if key in ("obs", "ffmpeg") else "dim")
                btn.setText("설치" if (win or key == "claude") else "다운로드 페이지")
                if key in ("obs", "ffmpeg"):
                    btn.setObjectName("primary")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._update_nav()

    def _install(self, key: str) -> None:
        st = self.st
        if key == "claude" and st.get("claude") and not st.get("claude_login"):
            I.open_claude_login()
            QMessageBox.information(self, "Claude Code 로그인",
                                    "열린 창에서 안내에 따라 로그인해 주세요 (브라우저가 열립니다).\n"
                                    "로그인을 마치고 그 창을 닫은 뒤 [다시 확인]을 누르세요.")
            return
        if key != "claude" and not st.get("winget"):
            os.startfile(I.DOWNLOAD_PAGES[key])
            return
        self.busy.add(key)
        self._show_status()
        fn = I.install_claude if key == "claude" else (lambda: I.winget_install(key))
        self.bg.run(("install", key), fn)

    # -------------------------------------------------- 페이지 4: 설치

    def _page_install(self, lay: QVBoxLayout) -> None:
        lay.addWidget(label("설치", "h"))
        self.summary = label("")
        lay.addWidget(self.summary)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        lay.addWidget(self.log_box, 1)
        self.done_box, dl = box()
        dl.addWidget(label("<b>설치가 끝났어요!</b> 바탕 화면의 <b>게임 도서관</b>으로 실행하세요. "
                           "실행하면 캡처할 게임 창을 클릭해 시작합니다."))
        r = QHBoxLayout()
        self.run_btn = QPushButton("지금 게임 도서관 실행")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self._launch)
        r.addWidget(self.run_btn)
        r.addStretch(1)
        dl.addLayout(r)
        self.done_box.setVisible(False)
        lay.addWidget(self.done_box)

    def _fill_summary(self) -> None:
        v = self.vault_path()
        self.summary.setText(
            f"<b>프로그램</b> {self.install_root()}<br><b>기록 저장 위치</b> {v}"
            + ("<br><b>기존 기록 복사</b> 예" if self.copy_old.isVisible() and self.copy_old.isChecked() else "")
            + "<br><br>[설치]를 누르면 시작합니다. OBS가 켜져 있으면 잠시 닫습니다.")

    def _start_install(self) -> None:
        if I.obs_running():
            if QMessageBox.question(self, "OBS 닫기", "OBS 연결 설정을 바꾸려면 OBS를 잠시 닫아야 해요. 닫을까요?") != QMessageBox.Yes:
                return
        if not self.installed and I.app_running_from(self.install_root()):
            QMessageBox.warning(self, "게임 도서관 실행 중", "게임 도서관을 먼저 종료해 주세요 (오른쪽 아래 아이콘 → 종료).")
            return
        self.next_btn.setEnabled(False)
        self.back_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        root, exe_dir, vault = self.install_root(), self.exe_dir(), self.vault_path()
        old = self.old_vault if (self.copy_old.isVisible() and self.copy_old.isChecked()) else None
        st = dict(self.st)
        log = self.bg.log.emit

        def work():
            log(f"[{datetime.now():%H:%M:%S}] 설치 시작")
            I.copy_app(self.pkg, root, log)
            if old and old.exists() and old.resolve() != vault.resolve():
                vault.mkdir(parents=True, exist_ok=True)
                I.copy_vault(old, vault, log)
            I.prepare_vault(vault, I.templates_src(self.pkg), log)
            link = root / "vault"
            if link.exists() and not I.is_junction(link) and link.resolve() != vault.resolve():
                # 예전처럼 프로그램 폴더 안에 실제 기록 폴더가 있던 경우: 지우지 않고 이름만 바꿔 둔다
                backup = root / f"vault (이전 위치 {datetime.now():%Y%m%d-%H%M})"
                link.rename(backup)
                log(f"이전 기록 폴더 보관: {backup}")
            I.link_vault(root, vault, log)
            if I.obs_running():
                log("OBS 닫는 중…")
                I.close_obs()
            obs = I.setup_obs()
            log(f"OBS 연결 설정: 포트 {obs['port']}, 비밀번호 설정됨")
            I.write_config(root, st["obs"], obs, st["ffmpeg"], vault)
            log("설정 파일: config/local.json")
            I.create_shortcuts(root, exe_dir, log)
            I.build_wiki(vault)
            log("위키 대문 준비")
            log(f"[{datetime.now():%H:%M:%S}] 완료")
            return True

        self.bg.run("install_all", work)

    def _launch(self) -> None:
        exe = self.exe_dir() / I.APP_EXE
        if exe.exists():
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
        self.close()

    # -------------------------------------------------- 공통

    def _bg_done(self, tag, res) -> None:
        if tag == "status":
            if isinstance(res, dict):
                self.st = res
            self._show_status()
        elif isinstance(tag, tuple) and tag[0] == "install":
            key = tag[1]
            self.busy.discard(key)
            ok, out = res if isinstance(res, tuple) else (False, str(res))
            if not ok:
                QMessageBox.warning(self, "설치 실패", f"{key} 설치를 끝내지 못했어요.\n\n{out[-400:]}\n\n"
                                    "다운로드 페이지에서 직접 설치한 뒤 [다시 확인]을 눌러 주세요.")
                os.startfile(I.DOWNLOAD_PAGES[key])
            self.check_programs()
        elif tag == "install_all":
            self.cancel_btn.setEnabled(True)
            if res is True:
                self.summary.setText(self.summary.text().split("<br><br>")[0])
                self.done_box.setVisible(True)
                self.next_btn.setVisible(False)
                self.back_btn.setVisible(False)
            else:
                self.log_box.appendPlainText(f"\n설치 중 문제가 생겼어요: {res}")
                self.next_btn.setEnabled(True)
                self.back_btn.setEnabled(True)

    def go(self, i: int) -> None:
        i = max(0, min(i, len(STEPS) - 1))
        if i == 1 and not hasattr(self, "vgroup"):
            self.build_vault_options()
        if i == 2 and not self.st:
            self.check_programs()
        if i == 3:
            self._fill_summary()
        self.pages.setCurrentIndex(i)
        for k, lb in enumerate(self.step_labels):
            lb.setProperty("on", k == i)
            lb.style().unpolish(lb)
            lb.style().polish(lb)
        self._update_nav()

    def _update_nav(self) -> None:
        i = self.pages.currentIndex()
        self.back_btn.setEnabled(i > 0)
        self.next_btn.setText("설치" if i == 3 else "다음")
        ok = True
        if i == 0 and self.dir_edit is not None:
            ok = bool(self.dir_edit.text().strip())
        elif i == 1:
            ok = hasattr(self, "vgroup") and self.vault_path() is not None
        elif i == 2:
            ok = bool(self.st.get("obs") and self.st.get("ffmpeg")) and not self.busy
        self.next_btn.setEnabled(ok)

    def _next(self) -> None:
        i = self.pages.currentIndex()
        if i == 3:
            self._start_install()
        else:
            self.go(i + 1)


def main() -> int:
    app = QApplication(sys.argv)
    app.setFont(QFont("Malgun Gothic", 9))
    w = Wizard()
    w.show()
    return app.exec()
