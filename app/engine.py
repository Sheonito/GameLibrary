"""캡처 엔진: OBS(websocket)로 리플레이 버퍼를 돌리고, 정지 화면과 클립을 저장한다.

모든 메서드는 한 스레드(작업 스레드)에서만 호출한다. obsws 클라이언트는 스레드에 안전하지 않다.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import obsws_python as obs

from . import installer, winutil

logging.getLogger("obsws_python").setLevel(logging.CRITICAL)

FROZEN = getattr(sys, "frozen", False)
SCENE = "GameRef"
PROFILE = "GameRef"
SOURCE_GAME = "GameRef Game"
SOURCE_WINDOW = "GameRef Window"
SOURCES = {SOURCE_GAME: "game_capture", SOURCE_WINDOW: "window_capture"}
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: ffmpeg 실행 시 검은 창이 뜨지 않게


def even(n: int) -> int:
    return max(2, n - n % 2)


class Engine:
    def __init__(self, root: Path):
        self.root = root
        self.cfg = json.loads((root / "config" / "local.json").read_text(encoding="utf-8-sig"))
        self.ffmpeg = Path(self.cfg["ffmpeg"])
        self.ffprobe = self.ffmpeg.with_name("ffprobe.exe")
        self.out_dir = root / "data"
        self.cl: obs.ReqClient | None = None
        self.item_id: int | None = None
        self.ids: dict[str, int] = {}
        self.source = SOURCE_GAME
        self.mode = "-"
        self.size = (1920, 1080)
        self.fps = 60

    # ------------------------------------------------------------ OBS 연결

    def _obs_running(self) -> bool:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe"], capture_output=True, text=True,
                             creationflags=NO_WINDOW).stdout
        return "obs64.exe" in out

    def _launch_obs(self) -> None:
        # 비정상 종료 흔적이 있으면 OBS가 확인 창에서 멈추므로, 꺼져 있을 때 남은 표시를 지운다
        sentinel = Path(os.environ["APPDATA"]) / "obs-studio" / ".sentinel"
        if sentinel.is_dir():
            for f in sentinel.glob("run_*"):
                try:
                    f.unlink()
                except OSError:
                    pass
        # 이 PC의 OBS 설정에 웹소켓(비밀번호)이 켜져 있게 맞춘다. 설치 때와 다른 환경(다른 계정·앱 안에서 설치 등)이면
        # OBS가 처음 실행처럼 '구성 마법사'에서 멈추고 웹소켓도 꺼져 있어 연결이 거부되기 때문
        o = self.cfg["obs"]
        try:
            installer.setup_obs(o.get("password"), o.get("port"))
        except Exception:
            pass
        exe = Path(o["exe"])
        env = os.environ.copy()
        if FROZEN:  # exe 임시 폴더의 DLL을 OBS가 물지 않게
            winutil.kernel32.SetDllDirectoryW(None)
            meipass = getattr(sys, "_MEIPASS", "")
            env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                          if meipass and not p.startswith(meipass))
        subprocess.Popen([str(exe), "--minimize-to-tray", "--disable-updater", "--disable-shutdown-check"],
                         cwd=str(exe.parent), env=env, close_fds=True,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)

    def _restart_obs(self) -> None:
        """웹소켓 없이 켜져 있는 OBS(설정이 안 맞음·마법사에서 멈춤)를 끄고 설정을 맞춰 다시 켠다."""
        installer.close_obs()
        self._launch_obs()

    def connect(self, timeout: float = 60) -> None:
        o = self.cfg["obs"]
        start = time.time()
        deadline = start + timeout
        launched = False
        restarted = False
        last = None
        while time.time() < deadline:
            # 켜져 있는데 계속 연결이 안 되면(직접 켠 OBS는 6초, 우리가 켠 OBS는 25초) 한 번 다시 켠다
            if not restarted and time.time() - start > (25 if launched else 6) and self._obs_running():
                restarted = launched = True
                self._restart_obs()
                deadline = max(deadline, time.time() + 40)
            try:
                cl = obs.ReqClient(host=o["host"], port=o["port"], password=o["password"], timeout=15)
                while time.time() < deadline:
                    try:
                        cl.send("GetVersion", None, raw=True)
                        self.cl = cl
                        return
                    except Exception as e:  # 207: 막 켜져서 아직 준비 안 됨
                        last = e
                        time.sleep(1)
                break
            except Exception as e:
                last = e
                if not launched and not self._obs_running():
                    self._launch_obs()
                    launched = True
                time.sleep(1)
        raise RuntimeError(f"OBS에 연결하지 못했습니다: {last}")

    def call(self, name: str, data: dict | None = None) -> dict:
        assert self.cl is not None
        return self.cl.send(name, data, raw=True) or {}

    def replay_active(self) -> bool:
        try:
            return bool(self.call("GetReplayBufferStatus").get("outputActive"))
        except Exception:
            return False

    def _replay_available(self) -> bool:
        """리플레이 버퍼 출력이 만들어져 있는지 (없으면 OBS가 604를 돌려준다)."""
        try:
            self.call("GetReplayBufferStatus")
            return True
        except Exception:
            return False

    def _wait_replay(self, active: bool) -> None:
        for _ in range(60):
            if self.replay_active() == active:
                return
            time.sleep(0.1)

    # ------------------------------------------------------------ 세션

    def start_session(self, window: dict, size: tuple[int, int] | None, fps: int = 60, buffer_sec: int = 60) -> dict:
        """window: winutil.window_info(). size가 None이면 게임 창 해상도(원본)."""
        if self.cl is None:
            self.connect()
        if self.replay_active():
            self.call("StopReplayBuffer")
            self._wait_replay(False)

        # 출력 설정은 프로필을 다시 불러와야 적용되므로, 전용 프로필에 넣고 한 번 전환했다 돌아온다
        profiles = self.call("GetProfileList")
        if PROFILE not in profiles.get("profiles", []):
            self.call("CreateProfile", {"profileName": PROFILE})
        elif profiles.get("currentProfileName") != PROFILE:
            self.call("SetCurrentProfile", {"profileName": PROFILE})
        reload_profile = PROFILE + "-reload"
        # 막 만든 프로필에서는 한 번의 전환으로 리플레이 버퍼가 안 생기는 경우가 있어(OBS 첫 실행) 생길 때까지 반복
        for attempt in range(4):
            for cat, name, val in [("Output", "Mode", "Simple"), ("SimpleOutput", "RecRB", "true"),
                                   ("SimpleOutput", "RecRBTime", str(buffer_sec)),
                                   ("SimpleOutput", "RecQuality", "Small"), ("SimpleOutput", "RecEncoder", "nvenc"),
                                   ("SimpleOutput", "RecFormat2", "mp4")]:
                self.call("SetProfileParameter",
                          {"parameterCategory": cat, "parameterName": name, "parameterValue": val})
            if reload_profile not in self.call("GetProfileList").get("profiles", []):
                self.call("CreateProfile", {"profileName": reload_profile})
            else:
                self.call("SetCurrentProfile", {"profileName": reload_profile})
            self.call("SetCurrentProfile", {"profileName": PROFILE})
            time.sleep(0.5 + attempt * 0.5)
            if self._replay_available():
                break

        replays = self.out_dir / "replays"
        replays.mkdir(parents=True, exist_ok=True)
        self.call("SetRecordDirectory", {"recordDirectory": str(replays)})

        scenes = [s["sceneName"] for s in self.call("GetSceneList").get("scenes", [])]
        if SCENE not in scenes:
            self.call("CreateScene", {"sceneName": SCENE})
        self.call("SetCurrentProgramScene", {"sceneName": SCENE})
        self.ids ={name: self._ensure_source(name, kind) for name, kind in SOURCES.items()}

        self.fps = fps
        self.apply_size(size or (window["client_w"], window["client_h"]), restart=False)
        self.set_target(window)
        if not self._replay_available():
            raise RuntimeError("OBS 리플레이 버퍼를 켜지 못했어요. 게임을 다시 연결해 주세요.")
        self.call("StartReplayBuffer")
        self._wait_replay(True)
        return {"size": self.size, "replay": self.replay_active(), "mode": self.mode}

    def _ensure_source(self, name: str, kind: str) -> int:
        inputs = [i["inputName"] for i in self.call("GetInputList").get("inputs", [])]
        if name not in inputs:
            return self.call("CreateInput", {"sceneName": SCENE, "inputName": name, "inputKind": kind,
                                             "inputSettings": {}, "sceneItemEnabled": False})["sceneItemId"]
        try:
            return self.call("GetSceneItemId", {"sceneName": SCENE, "sourceName": name})["sceneItemId"]
        except Exception:  # 소스는 있는데 이 장면에는 없음 (예: 다른 장면에서 만든 경우)
            return self.call("CreateSceneItem", {"sceneName": SCENE, "sourceName": name,
                                                 "sceneItemEnabled": False})["sceneItemId"]

    def _use(self, name: str) -> None:
        for n, item_id in self.ids.items():
            self.call("SetSceneItemEnabled", {"sceneName": SCENE, "sceneItemId": item_id,
                                              "sceneItemEnabled": n == name})
        self.source, self.item_id = name, self.ids[name]

    def _wait_size(self, seconds: float) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self.source_size() != "0x0":
                return True
            time.sleep(0.25)
        return False

    def set_target(self, window: dict) -> None:
        """게임 캡처(가장 가볍고 전체화면 독점도 됨)를 먼저 시도하고, 화면이 안 잡히면 창 캡처로 바꾼다."""
        def enc(s: str) -> str:
            return s.replace("#", "#22").replace(":", "#3A")
        target = f"{enc(window['title'])}:{enc(window['class'])}:{enc(window['exe'])}"
        self.call("SetInputSettings", {"inputName": SOURCE_GAME, "overlay": True, "inputSettings": {
            "capture_mode": "window", "window": target, "priority": 2}})
        self.call("SetInputSettings", {"inputName": SOURCE_WINDOW, "overlay": True, "inputSettings": {
            "window": target, "method": 2, "priority": 2, "client_area": True, "cursor": True}})
        self._use(SOURCE_GAME)
        if self._wait_size(5):
            self.mode = "게임 캡처"
            return
        self._use(SOURCE_WINDOW)  # 안티치트 게임, 일반 프로그램 등 게임 캡처가 안 되는 경우
        self.mode = "창 캡처" if self._wait_size(3) else "잡히지 않음"

    def apply_size(self, size: tuple[int, int], restart: bool = True) -> None:
        """저장 해상도 변경. 리플레이 버퍼는 출력이 켜진 동안 해상도를 바꿀 수 없어서 잠깐 껐다 켠다."""
        w, h = even(size[0]), even(size[1])
        was_active = self.replay_active()
        if was_active:
            self.call("StopReplayBuffer")
            self._wait_replay(False)
        self.call("SetVideoSettings", {"baseWidth": w, "baseHeight": h, "outputWidth": w, "outputHeight": h,
                                       "fpsNumerator": self.fps, "fpsDenominator": 1})
        # 게임 화면이 저장 해상도와 달라도 맞춰 넣는다 (종횡비 유지, 남는 곳은 검은 여백)
        for item_id in self.ids.values():
            self.call("SetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": item_id, "sceneItemTransform": {
                "positionX": 0, "positionY": 0, "alignment": 5, "boundsType": "OBS_BOUNDS_SCALE_INNER",
                "boundsAlignment": 0, "boundsWidth": w, "boundsHeight": h}})
        self.size = (w, h)
        if was_active and restart:
            self.call("StartReplayBuffer")
            self._wait_replay(True)

    def source_size(self) -> str:
        t = self.call("GetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": self.item_id})["sceneItemTransform"]
        return f"{int(t['sourceWidth'])}x{int(t['sourceHeight'])}"

    def stop(self) -> None:
        if self.cl and self.record_active():
            self.call("StopRecord")
        if self.cl and self.replay_active():
            self.call("StopReplayBuffer")
            self._wait_replay(False)

    # ------------------------------------------------------------ 캡처

    def _run(self, cmd: list) -> subprocess.CompletedProcess:
        return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", creationflags=NO_WINDOW)

    def _probe(self, path: Path) -> dict:
        r = self._run([self.ffprobe, "-v", "error", "-show_entries",
                       "format=duration:stream=codec_type,codec_name,width,height", "-of", "json", path])
        try:
            d = json.loads(r.stdout)
        except json.JSONDecodeError:
            return {}
        streams = d.get("streams", [])
        v = next((s for s in streams if s.get("codec_type") == "video"), {})
        return {"duration": float(d.get("format", {}).get("duration", 0) or 0),
                "video": f"{v.get('width', '?')}x{v.get('height', '?')}",
                "audio": any(s.get("codec_type") == "audio" for s in streams)}

    def _last_replay(self) -> str | None:
        try:
            return self.call("GetLastReplayBufferReplay").get("savedReplayPath")
        except Exception:
            return None

    def snap(self, tmp: Path, cap_id: str) -> dict:
        """단축키를 누른 순간: 게임 원본 정지 화면 + 리플레이 버퍼(최근 영상)를 임시 폴더에 저장."""
        tmp.mkdir(parents=True, exist_ok=True)
        res: dict = {"id": cap_id, "mode": self.mode, "game_size": "", "shot": None, "replay": None,
                     "output_size": f"{self.size[0]}x{self.size[1]}"}
        try:
            res["game_size"] = self.source_size()
        except Exception:
            pass
        res["shot"] = self.screenshot(tmp, cap_id)
        res["replay"] = self._save_replay()
        if res["replay"]:
            res["duration"] = self.duration(res["replay"])
        return res

    def screenshot(self, tmp: Path, cap_id: str) -> str | None:
        """게임 소스만의 원본 정지 화면 (다른 창이 겹쳐 있어도 게임만). 실패하면 None → 화면 즉시 캡처로 대신."""
        tmp.mkdir(parents=True, exist_ok=True)
        shot = tmp / f"{cap_id}.png"
        try:
            self.call("SaveSourceScreenshot", {"sourceName": self.source, "imageFormat": "png",
                                               "imageFilePath": str(shot)})
            return str(shot) if shot.exists() else None
        except Exception:
            return None

    def _save_replay(self, timeout: float = 30) -> str | None:
        """리플레이 버퍼(최근 영상)를 파일로 저장하고 다 써질 때까지 기다린다."""
        prev = self._last_replay()
        try:
            self.call("SaveReplayBuffer")
        except Exception:
            return None
        return self._wait_file(lambda: (lambda c: c if c and c != prev else None)(self._last_replay()), timeout)

    @staticmethod
    def _wait_file(get_path, timeout: float) -> str | None:
        end = time.time() + timeout
        while time.time() < end:
            cur = get_path()
            if cur and Path(cur).exists():
                s1 = Path(cur).stat().st_size
                time.sleep(0.15)
                if s1 > 0 and Path(cur).stat().st_size == s1:
                    return cur
            time.sleep(0.1)
        return None

    def duration(self, path: str | Path) -> float:
        return float(self._probe(Path(path)).get("duration", 0) or 0)

    # ------------------------------------------------------------ 긴 녹화

    def record_active(self) -> bool:
        try:
            return bool(self.call("GetRecordStatus").get("outputActive"))
        except Exception:
            return False

    def start_record(self) -> dict:
        """긴 녹화 시작. 시작 직전 영상(앞부분 여유)을 위해 리플레이를 먼저 저장해 둔다."""
        prev = self._last_replay()
        saved = True
        try:
            self.call("SaveReplayBuffer")
        except Exception:
            saved = False
        self.call("StartRecord")
        pre = None
        if saved:
            pre = self._wait_file(lambda: (lambda c: c if c and c != prev else None)(self._last_replay()), 30)
        return {"pre": pre, "pre_duration": self.duration(pre) if pre else 0.0}

    def stop_record(self) -> str | None:
        if not self.record_active():
            return None
        out = self.call("StopRecord").get("outputPath")
        if not out:
            return None
        for _ in range(100):  # 출력이 완전히 닫힐 때까지
            if not self.record_active():
                break
            time.sleep(0.1)
        return self._wait_file(lambda: out, 60)

    # ------------------------------------------------------------ 영상 자르기

    def make_clip(self, replay: str, seconds: float, dst: Path) -> float:
        """리플레이(끝 = 단축키 누른 순간)에서 마지막 N초. 실제 길이(초)를 돌려주고, 실패하면 0."""
        dur = self.duration(replay)
        return self.cut([(replay, max(0.0, dur - seconds), dur)], dst)

    def cut(self, parts: list[tuple[str, float, float]], dst: Path) -> float:
        """parts: [(파일, 시작초, 끝초)] 를 이어 붙여 하나의 클립으로. 실제 길이(초), 실패하면 0."""
        parts = [(f, max(0.0, s), e) for f, s, e in parts if f and e - s > 0.05]
        if not parts:
            return 0.0
        inputs: list = []
        for f, s, e in parts:
            inputs += ["-ss", f"{s:.3f}", "-t", f"{e - s:.3f}", "-i", f]
        audio = all(self._probe(Path(f)).get("audio") for f, _, _ in parts)
        if len(parts) == 1:
            maps = [] if audio else ["-an"]
        else:
            n = len(parts)
            chains = "".join(f"[{i}:v]setpts=PTS-STARTPTS[v{i}];" for i in range(n))
            if audio:
                chains += "".join(f"[{i}:a]asetpts=PTS-STARTPTS[a{i}];" for i in range(n))
                chains += "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
                maps = ["-filter_complex", chains, "-map", "[v]", "-map", "[a]"]
            else:
                chains += "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]"
                maps = ["-filter_complex", chains, "-map", "[v]"]
        base = [self.ffmpeg, "-y", "-v", "error", *inputs, *maps]
        aac = ["-c:a", "aac", "-b:a", "160k"] if audio else []
        r = self._run(base + ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", *aac, "-movflags", "+faststart", dst])
        if r.returncode != 0:
            r = self._run(base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", *aac,
                                  "-movflags", "+faststart", dst])
        if r.returncode != 0 or not dst.exists():
            return 0.0
        return round(self.duration(dst) or sum(e - s for _, s, e in parts), 1)


# ---------------------------------------------------------------- 필름스트립

def _run_quiet(cmd: list) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=NO_WINDOW)


def extract_strip(ffmpeg: Path, segments: list[tuple[str, float, float, float]], out_dir: Path, emit,
                  max_frames: int = 150, cancelled=lambda: False) -> None:
    """필름스트립용 작은 프레임을 뽑는다. segments: [(파일, 파일 안 시작초, 끝초, 타임라인 위치초)].
    1차: 키프레임만 (거의 즉시) → emit(frames, final=False). 2차: 일정 간격(최대 0.5초) → emit(frames, final=True).
    frames: [(타임라인 초, jpg 경로)]"""
    ffprobe = ffmpeg.with_name("ffprobe.exe")
    out_dir.mkdir(parents=True, exist_ok=True)
    total = sum(e - s for _, s, e, _ in segments)
    frames: list[tuple[float, str]] = []
    for k, (f, s, e, off) in enumerate(segments):
        r = _run_quiet([ffprobe, "-v", "error", "-select_streams", "v", "-skip_frame", "nokey", "-show_entries",
                        "frame=pts_time:format=start_time", "-of", "json", f])
        try:
            d = json.loads(r.stdout)
            t0 = float(d.get("format", {}).get("start_time") or 0)
            pts = [float(x["pts_time"]) - t0 for x in d.get("frames", []) if "pts_time" in x]
        except (ValueError, KeyError):
            pts = []
        pat = out_dir / f"k{k}_%04d.jpg"
        _run_quiet([ffmpeg, "-v", "error", "-skip_frame", "nokey", "-i", f, "-fps_mode", "passthrough",
                    "-vf", "scale=192:-2", "-q:v", "5", pat])
        for i, t in enumerate(pts, start=1):
            p = out_dir / f"k{k}_{i:04d}.jpg"
            if s - 0.01 <= t <= e and p.exists():
                frames.append((off + t - s, str(p)))
    if cancelled():
        return
    if frames:
        emit(sorted(frames), False)
    rate = min(2.0, max_frames / max(total, 0.1))
    fine: list[tuple[float, str]] = []
    for k, (f, s, e, off) in enumerate(segments):
        if cancelled():
            return
        _run_quiet([ffmpeg, "-v", "error", "-ss", f"{s:.3f}", "-t", f"{e - s:.3f}", "-i", f, "-vf",
                    f"fps={rate:.4f},scale=192:-2", "-q:v", "5", out_dir / f"f{k}_%04d.jpg"])
        for i, p in enumerate(sorted(out_dir.glob(f"f{k}_*.jpg"))):
            fine.append((off + i / rate, str(p)))
    if not cancelled():
        emit(sorted(fine) if fine else sorted(frames), True)


def log_event(root: Path, text: str) -> None:
    (root / "data").mkdir(parents=True, exist_ok=True)
    with (root / "data" / "events.log").open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
