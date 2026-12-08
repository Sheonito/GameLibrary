"""안드로이드 폰 화면을 PC 창으로 띄운다 (scrcpy, 프로그램 폴더의 scrcpy/).

게임은 폰에서 돌아가고 PC에는 그 화면이 창으로 뜬다. GameRef는 그 창을 일반 게임 창처럼 캡처한다.
어떤 게임인지는 adb로 폰에서 지금 켜진 앱의 패키지 이름(예: com.nexon.maplem)을 읽어 구분한다.

연결은 USB가 우선이고, 케이블이 없으면 무선 디버깅(안드로이드 11+, 같은 Wi-Fi)으로 붙는다.
처음 한 번만 페어링 코드로 페어링하면(app/wireless.py), 다음부터는 mDNS로 폰을 찾아 자동으로 연결한다.
"""

from __future__ import annotations

import re
import secrets
import subprocess
import time
from pathlib import Path

NO_WINDOW = 0x08000000  # 검은 콘솔 창 없이
WINDOW_TITLE = "폰 화면"
KEY_PREFIX = "android:"  # games.json 등에서 실행 파일 경로 대신 쓰는 키: android:<패키지>
SETTING = "phone_wireless"  # config/settings.json: 마지막으로 무선 연결에 성공한 주소 (ip:port)

# 폰으로 직접 플레이하는 걸 기본으로: 폰 화면은 켜 둔 채, 연결 중에는 잠들지 않게, 캡처용으로 화질은 넉넉히
SCRCPY_ARGS = ["--stay-awake", f"--window-title={WINDOW_TITLE}", "--disable-screensaver"]
USB_ARGS = ["--video-bit-rate=16M"]
WIRELESS_ARGS = ["--video-bit-rate=8M", "--max-size=1600"]  # Wi-Fi는 대역폭이 들쭉날쭉: 끊기지 않게 조금 낮춘다

ADDR_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}:\d{1,5}$")
MDNS_CONNECT = "_adb-tls-connect._tcp"
MDNS_PAIRING = "_adb-tls-pairing._tcp"

# 게임이 아닌 앱 (홈 화면, 설정, 시스템 화면 등): 이게 앞에 있으면 게임을 바꾸지 않는다
SYSTEM_PREFIXES = ("android", "com.android.", "com.google.android.", "com.sec.android.", "com.samsung.",
                   "com.lge.", "com.miui.", "com.xiaomi.", "com.oneplus.", "com.coloros.", "com.oppo.", "com.vivo.",
                   "com.huawei.", "com.motorola.", "com.nothing.", "com.kakao.talk", "com.nhn.android.search")


def folder(root: Path) -> Path:
    return root / "scrcpy"


def available(root: Path) -> bool:
    return (folder(root) / "scrcpy.exe").exists() and (folder(root) / "adb.exe").exists()


def is_phone_window(info: dict | None) -> bool:
    return bool(info) and (info.get("exe") or "").lower() == "scrcpy.exe"


def package_of(key: str) -> str | None:
    if key and key.startswith(KEY_PREFIX):
        return key[len(KEY_PREFIX):] or None
    return None


def log_path(root: Path) -> Path:
    return root / "data" / "scrcpy.log"


def is_wireless(serial: str) -> bool:
    """무선 기기: ip:port, 또는 adb가 mDNS로 스스로 붙인 'adb-<기기>-<id>._adb-tls-connect._tcp'."""
    return bool(ADDR_RE.match(serial)) or MDNS_CONNECT in serial


def clean_addr(text: str) -> str:
    """사람이 적은 주소 정리: 공백 제거, 전각 콜론 → ':'."""
    return re.sub(r"\s+", "", (text or "")).replace("：", ":")


def scrcpy_args(serial: str) -> list[str]:
    return ["-s", serial, *SCRCPY_ARGS, *(WIRELESS_ARGS if is_wireless(serial) else USB_ARGS)]


def start(root: Path, serial: str) -> subprocess.Popen:
    """폰 화면 창을 띄운다 (바로 반환). serial: USB 기기 번호 또는 무선 ip:port. 출력은 data/scrcpy.log."""
    log = log_path(root)
    log.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log, "w", encoding="utf-8", errors="replace")
    return subprocess.Popen([str(folder(root) / "scrcpy.exe"), *scrcpy_args(serial)], cwd=str(folder(root)),
                            stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def adb(root: Path, *args: str, timeout: float = 8) -> str:
    r = subprocess.run([str(folder(root) / "adb.exe"), *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, creationflags=NO_WINDOW, cwd=str(folder(root)))
    return (r.stdout or "") + (r.stderr or "")


def devices(root: Path) -> list[tuple[str, str]]:
    """[(serial, state)] — state: device / unauthorized / offline …"""
    out, started = [], False
    for line in adb(root, "devices").splitlines():  # 처음 실행이면 "* daemon started…" 같은 줄이 먼저 나온다
        if line.startswith("List of devices"):
            started = True
            continue
        parts = line.split()
        if started and len(parts) >= 2 and not line.startswith("*"):
            out.append((parts[0], parts[1]))
    return out


def run(root: Path, *args: str, timeout: float = 8) -> str:
    """adb를 실행하되, 응답이 없으면 예외 대신 'timeout'을 돌려준다 (무선 연결은 오래 걸릴 수 있음)."""
    try:
        return adb(root, *args, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timeout"


# ---------------------------------------------------------------- 무선 (안드로이드 11+ 무선 디버깅)

def mdns_services(root: Path) -> list[tuple[str, str, str]]:
    """adb가 같은 Wi-Fi에서 찾은 폰들: [(이름, 종류, ip:port)] — 종류: _adb-tls-connect._tcp / _adb-tls-pairing._tcp"""
    out = []
    for line in run(root, "mdns", "services").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1].startswith("_adb") and ADDR_RE.match(parts[2]):
            out.append((parts[0], parts[1].rstrip("."), parts[2]))
    return out


def connect_addrs(root: Path, prefer_ip: str | None = None) -> list[str]:
    """mDNS로 찾은 '연결용' 주소들. prefer_ip가 있으면 그 IP를 앞에."""
    addrs = [a for _, kind, a in mdns_services(root) if kind == MDNS_CONNECT]
    addrs = list(dict.fromkeys(addrs))
    return sorted(addrs, key=lambda a: a.split(":")[0] != prefer_ip) if prefer_ip else addrs


def address_of(root: Path, serial: str) -> str | None:
    """기억해 둘 ip:port. adb가 mDNS 이름으로 붙인 기기면 mDNS 목록에서 주소를 찾는다."""
    if ADDR_RE.match(serial):
        return serial
    name = serial.split("." + MDNS_CONNECT)[0]
    for n, kind, a in mdns_services(root):
        if n == name and kind == MDNS_CONNECT:
            return a
    return None


def pair(root: Path, addr: str, code: str) -> tuple[bool, str]:
    """adb pair <ip:port> <6자리 코드>. (성공 여부, adb 출력)"""
    out = run(root, "pair", addr, code, timeout=20)
    return "Successfully paired" in out, out


def state_of(root: Path, serial: str) -> str | None:
    return dict(devices(root)).get(serial)


def connect(root: Path, addr: str, wait: float = 4) -> tuple[bool, str]:
    """adb connect 후 실제로 'device' 상태가 될 때까지 잠깐 기다린다. (성공 여부, adb 출력)"""
    out = run(root, "connect", addr, timeout=10)
    low = out.lower()
    if "connected to" not in low or "failed" in low or "cannot" in low:
        return False, out
    t = time.monotonic()
    while True:  # 붙은 직후엔 잠깐 offline/authorizing일 수 있다
        st = state_of(root, addr)
        if st == "device":
            return True, out
        if time.monotonic() - t > wait:
            run(root, "disconnect", addr)  # 반쯤 붙은 채로 남겨 두지 않는다
            return False, out + f"\nstate: {st}"
        time.sleep(0.5)


def find_wireless(root: Path, last: str | None = None, devs: list[tuple[str, str]] | None = None,
                  mdns_wait: float = 3) -> str | None:
    """케이블 없이 붙일 폰을 찾는다: 이미 무선으로 붙어 있으면 그것, 아니면 mDNS로 찾은 주소 → 마지막 주소 순으로 연결."""
    devs = devices(root) if devs is None else devs
    on = [s for s, st in devs if is_wireless(s) and st == "device"]
    if on:
        return last if last in on else on[0]
    for s, st in devs:  # 끊긴 채 남은 무선 기기는 정리 (다시 붙일 때 방해됨)
        if is_wireless(s) and ADDR_RE.match(s):
            run(root, "disconnect", s)
    prefer = last.split(":")[0] if last else None
    t = time.monotonic()
    addrs = connect_addrs(root, prefer)
    while not addrs and time.monotonic() - t < mdns_wait:  # adb가 막 켜졌으면 mDNS가 폰을 찾는 데 몇 초 걸린다
        time.sleep(1)
        addrs = connect_addrs(root, prefer)
        on = [s for s, st in devices(root) if is_wireless(s) and st == "device"]  # adb가 스스로 붙이기도 한다
        if on:
            return on[0]
    if last and ADDR_RE.match(last) and last not in addrs:
        addrs.append(last)  # 포트는 무선 디버깅을 켤 때마다 바뀌므로 마지막 주소는 맨 뒤에
    for a in addrs:
        if connect(root, a)[0]:
            return a
    return None


def pair_and_connect(root: Path, pair_addr: str, code: str, connect_addr: str = "",
                     mdns_wait: float = 8) -> dict:
    """무선 연결 창의 [연결]. 결과: {"serial"} / {"fail": (제목, 설명)} / {"need_addr": True} (mDNS로 못 찾음)."""
    pair_addr, connect_addr, code = clean_addr(pair_addr), clean_addr(connect_addr), (code or "").strip()
    if pair_addr:
        ok, out = pair(root, pair_addr, code)
        if not ok:
            return {"fail": pair_error(out)}
    if connect_addr:
        ok, out = connect(root, connect_addr)
        return {"serial": connect_addr} if ok else {"fail": connect_error(out)}
    return connect_after_pair(root, pair_addr.split(":")[0] if pair_addr else None, mdns_wait)


def qr_pairing() -> tuple[str, str, str]:
    """QR 페어링용 (이름, 비밀번호, QR 내용). 폰 '무선 디버깅 → QR 코드로 기기 페어링'으로 찍는다."""
    name = "gameref-" + secrets.token_hex(3)
    pw = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10))
    return name, pw, f"WIFI:T:ADB;S:{name};P:{pw};;"


def qr_pair_and_connect(root: Path, name: str, pw: str, stop=lambda: False, timeout: float = 300,
                        mdns_wait: float = 8) -> dict:
    """QR을 찍은 폰이 같은 Wi-Fi에 '페어링 대기'로 나타날 때까지 기다렸다가 페어링 → 연결.
    결과: pair_and_connect와 같음, 또는 {"stopped": True} (창을 닫음)."""
    t = time.monotonic()
    while not stop():
        addr = next((a for n, kind, a in mdns_services(root) if n == name and kind == MDNS_PAIRING), None)
        if addr:
            ok, out = pair(root, addr, pw)
            if not ok:
                return {"fail": pair_error(out)}
            res = connect_after_pair(root, addr.split(":")[0], mdns_wait)
            res["paired"] = True
            return res
        if time.monotonic() - t > timeout:
            return {"fail": ("QR 페어링 시간이 지났어요",
                             "폰과 PC가 같은 Wi-Fi인지 확인하고, 폰에서 QR을 다시 찍어 주세요.\n"
                             "계속 안 되면 아래 '페어링 코드로 연결'을 써 보세요.")}
        time.sleep(1)
    return {"stopped": True}


def connect_after_pair(root: Path, ip: str | None, mdns_wait: float = 8) -> dict:
    """페어링 직후: adb가 스스로 붙었거나 mDNS로 연결 주소가 나타나면 연결. 못 찾으면 {"need_addr": True}."""
    t = time.monotonic()
    while True:  # 페어링 직후 폰이 '연결용' 주소를 알리기까지 몇 초 걸린다
        on = [s for s, st in devices(root) if is_wireless(s) and st == "device"]
        if on:  # adb가 페어링한 폰에 스스로 붙었다
            return {"serial": on[0]}
        for a in connect_addrs(root, ip):
            if (not ip or a.startswith(ip + ":")) and connect(root, a)[0]:
                return {"serial": a}
        if time.monotonic() - t > mdns_wait:
            return {"need_addr": True}
        time.sleep(1)


def instance_of(root: Path, serial: str) -> str | None:
    """mDNS 이름 (adb-<기기>-<id>): 주소가 바뀌어도 같은 폰인지 알아보는 데 쓴다."""
    if MDNS_CONNECT in serial:
        return serial.split("." + MDNS_CONNECT)[0]
    return next((n for n, kind, a in mdns_services(root) if kind == MDNS_CONNECT and a == serial), None)


def remember_info(root: Path, serial: str) -> dict:
    """무선 연결에 성공한 폰을 기억할 값: {"addr": ip:port, "name": mDNS 이름} (모르는 값은 None)."""
    return {"addr": address_of(root, serial), "name": instance_of(root, serial)}


def watch_once(root: Path, last: str | None, name: str | None) -> str | None:
    """자동 감지 (몇 초마다): 전에 페어링한 폰이 같은 Wi-Fi에 무선 디버깅을 켜고 나타났으면 연결하고 serial을 준다.
    USB가 꽂혀 있으면 아무것도 안 한다 (USB는 전처럼 '폰 화면 열기'를 눌러서만; 충전하려고 꽂았을 수도 있음).
    낯선 폰(이름·IP가 다름)에는 붙지 않는다. 마지막 주소로 무작정 붙어 보지도 않는다(느림)."""
    devs = devices(root)
    if any(not is_wireless(s) for s, _ in devs):
        return None
    ok = [s for s, st in devs if st == "device"]
    if any(is_wireless(s) for s in ok):
        return next(s for s in ok if is_wireless(s))
    last_ip = last.split(":")[0] if last else None
    for n, kind, a in mdns_services(root):
        if kind == MDNS_CONNECT and (n == name or a.split(":")[0] == last_ip) and connect(root, a)[0]:
            return a
    return None


def pick(root: Path, last: str | None = None) -> dict:
    """'폰 화면 열기'에서 쓸 기기. USB가 있으면 USB, 없으면 무선 자동 연결.
    결과: {"serial", "wireless"} 또는 {"fail": (제목, 설명)}."""
    devs = devices(root)
    usb = [(s, st) for s, st in devs if not is_wireless(s)]
    if usb:
        ok = [s for s, st in usb if st == "device"]
        if len(usb) == 1 and ok:
            return {"serial": ok[0], "wireless": False}
        return {"fail": diagnose(root, devs=devs)}  # 여러 대 / 허용 대기 / 불안정
    serial = find_wireless(root, last, devs)
    if serial:
        return {"serial": serial, "wireless": True}
    return {"fail": diagnose(root, devs=devs, tried_wireless=bool(last))}


# ---------------------------------------------------------------- 안내 문구

USB_HOWTO = ("1. 폰을 USB 케이블로 PC에 연결하세요. (충전 전용 케이블이면 안 돼요)\n"
             "2. 폰에서 USB 디버깅을 켜세요.\n"
             "    · 설정 → 휴대전화 정보 → 소프트웨어 정보 → '빌드 번호'를 7번 누르기\n"
             "    · 설정 → 개발자 옵션 → 'USB 디버깅' 켜기\n"
             "3. 폰에 'USB 디버깅을 허용하시겠습니까?'가 뜨면\n"
             "    '이 컴퓨터에서 항상 허용'을 체크하고 [허용]\n\n"
             "그다음 [다시 시도]를 눌러 주세요.")
WIRELESS_HINT = "\n\n케이블 없이 쓰려면 [무선으로 연결]을 누르세요. (안드로이드 11 이상, 폰과 PC가 같은 Wi-Fi)"
WIFI_CHECKS = ("· 폰과 PC가 같은 Wi-Fi(같은 공유기)에 연결되어 있나요?\n"
               "· 폰의 '무선 디버깅'이 켜져 있나요? (설정 → 개발자 옵션 → 무선 디버깅)\n"
               "    Wi-Fi가 바뀌거나 폰을 껐다 켜면 저절로 꺼질 수 있어요.\n"
               "· 폰 화면을 켜고 잠금을 풀어 두세요.")


def pair_error(out: str) -> tuple[str, str]:
    """adb pair 실패 → (제목, 쉬운 설명)."""
    low = out.lower()
    if "wrong password" in low or "connection was dropped" in low:
        return ("페어링 코드가 맞지 않아요",
                "폰의 페어링 창에 보이는 6자리 코드를 다시 확인해 주세요.\n"
                "페어링 창을 닫았다면 '페어링 코드로 기기 페어링'을 다시 눌러 새 코드를 받으세요.\n"
                "(창을 닫으면 코드와 포트가 바뀌어요)")
    if any(k in low for k in ("unable to start", "protocol fault", "refused", "cannot connect", "failed to connect",
                              "timeout", "unreachable", "no route", "10060", "10061")):
        return ("폰을 찾지 못했어요",
                "· 폰과 PC가 같은 Wi-Fi(같은 공유기)에 연결되어 있는지 확인하세요.\n"
                "· 페어링 창이 열려 있는 동안 [연결]을 눌러야 해요. 창이 닫혔다면 다시 여세요.\n"
                "· IP 주소와 포트를 다시 확인하세요. 페어링 창에 보이는 주소예요.\n"
                "    (무선 디버깅 화면 맨 위의 주소와는 포트가 달라요)")
    return "페어링하지 못했어요", "페어링 창을 다시 열고 새 코드로 시도해 주세요.\n\n" + out.strip()[-300:]


def connect_error(out: str) -> tuple[str, str]:
    """adb connect 실패 → (제목, 쉬운 설명)."""
    low = out.lower()
    if "authenticate" in low or "unauthorized" in low:
        return ("먼저 페어링이 필요해요",
                "이 PC와 아직 페어링하지 않은 폰이에요.\n"
                "폰에서 '페어링 코드로 기기 페어링'을 누르고, 위의 페어링 칸을 채워 주세요.")
    return ("폰에 연결하지 못했어요",
            "· 무선 디버깅 화면 맨 위의 'IP 주소 및 포트'를 적었는지 확인하세요.\n"
            "    (페어링 창의 주소와는 포트가 달라요)\n" + WIFI_CHECKS)


def diagnose(root: Path, serial: str | None = None, devs: list[tuple[str, str]] | None = None,
             tried_wireless: bool = False) -> tuple[str, str]:
    """폰 화면이 안 떴을 때 (제목, 쉬운 설명). serial: 띄우려던 기기 (무선이면 무선 기준으로 설명)."""
    try:
        devs = devices(root) if devs is None else devs
    except Exception as e:  # adb 자체가 안 될 때
        return "폰 연결 도구를 실행하지 못했어요", f"{type(e).__name__}: {e}"
    if serial and is_wireless(serial):
        st = dict(devs).get(serial)
        if st != "device":
            return ("무선 연결이 끊겼어요",
                    WIFI_CHECKS + "\n· 공유기와 너무 멀거나 Wi-Fi가 약하면 끊길 수 있어요.\n\n"
                    "그다음 [다시 시도]를 눌러 주세요. 계속 끊기면 USB 케이블로 연결해 보세요.")
        return "폰 화면을 띄우지 못했어요", "폰 잠금을 풀고 [다시 시도]를 눌러 주세요.\n\n" + log_tail(root)
    usb = [d for d in devs if not is_wireless(d[0])]  # 무선 기기는 위에서 따로
    states = {s for _, s in usb}
    if not usb:
        if tried_wireless:
            return ("무선으로 연결하지 못했어요",
                    "전에 무선으로 연결했던 폰을 찾지 못했어요.\n\n" + WIFI_CHECKS + "\n\n"
                    "그다음 [다시 시도]를 눌러 주세요.\n"
                    "그래도 안 되면 [무선으로 연결]에서 다시 페어링하거나, USB 케이블로 연결하세요.")
        return "폰이 연결되지 않았어요", USB_HOWTO + WIRELESS_HINT
    if len(usb) > 1:
        return "폰이 여러 대 연결되어 있어요", "하나만 남기고 USB를 빼 주세요. 그다음 [다시 시도]를 눌러 주세요."
    if "unauthorized" in states:
        return ("폰에서 허용을 눌러 주세요",
                "폰 화면에 'USB 디버깅을 허용하시겠습니까?'가 떠 있어요.\n"
                "'이 컴퓨터에서 항상 허용'을 체크하고 [허용]을 누른 뒤 [다시 시도]를 눌러 주세요.\n\n"
                "창이 안 보이면 USB를 뺐다가 다시 꽂아 보세요.")
    if "offline" in states:
        return "폰 연결이 불안정해요", "USB를 뺐다가 다시 꽂고 [다시 시도]를 눌러 주세요."
    return "폰 화면을 띄우지 못했어요", "폰 잠금을 풀고 [다시 시도]를 눌러 주세요.\n\n" + log_tail(root)


def log_tail(root: Path) -> str:
    try:
        lines = [x for x in log_path(root).read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
        return "\n".join(lines[-4:])
    except OSError:
        return ""


def foreground_package(root: Path, serial: str | None = None) -> str | None:
    """폰에서 지금 앞에 떠 있는 앱의 패키지 이름. 알 수 없으면 None. serial: USB 기기 번호 또는 무선 ip:port."""
    target = ["-s", serial] if serial else []
    for cmd in ("dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity|ResumedActivity'",
                "dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'"):
        try:
            out = adb(root, *target, "shell", cmd, timeout=6)
        except (OSError, subprocess.SubprocessError):  # 폰이 빠졌거나 adb가 응답 없음: 다음에 다시
            return None
        m = re.search(r"u\d+ ([A-Za-z][\w.]*)/", out)
        if m:
            return m.group(1)
    return None


def is_system(package: str) -> bool:
    p = package.lower()
    return "launcher" in p or p.startswith(SYSTEM_PREFIXES) or p in ("android",)
