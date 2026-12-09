"""설치 도우미의 실제 작업 (화면 없음): 프로그램 찾기·설치, OBS 연결 설정, 볼트 준비, 설정 파일, 바로가기."""

from __future__ import annotations

import ctypes
import glob
import json
import os
import secrets
import shutil
import string
import subprocess
import sys
import time
import winreg
from pathlib import Path

NO_WINDOW = 0x08000000
APP_NAME = "GameRef"  # 설치 폴더 이름 (예전 설치와 같은 곳을 쓰려고 유지)
DISPLAY_NAME = "게임 도서관"
APP_EXE = "게임 도서관.exe"
WIKI_LNK = "게임 도서관 위키"
WIKI_DESC = "캡처 없이 위키(갤러리·보드 뷰·그래프)만 열기"
SETUP_EXE = "게임 도서관 설치.exe"
OLD_EXES = ["GameRef.exe", "GameRef 설치.exe"]  # 이름 바꾸기 전 실행 파일
VAULT_NAME = "GameRef Vault"

WINGET_IDS = {"obs": "OBSProject.OBSStudio", "ffmpeg": "Gyan.FFmpeg", "python": "Python.Python.3.13",
              "ytdlp": "yt-dlp.yt-dlp"}  # yt-dlp: 리뷰 그림용 유튜브 영상 장면 (선택, 위키의 [설치]로)
DOWNLOAD_PAGES = {
    "obs": "https://obsproject.com/download",
    "ffmpeg": "https://www.gyan.dev/ffmpeg/builds/",
    "python": "https://www.python.org/downloads/",
    "claude": "https://docs.anthropic.com/en/docs/claude-code/setup",
    "onedrive": "https://www.microsoft.com/microsoft-365/onedrive/download",
}


# ---------------------------------------------------------------- 경로

def known_folder(csidl: int) -> Path:
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return Path(buf.value)


def documents_dir() -> Path:
    return known_folder(5)          # CSIDL_PERSONAL (OneDrive로 옮겨져 있으면 그 경로)


def desktop_dir() -> Path:
    return known_folder(16)         # CSIDL_DESKTOPDIRECTORY


def programs_dir() -> Path:
    return known_folder(2)          # CSIDL_PROGRAMS (시작 메뉴)


def default_install_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / APP_NAME


def package_root() -> Path:
    """설치 파일들이 있는 폴더 (압축을 푼 곳). 개발 중에는 프로젝트 폴더."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def templates_src(pkg: Path) -> Path | None:
    for p in (pkg / "templates" / "_templates", pkg / "vault" / "_templates"):
        if p.is_dir():
            return p
    return None


def installed_root_of(pkg: Path) -> Path | None:
    """이미 설치된 곳에서 실행 중이면 그 루트 (config/local.json이 있는 폴더)."""
    for d in [pkg, *pkg.parents][:3]:
        if (d / "config" / "local.json").exists():
            return d
    return None


def read_config(root: Path) -> dict:
    try:
        return json.loads((root / "config" / "local.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- OneDrive

def onedrive_folders() -> list[tuple[str, Path]]:
    """연결된 OneDrive 폴더들 [(이름, 경로)]. 없으면 빈 목록."""
    found: list[tuple[str, Path]] = []
    seen = set()

    def add(label: str, path: str | None):
        if path and Path(path).is_dir():
            key = os.path.normcase(os.path.abspath(path))
            if key not in seen:
                seen.add(key)
                found.append((label, Path(path)))

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\OneDrive\Accounts") as acc:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(acc, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(acc, name) as k:
                        folder = winreg.QueryValueEx(k, "UserFolder")[0]
                        try:
                            disp = winreg.QueryValueEx(k, "DisplayName")[0]
                        except OSError:
                            disp = ""
                        label = "OneDrive (개인)" if name.lower() == "personal" else f"OneDrive ({disp or '회사/학교'})"
                        add(label, folder)
                except OSError:
                    pass
    except OSError:
        pass
    add("OneDrive (개인)", os.environ.get("OneDriveConsumer"))
    add("OneDrive (회사/학교)", os.environ.get("OneDriveCommercial"))
    add("OneDrive", os.environ.get("OneDrive"))
    return found


def onedrive_exe() -> Path | None:
    for p in [Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "OneDrive" / "OneDrive.exe",
              Path(os.environ.get("ProgramFiles", "")) / "Microsoft OneDrive" / "OneDrive.exe",
              Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft OneDrive" / "OneDrive.exe"]:
        if p.exists():
            return p
    return None


def open_onedrive_setup() -> None:
    exe = onedrive_exe()
    if exe:
        subprocess.Popen([str(exe)])
    else:
        os.startfile(DOWNLOAD_PAGES["onedrive"])


def vault_summary(path: Path) -> dict:
    """이미 게임 도서관(GameRef) 기록이 있는 폴더인지."""
    games = path / "Games"
    n = len([d for d in games.iterdir() if d.is_dir() and not d.name.startswith("_")]) if games.is_dir() else 0
    return {"exists": path.is_dir(), "is_vault": (path / "_templates").is_dir() or games.is_dir(), "games": n}


# ---------------------------------------------------------------- 프로그램 찾기

def _reg_default(root, key: str) -> str | None:
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
                return winreg.QueryValueEx(k, "")[0]
        except OSError:
            continue
    return None


def find_obs() -> Path | None:
    cands = []
    d = _reg_default(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\OBS Studio")
    if d:
        cands.append(Path(d) / "bin" / "64bit" / "obs64.exe")
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles(x86)")):
        if base:
            cands.append(Path(base) / "obs-studio" / "bin" / "64bit" / "obs64.exe")
    return next((c for c in cands if c.exists()), None)


def find_ffmpeg() -> Path | None:
    la = os.environ.get("LOCALAPPDATA", "")
    pats = [os.path.join(la, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin", "ffmpeg.exe"),
            r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"]
    for pat in pats:
        hits = sorted(glob.glob(pat), reverse=True)
        for h in hits:
            if Path(h).with_name("ffprobe.exe").exists():
                return Path(h)
    w = shutil.which("ffmpeg")
    if w and Path(w).with_name("ffprobe.exe").exists():
        return Path(w)
    link = Path(la) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
    return link if link.exists() and link.with_name("ffprobe.exe").exists() else None


def find_claude() -> Path | None:
    w = shutil.which("claude")
    if w:
        return Path(w)
    for p in [Path.home() / ".local" / "bin" / "claude.exe", Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd"]:
        if p.exists():
            return p
    return None


def claude_logged_in() -> bool:
    return (Path.home() / ".claude" / ".credentials.json").exists()


def find_python() -> Path | None:
    w = shutil.which("python")
    if not w or "WindowsApps" in w:  # 스토어 바로가기(설치 안 됨)는 제외
        return None
    try:
        r = subprocess.run([w, "--version"], capture_output=True, timeout=10, creationflags=NO_WINDOW)
        return Path(w) if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def has_winget() -> bool:
    return shutil.which("winget") is not None


def refresh_path() -> None:
    """설치 직후 새로 생긴 PATH를 이 프로세스에도 반영한다 (레지스트리에서 다시 읽기)."""
    parts = []
    for root, key in [(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")]:
        try:
            with winreg.OpenKey(root, key) as k:
                parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
        except OSError:
            pass
    if parts:
        os.environ["PATH"] = ";".join(parts + [os.environ.get("PATH", "")])


def status() -> dict:
    return {"obs": find_obs(), "ffmpeg": find_ffmpeg(), "claude": find_claude(), "claude_login": claude_logged_in(),
            "python": find_python(), "winget": has_winget()}


# ---------------------------------------------------------------- 설치

def winget_install(key: str) -> tuple[bool, str]:
    """winget으로 설치. 사용자가 [설치]를 눌렀을 때만 호출한다 (패키지 약관 동의 포함)."""
    if not has_winget():
        return False, "winget이 없어 자동 설치를 할 수 없습니다."
    args = ["winget", "install", "--id", WINGET_IDS[key], "-e", "--source", "winget", "--silent",
            "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    refresh_path()
    out = (r.stdout or "") + (r.stderr or "")
    ok = r.returncode == 0 or "already installed" in out.lower() or "이미 설치" in out
    return ok, out[-600:]


def install_claude() -> tuple[bool, str]:
    """Anthropic 공식 설치 스크립트 (Windows)."""
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
           "irm https://claude.ai/install.ps1 | iex"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    refresh_path()
    return find_claude() is not None, ((r.stdout or "") + (r.stderr or ""))[-600:]


def open_claude_login() -> None:
    """Claude Code를 터미널로 열어 처음 로그인을 하게 한다 (브라우저가 열림)."""
    exe = find_claude()
    if not exe:
        return
    wt = shutil.which("wt")
    if wt:
        subprocess.Popen([wt, str(exe)])
    else:
        subprocess.Popen([str(exe)], creationflags=subprocess.CREATE_NEW_CONSOLE)


# ---------------------------------------------------------------- OBS 설정

def obs_running() -> bool:
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"], capture_output=True, text=True,
                       creationflags=NO_WINDOW, errors="replace")
    return "obs64.exe" in r.stdout.lower()


def close_obs(timeout: float = 8) -> bool:
    subprocess.run(["taskkill", "/IM", "obs64.exe"], capture_output=True, creationflags=NO_WINDOW)
    end = time.time() + timeout
    while time.time() < end:
        if not obs_running():
            return True
        time.sleep(0.5)
    subprocess.run(["taskkill", "/F", "/IM", "obs64.exe"], capture_output=True, creationflags=NO_WINDOW)
    time.sleep(1)
    return not obs_running()


def _set_ini(path: Path, section: str, key: str, value: str) -> None:
    """ini의 한 값만 바꾼다 (나머지 줄과 BOM은 그대로)."""
    if path.exists():
        raw = path.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        lines = raw.decode("utf-8-sig", errors="replace").splitlines()
    else:
        bom, lines = True, []
    out, in_sec, done, has_sec = [], False, False, False
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_sec and not done:
                out.append(f"{key}={value}")
                done = True
            in_sec = s[1:-1] == section
            has_sec = has_sec or in_sec
        elif in_sec and s.split("=", 1)[0].strip() == key:
            out.append(f"{key}={value}")
            done = True
            continue
        out.append(line)
    if not done:
        if not has_sec:
            out += ([""] if out else []) + [f"[{section}]"]
        if in_sec or not has_sec:
            out.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = ("\n".join(out) + "\n").encode("utf-8")
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)


def setup_obs(password: str | None = None, port: int | None = None) -> dict:
    """OBS 웹소켓 켜기 + 비밀번호, 첫 실행 마법사 끄기. OBS가 꺼져 있을 때 호출해야 한다.
    password/port를 주면 그 값으로 맞추고, 없으면 기존 비밀번호를 그대로 쓴다. 반환: {host, port, password}"""
    base = Path(os.environ["APPDATA"]) / "obs-studio"
    ws = base / "plugin_config" / "obs-websocket" / "config.json"
    cfg = {}
    if ws.exists():
        try:
            cfg = json.loads(ws.read_text(encoding="utf-8-sig"))
        except ValueError:
            cfg = {}
    if not password:
        password = cfg.get("server_password") if cfg.get("auth_required") and cfg.get("server_password") else None
    if not password:
        password = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(20))
    port = int(port or cfg.get("server_port") or 4455)
    cfg.update({"server_enabled": True, "auth_required": True, "server_password": password, "server_port": port,
                "first_load": False, "alerts_enabled": cfg.get("alerts_enabled", False)})
    ws.parent.mkdir(parents=True, exist_ok=True)
    ws.write_text(json.dumps(cfg, indent=4), encoding="utf-8")
    for ini in ("user.ini", "global.ini"):  # OBS 31+는 user.ini, 이전 버전은 global.ini
        _set_ini(base / ini, "General", "FirstRun", "true")
    return {"host": "localhost", "port": port, "password": password}


# ---------------------------------------------------------------- 파일

def app_running_from(root: Path) -> bool:
    r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                       text=True, creationflags=NO_WINDOW, errors="replace")
    out = r.stdout.lower()
    return any(f'"{n.lower()}"' in out for n in [APP_EXE] + OLD_EXES[:1])


COPY_ITEMS = [APP_EXE, SETUP_EXE, "_internal", "tools", ".claude", "docs", "templates", "scrcpy",
              "먼저 읽어 주세요.txt"]


def copy_app(src: Path, dst: Path, log=print) -> None:
    if src.resolve() == dst.resolve():
        log("이미 설치 위치에서 실행 중 — 파일 복사는 건너뜀")
        return
    dst.mkdir(parents=True, exist_ok=True)
    for name in COPY_ITEMS:
        s = src / name
        if not s.exists():
            continue
        d = dst / name
        log(f"복사: {name}")
        if s.is_dir():
            if name == "_internal" and d.exists():
                shutil.rmtree(d, ignore_errors=True)  # 옛 버전 파일이 섞이지 않게
            shutil.copytree(s, d, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(s, d)
    for old in OLD_EXES:  # 이름 바꾸기 전 실행 파일은 지운다
        try:
            (dst / old).unlink(missing_ok=True)
        except OSError:
            pass


def prepare_vault(vault: Path, tpl: Path | None, log=print) -> None:
    vault.mkdir(parents=True, exist_ok=True)
    (vault / "Games").mkdir(exist_ok=True)
    if tpl:
        dst = vault / "_templates"
        dst.mkdir(exist_ok=True)
        for f in tpl.iterdir():
            if f.is_file() and not (dst / f.name).exists():  # 손본 템플릿은 덮지 않는다
                shutil.copy2(f, dst / f.name)
                log(f"템플릿: {f.name}")


def copy_vault(old: Path, new: Path, log=print) -> None:
    """기존 기록을 새 위치로 복사 (원본은 그대로)."""
    for item in old.iterdir():
        if item.name == "_wiki":
            continue
        d = new / item.name
        log(f"기록 복사: {item.name}")
        if item.is_dir():
            shutil.copytree(item, d, dirs_exist_ok=True)
        elif not d.exists():
            shutil.copy2(item, d)


def is_junction(p: Path) -> bool:
    try:
        return p.is_junction() or p.is_symlink()
    except OSError:
        return False


def link_vault(root: Path, vault: Path, log=print) -> None:
    """root/vault → 실제 볼트 연결 (Claude 스킬과 권한 규칙이 vault/ 경로를 쓰므로)."""
    link = root / "vault"
    if link.exists() and link.resolve() == vault.resolve():
        return
    if link.exists() or is_junction(link):
        if is_junction(link):
            os.rmdir(link)  # 연결만 지움 (내용은 그대로)
        else:
            raise RuntimeError(f"{link}에 실제 폴더가 있어 연결을 만들 수 없습니다.")
    import _winapi
    _winapi.CreateJunction(str(vault), str(link))
    log(f"볼트 연결: {link} → {vault}")


def write_config(root: Path, obs_exe: Path, obs: dict, ffmpeg: Path, vault: Path) -> None:
    cfg = read_config(root)
    cfg.update({"obs": {"host": obs["host"], "port": obs["port"], "password": obs["password"], "exe": str(obs_exe)},
                "ffmpeg": str(ffmpeg), "vault": str(vault)})
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "local.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def make_shortcut(lnk: Path, target: Path, workdir: Path, desc: str, args: str = "") -> None:
    lnk.parent.mkdir(parents=True, exist_ok=True)
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(str(lnk))});"
          f"$s.TargetPath={_ps_quote(str(target))};$s.WorkingDirectory={_ps_quote(str(workdir))};"
          + (f"$s.Arguments={_ps_quote(args)};" if args else "") +
          f"$s.IconLocation={_ps_quote(str(target) + ',0')};$s.Description={_ps_quote(desc)};$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                   creationflags=NO_WINDOW, timeout=60)


def create_shortcuts(root: Path, exe_dir: Path, log=print) -> None:
    app, setup = exe_dir / APP_EXE, exe_dir / SETUP_EXE
    # 이름 바꾸기 전 바로가기 정리
    for old in (desktop_dir() / "GameRef.lnk",):
        old.unlink(missing_ok=True)
    shutil.rmtree(programs_dir() / "GameRef", ignore_errors=True)
    make_shortcut(desktop_dir() / f"{DISPLAY_NAME}.lnk", app, exe_dir, "게임 레퍼런스 캡처")
    menu = programs_dir() / DISPLAY_NAME
    make_shortcut(menu / f"{DISPLAY_NAME}.lnk", app, exe_dir, "게임 레퍼런스 캡처")
    for d in (desktop_dir(), menu):
        make_shortcut(d / f"{WIKI_LNK}.lnk", app, exe_dir, WIKI_DESC, "--wiki")
    if setup.exists():
        make_shortcut(menu / f"{DISPLAY_NAME} 설치 도우미.lnk", setup, exe_dir, "설정 다시 하기 / 기록 위치 옮기기")
    log("바로가기: 바탕 화면, 시작 메뉴")


def build_wiki(vault: Path) -> None:
    try:
        from tools import wiki_build
        wiki_build.build_all(vault)
    except Exception:
        pass
