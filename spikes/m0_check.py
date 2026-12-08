"""M0 기술 검증 스크립트.

OBS(websocket)로 정지 화면 / 리플레이 버퍼 / 클립 자르기 / 필름스트립 / 단축키 / 전체화면 감지 /
해상도 변경 감지가 실제로 되는지, 얼마나 걸리는지 측정한다.

    # 1) 게임 없이 자동 점검 (화면 캡처로 파이프라인 확인)
    .venv\\Scripts\\python spikes\\m0_check.py auto

    # 2) 실제 게임 점검 (게임을 켜고 실행)
    .venv\\Scripts\\python spikes\\m0_check.py game
        Ctrl+Alt+G  지금 앞에 있는 창을 캡처 대상으로 지정 (창모드 게임은 꼭 한 번 누르기)
        Ctrl+Alt+Q  캡처 (정지 화면 + 최근 10초 클립 + 필름스트립)
        Ctrl+Alt+X  종료하고 결과 저장

결과: spikes/m0_results/ (표: m0-<모드>-<시각>.md, 원본 파일: shots/ replays/ clips/ thumbs/)
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import winsound
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

import logging

import obsws_python as obs

logging.getLogger("obsws_python").setLevel(logging.CRITICAL)  # 연결 재시도 중 오류 로그를 숨긴다

FROZEN = getattr(sys, "frozen", False)  # exe로 실행 중이면 True
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config" / "local.json").read_text(encoding="utf-8-sig"))
FFMPEG = Path(CFG["ffmpeg"])
FFPROBE = FFMPEG.with_name("ffprobe.exe")
RESULTS = ROOT / "spikes" / "m0_results"
SCENE = "GameRef M0"
PROFILE = "GameRef"
SRC_GAME = "GameRef Game"
SRC_MONITOR = "GameRef Monitor"

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")

QUNS = {1: "화면 보호기/잠금", 2: "전체화면(일반)", 3: "전체화면 독점(D3D)", 4: "프레젠테이션 모드",
        5: "일반", 6: "조용한 시간", 7: "앱(Windows Store) 전체화면"}


# ------------------------------------------------------------------ Win32

def set_dpi_aware() -> None:
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # Per-Monitor v2
    except Exception:
        pass


def fullscreen_state() -> str:
    state = ctypes.c_int(0)
    if shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return "알 수 없음"
    return f"{state.value}:{QUNS.get(state.value, '?')}"


def foreground_window() -> dict:
    hwnd = user32.GetForegroundWindow()
    title = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title, 512)
    cls = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, cls, 256)
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            exe = buf.value
        kernel32.CloseHandle(h)
    return {"title": title.value, "class": cls.value, "exe": exe,
            "client": f"{rect.right - rect.left}x{rect.bottom - rect.top}"}


def obs_window_string(w: dict) -> str:
    def enc(s: str) -> str:
        return s.replace("#", "#22").replace(":", "#3A")
    return f"{enc(w['title'])}:{enc(w['class'])}:{enc(Path(w['exe']).name)}"


# ------------------------------------------------------------------ OBS

def obs_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe"], capture_output=True, text=True).stdout
    return "obs64.exe" in out


def launch_obs() -> None:
    # OBS가 비정상 종료된 적이 있으면 다음 실행 때 "비정상 종료 감지" 창이 떠서 시작이 멈춘다.
    # OBS가 꺼져 있는 상태에서는 남은 실행 표시(.sentinel/run_*)가 전부 이전 실행의 흔적이므로 지운다.
    sentinel = Path(os.environ["APPDATA"]) / "obs-studio" / ".sentinel"
    if sentinel.is_dir():
        for f in sentinel.glob("run_*"):
            try:
                f.unlink()
            except OSError:
                pass
    exe = Path(CFG["obs"]["exe"])
    env = os.environ.copy()
    if FROZEN:
        # exe(PyInstaller)는 자기 임시 폴더를 DLL 검색 경로에 넣는다. OBS가 그 폴더의 DLL을 물고 있지 않도록 되돌린다.
        kernel32.SetDllDirectoryW(None)
        meipass = getattr(sys, "_MEIPASS", "")
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if meipass and not p.startswith(meipass))
    subprocess.Popen([str(exe), "--minimize-to-tray", "--disable-updater", "--disable-shutdown-check"],
                     cwd=str(exe.parent), env=env, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def connect(timeout: float = 40) -> obs.ReqClient:
    o = CFG["obs"]
    deadline = time.time() + timeout
    launched = False
    last = None
    while time.time() < deadline:
        try:
            cl = obs.ReqClient(host=o["host"], port=o["port"], password=o["password"], timeout=15)
            while time.time() < deadline:  # 막 켜진 OBS는 잠시 207(준비 안 됨)을 돌려준다
                try:
                    cl.send("GetVersion", None, raw=True)
                    return cl
                except Exception as e:
                    last = e
                    time.sleep(1)
            break
        except Exception as e:  # 아직 안 켜졌거나 시작 중
            last = e
            if not launched and not obs_running():
                print("OBS를 실행합니다...")
                launch_obs()
                launched = True
            time.sleep(1)
    raise RuntimeError(f"OBS websocket 연결 실패: {last}")


def call(cl: obs.ReqClient, name: str, data: dict | None = None) -> dict:
    return cl.send(name, data, raw=True) or {}


def setup(cl: obs.ReqClient, *, width: int, height: int, fps: int, buffer_sec: int,
          source: str, kind: str, settings: dict) -> dict:
    """세션 시작에 해당: 저장 해상도/FPS/버퍼 설정, 장면/소스 구성, 리플레이 버퍼 시작."""
    if replay_active(cl):
        call(cl, "StopReplayBuffer")
        for _ in range(50):
            if not replay_active(cl):
                break
            time.sleep(0.1)

    # 전용 프로필에 출력 설정을 넣는다. 출력 설정은 프로필을 다시 불러와야 적용되므로 한 번 전환했다가 돌아온다.
    profiles = call(cl, "GetProfileList")
    if PROFILE not in profiles.get("profiles", []):
        call(cl, "CreateProfile", {"profileName": PROFILE})
    elif profiles.get("currentProfileName") != PROFILE:
        call(cl, "SetCurrentProfile", {"profileName": PROFILE})
    for cat, name, val in [("Output", "Mode", "Simple"),
                           ("SimpleOutput", "RecRB", "true"),
                           ("SimpleOutput", "RecRBTime", str(buffer_sec)),
                           ("SimpleOutput", "RecQuality", "Small"),
                           ("SimpleOutput", "RecEncoder", "nvenc"),
                           ("SimpleOutput", "RecFormat2", "mp4")]:
        call(cl, "SetProfileParameter", {"parameterCategory": cat, "parameterName": name, "parameterValue": val})
    reload_profile = PROFILE + "-reload"
    if reload_profile not in call(cl, "GetProfileList").get("profiles", []):
        call(cl, "CreateProfile", {"profileName": reload_profile})
    else:
        call(cl, "SetCurrentProfile", {"profileName": reload_profile})
    call(cl, "SetCurrentProfile", {"profileName": PROFILE})
    time.sleep(0.5)
    (RESULTS / "replays").mkdir(parents=True, exist_ok=True)
    call(cl, "SetRecordDirectory", {"recordDirectory": str(RESULTS / "replays")})
    call(cl, "SetVideoSettings", {"baseWidth": width, "baseHeight": height, "outputWidth": width,
                                  "outputHeight": height, "fpsNumerator": fps, "fpsDenominator": 1})

    scenes = [s["sceneName"] for s in call(cl, "GetSceneList").get("scenes", [])]
    if SCENE not in scenes:
        call(cl, "CreateScene", {"sceneName": SCENE})
    call(cl, "SetCurrentProgramScene", {"sceneName": SCENE})

    inputs = [i["inputName"] for i in call(cl, "GetInputList").get("inputs", [])]
    if source in inputs:
        call(cl, "SetInputSettings", {"inputName": source, "inputSettings": settings, "overlay": True})
        try:
            call(cl, "GetSceneItemId", {"sceneName": SCENE, "sourceName": source})
        except Exception:
            call(cl, "CreateSceneItem", {"sceneName": SCENE, "sourceName": source})
    else:
        call(cl, "CreateInput", {"sceneName": SCENE, "inputName": source, "inputKind": kind,
                                 "inputSettings": settings, "sceneItemEnabled": True})

    # 이 장면에서는 지금 쓰는 소스만 켠다
    for item in call(cl, "GetSceneItemList", {"sceneName": SCENE}).get("sceneItems", []):
        call(cl, "SetSceneItemEnabled", {"sceneName": SCENE, "sceneItemId": item["sceneItemId"],
                                         "sceneItemEnabled": item["sourceName"] == source})
    item_id = call(cl, "GetSceneItemId", {"sceneName": SCENE, "sourceName": source})["sceneItemId"]
    # 게임 해상도가 저장 해상도와 달라도 버퍼를 끊지 않고 맞춰 넣는다 (레터박스)
    call(cl, "SetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": item_id, "sceneItemTransform": {
        "positionX": 0, "positionY": 0, "alignment": 5, "boundsType": "OBS_BOUNDS_SCALE_INNER",
        "boundsAlignment": 0, "boundsWidth": width, "boundsHeight": height}})

    call(cl, "StartReplayBuffer")
    for _ in range(50):
        if replay_active(cl):
            break
        time.sleep(0.1)
    return {"scene_item_id": item_id, "replay_active": replay_active(cl)}


def replay_active(cl: obs.ReqClient) -> bool:
    try:
        return bool(call(cl, "GetReplayBufferStatus").get("outputActive"))
    except Exception:  # 604: 리플레이 버퍼가 아직 설정되지 않음
        return False


def source_size(cl: obs.ReqClient, item_id: int) -> str:
    t = call(cl, "GetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": item_id})["sceneItemTransform"]
    return f"{int(t['sourceWidth'])}x{int(t['sourceHeight'])}"


def last_replay(cl: obs.ReqClient) -> str | None:
    try:
        return call(cl, "GetLastReplayBufferReplay").get("savedReplayPath")
    except Exception:
        return None


# ------------------------------------------------------------------ ffmpeg

def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace")


def probe(path: Path) -> dict:
    r = run([FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
             "-of", "json", path])
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"error": r.stderr.strip()[:200]}
    streams = d.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {"duration": float(d.get("format", {}).get("duration", 0) or 0),
            "video": f"{v.get('codec_name', '?')} {v.get('width', '?')}x{v.get('height', '?')}",
            "audio": any(s.get("codec_type") == "audio" for s in streams)}


def trim_last(src: Path, seconds: float, dst: Path) -> str:
    dur = probe(src).get("duration", 0)
    start = max(0.0, dur - seconds)
    base = [FFMPEG, "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", src, "-t", f"{seconds:.3f}"]
    r = run(base + ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-c:a", "aac", "-b:a", "160k", dst])
    if r.returncode == 0:
        return "h264_nvenc"
    r = run(base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "160k", dst])
    return "libx264" if r.returncode == 0 else f"실패: {r.stderr.strip()[:200]}"


def filmstrip(src: Path, out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    run([FFMPEG, "-y", "-v", "error", "-i", src, "-vf", "fps=1,scale=192:-2", "-q:v", "5", out_dir / "%03d.jpg"])
    return len(list(out_dir.glob("*.jpg")))


def png_size(path: Path) -> str:
    with open(path, "rb") as f:
        head = f.read(24)
    return f"{int.from_bytes(head[16:20], 'big')}x{int.from_bytes(head[20:24], 'big')}"


def brightness(path: Path) -> float | None:
    r = run([FFMPEG, "-v", "info", "-i", path, "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG",
             "-f", "null", "-"])
    m = re.search(r"YAVG=([\d.]+)", r.stderr)
    return float(m.group(1)) if m else None


# ------------------------------------------------------------------ 캡처 1건

def capture(cl: obs.ReqClient, source: str, item_id: int, clip_seconds: float) -> dict:
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    row: dict = {"시각": ts, "전체화면 상태": fullscreen_state()}
    fg = foreground_window()
    row.update({"앞 창": Path(fg["exe"]).name or fg["title"][:30], "창 크기": fg["client"],
                "소스 크기": source_size(cl, item_id)})

    shot = RESULTS / "shots" / f"{ts}.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    t = time.perf_counter()
    try:
        call(cl, "SaveSourceScreenshot", {"sourceName": source, "imageFormat": "png", "imageFilePath": str(shot)})
    except Exception as e:  # 소스가 비어 있으면(0x0) 702 오류. 클립 측정은 계속한다
        row["스크린샷 오류"] = str(e).split("With message:")[-1].strip()
    row["스크린샷 ms"] = round((time.perf_counter() - t) * 1000)
    if shot.exists():
        row["스크린샷 크기"] = png_size(shot)
        b = brightness(shot)
        row["밝기"] = "검은 화면?" if b is not None and b < 3 else (round(b, 1) if b is not None else "?")
    else:
        row["스크린샷 크기"] = "실패"

    prev = last_replay(cl)
    t = time.perf_counter()
    call(cl, "SaveReplayBuffer")
    path = None
    for _ in range(300):  # 최대 30초
        cur = last_replay(cl)
        if cur and cur != prev and Path(cur).exists():
            s1 = Path(cur).stat().st_size
            time.sleep(0.15)
            if Path(cur).stat().st_size == s1 and s1 > 0:
                path = Path(cur)
                break
        time.sleep(0.1)
    row["버퍼 저장 ms"] = round((time.perf_counter() - t) * 1000)
    if not path:
        row["버퍼"] = "실패"
        return row
    p = probe(path)
    row["버퍼 길이 s"] = round(p.get("duration", 0), 1)
    row["영상"] = p.get("video")
    row["소리"] = "있음" if p.get("audio") else "없음"

    clip = RESULTS / "clips" / f"{ts}-{int(clip_seconds)}s.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    t = time.perf_counter()
    row["자르기"] = trim_last(path, clip_seconds, clip)
    row["자르기 ms"] = round((time.perf_counter() - t) * 1000)

    t = time.perf_counter()
    row["썸네일 수"] = filmstrip(path, RESULTS / "thumbs" / ts)
    row["썸네일 ms"] = round((time.perf_counter() - t) * 1000)
    return row


def write_report(mode: str, meta: dict, rows: list[dict], events: list[str]) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"m0-{mode}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    lines = [f"# M0 {mode} 결과", ""]
    lines += [f"- {k}: {v}" for k, v in meta.items()]
    if rows:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        lines += ["", "| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
        lines += ["| " + " | ".join(str(r.get(k, "")) for k in keys) + " |" for r in rows]
    if events:
        lines += ["", "## 이벤트", ""] + [f"- {e}" for e in events]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


# ------------------------------------------------------------------ 모드

def hotkey_selftest() -> str:
    ok = user32.RegisterHotKey(None, 99, 0x2 | 0x1 | 0x4000, ord("Q"))
    if ok:
        user32.UnregisterHotKey(None, 99)
        return "등록 가능"
    return f"등록 실패 (다른 프로그램이 사용 중일 수 있음, 오류 {ctypes.get_last_error()})"


def mode_auto(args) -> None:
    set_dpi_aware()
    cl = connect()
    ver = call(cl, "GetVersion")
    meta = {"OBS": ver.get("obsVersion"), "websocket": ver.get("obsWebSocketVersion"),
            "저장 해상도": f"{args.width}x{args.height}@{args.fps}", "버퍼": f"{args.buffer}s",
            "단축키 Ctrl+Alt+Q": hotkey_selftest(), "전체화면 상태(지금)": fullscreen_state()}
    info = setup(cl, width=args.width, height=args.height, fps=args.fps, buffer_sec=args.buffer,
                 source=SRC_MONITOR, kind="monitor_capture", settings={"method": 2})
    meta["리플레이 버퍼"] = "동작" if info["replay_active"] else "시작 안 됨"
    monitors = call(cl, "GetInputPropertiesListPropertyItems",
                    {"inputName": SRC_MONITOR, "propertyName": "monitor_id"}).get("propertyItems", [])
    primary = next((mi for mi in monitors if mi["itemEnabled"] and "주 모니터" in mi["itemName"]),
                   next((mi for mi in monitors if mi["itemEnabled"]), None))
    if primary:
        call(cl, "SetInputSettings", {"inputName": SRC_MONITOR, "overlay": True,
                                      "inputSettings": {"method": 2, "monitor_id": primary["itemValue"]}})
        meta["캡처 모니터"] = primary["itemName"].strip(": ")
    print(f"버퍼를 {args.warmup}초 채우는 중...")
    time.sleep(args.warmup)
    row = capture(cl, SRC_MONITOR, info["scene_item_id"], clip_seconds=5)
    call(cl, "StopReplayBuffer")
    out = write_report("auto", meta, [row], [])
    print(json.dumps({"meta": meta, "capture": row, "report": str(out)}, ensure_ascii=False, indent=2))


def mode_game(args) -> None:
    set_dpi_aware()
    cl = connect()
    ver = call(cl, "GetVersion")
    meta = {"OBS": ver.get("obsVersion"), "저장 해상도": f"{args.width}x{args.height}@{args.fps}",
            "버퍼": f"{args.buffer}s"}
    info = setup(cl, width=args.width, height=args.height, fps=args.fps, buffer_sec=args.buffer,
                 source=SRC_GAME, kind="game_capture", settings={"capture_mode": "any_fullscreen"})
    item_id = info["scene_item_id"]
    rows: list[dict] = []
    events: list[str] = []
    jobs: queue.Queue = queue.Queue()
    stop = threading.Event()

    def log(msg: str) -> None:
        line = f"{datetime.now().strftime('%H:%M:%S')} {msg}"
        events.append(line)
        print(line)

    def worker() -> None:
        wc = connect()
        while not stop.is_set():
            try:
                job = jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if job[0] == "target":
                    w = job[1]
                    call(wc, "SetInputSettings", {"inputName": SRC_GAME, "overlay": True, "inputSettings": {
                        "capture_mode": "window", "window": obs_window_string(w), "priority": 2}})
                    log(f"캡처 대상 지정: {Path(w['exe']).name} ({w['title'][:40]}) 창 {w['client']}")
                elif job[0] == "capture":
                    row = capture(wc, SRC_GAME, item_id, clip_seconds=args.clip)
                    rows.append(row)
                    winsound.MessageBeep(winsound.MB_OK)
                    log("캡처 완료: " + ", ".join(f"{k}={v}" for k, v in row.items()))
            except Exception as e:
                log(f"오류: {type(e).__name__}: {e}")
            finally:
                jobs.task_done()

    def poller() -> None:
        pc = connect()
        last = None
        last_fs = None
        while not stop.is_set():
            try:
                size = source_size(pc, item_id)
                fs = fullscreen_state()
                if size != last:
                    log(f"게임 소스 크기: {last} → {size}")
                    last = size
                if fs != last_fs:
                    log(f"전체화면 상태: {last_fs} → {fs}")
                    last_fs = fs
            except Exception as e:
                log(f"소스 확인 오류: {e}")
            stop.wait(1.0)

    print(f"(테스트용) 메시지 스레드 ID: {threading.get_native_id()}", flush=True)
    threads = [threading.Thread(target=worker, daemon=True), threading.Thread(target=poller, daemon=True)]
    for t in threads:
        t.start()

    MOD = 0x2 | 0x1 | 0x4000  # Ctrl + Alt, 반복 없음
    keys = {1: ord("Q"), 2: ord("G"), 3: ord("X")}
    for hid, vk in keys.items():
        if not user32.RegisterHotKey(None, hid, MOD, vk):
            log(f"단축키 Ctrl+Alt+{chr(vk)} 등록 실패 (오류 {ctypes.get_last_error()})")
    print("\n준비 완료. 이 창은 그대로 두고 게임으로 가서:\n"
          "  Ctrl+Alt+G  지금 창을 캡처 대상으로 지정 (창모드·테두리 없는 창은 꼭 누르기)\n"
          "  Ctrl+Alt+Q  캡처 (누를 때마다 '띵' 소리)\n  Ctrl+Alt+X  종료하고 결과 저장\n")

    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message != 0x0312:  # WM_HOTKEY
                continue
            if msg.wParam == 1:
                log("Ctrl+Alt+Q 눌림")
                jobs.put(("capture",))
            elif msg.wParam == 2:
                jobs.put(("target", foreground_window()))
            elif msg.wParam == 3:
                log("종료")
                break
    finally:
        for hid in keys:
            user32.UnregisterHotKey(None, hid)
        jobs.join()  # 진행 중인 캡처가 끝날 때까지 기다린다
        stop.set()
        try:
            call(cl, "StopReplayBuffer")
        except Exception:
            pass
        out = write_report("game", meta, rows, events)
        print(f"\n결과 저장: {out}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", nargs="?", default="game", choices=["auto", "game"])
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--buffer", type=int, default=60, help="리플레이 버퍼 길이(초)")
    ap.add_argument("--clip", type=float, default=10, help="game 모드에서 자를 클립 길이(초)")
    ap.add_argument("--warmup", type=float, default=12, help="auto 모드에서 버퍼를 채울 시간(초)")
    args = ap.parse_args()
    (mode_auto if args.mode == "auto" else mode_game)(args)


def pause_before_close() -> None:
    """exe를 더블클릭해서 실행했을 때 창이 바로 닫히지 않게 한다."""
    if FROZEN:
        try:
            input("\nEnter를 누르면 창이 닫힙니다.")
        except EOFError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print("\n오류가 발생했습니다. 이 창의 내용을 캡처해서 Claude에게 보여주세요.")
    finally:
        pause_before_close()
