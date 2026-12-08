"""게임 식별: 실행 파일 → 스팀 앱 ID / 게임 이름. 처음 한 번 확인하고 config/games.json에 기억한다."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from tools import fetch_game_info as fgi

NOT_ON_STEAM = "스팀에 없음 — 입력한 이름 그대로 사용"

# 한 프로그램 안에서 여러 게임이 돌아가는 실행 파일 (에뮬레이터·MSW·브라우저).
# 실행 파일만으로는 게임을 구분할 수 없으니, 창을 고를 때마다 어떤 게임인지 확인한다.
MULTI_HOSTS = {
    "hd-player", "bluestacks", "dnplayer", "ldplayer", "mumuplayer", "nemuplayer", "mumunxmain", "nox", "noxplayer",
    "memu", "gameloop", "androidemulator", "androidemulatoren", "aow_exe",  # 안드로이드 에뮬레이터
    "msw", "maplestoryworlds",  # 메이플스토리 월드
    "chrome", "msedge", "firefox", "whale", "opera", "brave", "vivaldi",  # 브라우저 게임
}


def is_multi_host(window: dict | None) -> bool:
    if not window or window.get("phone"):
        return False
    stem = Path(window.get("exe", "")).stem.lower()
    return stem in MULTI_HOSTS or stem.startswith(("mumu", "ldplayer", "nox"))


class GameMap:
    def __init__(self, root: Path):
        self.file = root / "config" / "games.json"
        try:
            self.data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.data = {}

    def get(self, exe_path: str) -> dict | None:
        return self.data.get(exe_path.lower())

    def put(self, exe_path: str, name: str, appid: int | None, title: str = "") -> None:
        key = exe_path.lower()
        old = self.data.get(key) or {}
        entry = {"name": name, "appid": appid}
        # 여러 게임을 띄우는 프로그램: 고른 적 있는 게임 목록과 창 제목별 마지막 게임도 기억
        hist = [h for h in old.get("history", [{"name": old["name"], "appid": old.get("appid")}] if old.get("name") else [])
                if h.get("name") != name]
        entry["history"] = ([{"name": name, "appid": appid}] + hist)[:20]
        titles = dict(old.get("titles", {}))
        if title.strip():
            titles[title.strip()] = {"name": name, "appid": appid}
        if titles:
            entry["titles"] = titles
        self.data[key] = entry
        self.file.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    def host_choices(self, window: dict) -> tuple[list[dict], str]:
        """여러 게임 프로그램용: (예전에 고른 게임들, 기본으로 골라 둘 이름)"""
        e = self.get(window.get("exe_path", "")) or {}
        hist = e.get("history") or ([{"name": e["name"], "appid": e.get("appid")}] if e.get("name") else [])
        by_title = (e.get("titles") or {}).get((window.get("title") or "").strip())
        default = (by_title or (hist[0] if hist else {})).get("name", "")
        return hist, default


def identify(window: dict) -> dict:
    """네트워크를 쓰므로 작업 스레드에서 호출한다.
    반환: {"exact": {"name", "appid"} | None, "candidates": [{"name", "appid"}], "guess": 기본 이름}"""
    key = window.get("exe_path", "")
    if key.startswith("android:"):  # 폰 화면: 패키지 이름으로 Google Play에서 이름을 찾는다
        package = key[len("android:"):]
        out = {"exact": None, "candidates": [], "guess": package.split(".")[-1], "android": True}
        try:
            out["exact"] = {"name": fgi.play_info(package)["name"], "appid": None}
        except Exception as e:  # 상점에 없는 앱(테스트 빌드 등)·오프라인: 이름을 묻는다
            out["error"] = str(e)
        return out
    guess = window.get("title") or Path(window.get("exe", "")).stem
    out = {"exact": None, "candidates": [], "guess": guess}
    try:
        appid = fgi.appid_from_exe(window["exe_path"]) if window.get("exe_path") else None
        if appid:
            name = fgi.fetch_details(appid).get("name") or guess
            out["exact"] = {"name": name, "appid": appid}
            return out
        seen = set()
        for term in [window.get("title", ""), Path(window.get("exe", "")).stem]:
            if not term.strip():
                continue
            for c in fgi.search_store(term):
                if c["appid"] not in seen:
                    seen.add(c["appid"])
                    out["candidates"].append({"name": c["name"], "appid": c["appid"]})
    except Exception as e:  # 오프라인 등: 이름만 확인받는다
        out["error"] = str(e)
    return out


def fetch_store(game_dir: Path, appid: int) -> dict | None:
    """store.json / cover.jpg 저장 (이미 있으면 읽기만). 작업 스레드에서 호출."""
    sj = game_dir / "store.json"
    if sj.exists():
        try:
            return json.loads(sj.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    info = fgi.build_info(appid)
    fgi.save(info, game_dir)
    return info


def fetch_play(game_dir: Path, package: str) -> dict | None:
    """안드로이드 게임: Google Play 정보로 store.json / cover.jpg (이미 있으면 읽기만). 작업 스레드에서 호출."""
    sj = game_dir / "store.json"
    if sj.exists():
        try:
            return json.loads(sj.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    info = fgi.play_info(package)
    fgi.save(info, game_dir)
    return info


class GameDialog(QDialog):
    """스팀 후보 중에서 고르거나 이름을 직접 입력한다."""

    def __init__(self, window: dict, result: dict):
        super().__init__(None, Qt.WindowStaysOnTopHint)
        self.setWindowTitle("게임 도서관 — 어떤 게임인가요?")
        self.candidates = result["candidates"]
        lay = QVBoxLayout(self)
        if result.get("host"):
            title = (window.get("title") or "").strip()
            lay.addWidget(QLabel(f"<b>{window.get('exe', '')}</b>{f' ({title})' if title else ''}는 여러 게임을 띄우는 프로그램이에요.<br>"
                                 "지금 하는 게임을 고르거나 새 이름을 적어 주세요.<br>"
                                 "<span style='color:#888'>에뮬레이터·메이플스토리 월드·브라우저는 창을 고를 때마다 확인해요. "
                                 "게임을 바꾸면 패널의 [바꾸기]를 눌러도 돼요.</span>"))
        elif result.get("android"):
            package = window.get("exe_path", "")[len("android:"):]
            lay.addWidget(QLabel(f"폰에서 <b>{package}</b> 앱이 켜져 있어요. 게임 이름을 적어 주세요.<br>"
                                 "<span style='color:#888'>Google Play에 없는 앱(테스트 빌드 등)이라 이름을 못 찾았어요. "
                                 "리뷰 노트 이름에 쓰이고, 다음부터는 묻지 않아요.</span>"))
        else:
            lay.addWidget(QLabel(f"<b>{window['exe']}</b> 창을 선택했어요. 게임 이름을 확인해 주세요.<br>"
                                 "<span style='color:#888'>리뷰 노트 이름과 스팀 정보(대표 이미지, 소개)에 쓰입니다. "
                                 "다음부터는 묻지 않아요.</span>"))
        self.box = QComboBox()
        self.box.setEditable(True)
        self.box.setMinimumWidth(380)
        for c in self.candidates:
            self.box.addItem(f"{c['name']}  (스팀)" if c.get("appid") else c["name"], c)
        if not result.get("android") and not result.get("host"):
            self.box.addItem(NOT_ON_STEAM, None)
        if result.get("host"):
            names = [c["name"] for c in self.candidates]
            if result["guess"] in names:
                self.box.setCurrentIndex(names.index(result["guess"]))
            else:
                self.box.setEditText(result["guess"])
            self.box.lineEdit().selectAll()
        elif not self.candidates:
            self.box.setCurrentIndex(0)
            self.box.setEditText(result["guess"])
        lay.addWidget(self.box)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("확인")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        lay.addLayout(row)
        self.guess = result["guess"]

    def choice(self) -> dict:
        """{"name", "appid"}"""
        text = self.box.currentText().strip()
        idx = self.box.currentIndex()
        data = self.box.itemData(idx) if idx >= 0 and self.box.itemText(idx) == text else None
        if data:
            return {"name": data["name"], "appid": data.get("appid")}
        if text == NOT_ON_STEAM or not text:
            text = self.guess
        text = text.replace("  (스팀)", "").strip()
        for c in self.candidates:  # 목록에 있는 이름을 그대로 쳤으면 그 게임(스팀 ID 포함)
            if c["name"] == text:
                return {"name": c["name"], "appid": c.get("appid")}
        return {"name": text, "appid": None}
