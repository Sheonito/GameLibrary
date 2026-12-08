"""Win32 도우미: 창 찾기, 창 정보, 전체화면 상태, 단일 실행."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")
dwmapi = ctypes.WinDLL("dwmapi")

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.GetWindowLongW.restype = ctypes.c_long

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
WS_EX_TRANSPARENT = 0x20
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

QUNS = {1: "화면 보호기/잠금", 2: "전체화면(일반)", 3: "전체화면 독점(D3D)", 4: "프레젠테이션 모드",
        5: "일반", 6: "조용한 시간", 7: "앱 전체화면"}


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def process_path(pid: int) -> str:
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        return buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(h)


def frame_bounds(hwnd: int) -> tuple[int, int, int, int]:
    """그림자를 뺀 실제 창 테두리 (물리 픽셀). (left, top, right, bottom)"""
    r = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def client_size(hwnd: int) -> tuple[int, int]:
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def is_cloaked(hwnd: int) -> bool:
    v = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
    return v.value != 0


def cursor_pos() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def window_at(x: int, y: int) -> int | None:
    """화면 좌표(물리 픽셀) 아래에 보이는 최상위 창. 이 프로그램의 창과 투명 오버레이는 건너뛴다."""
    me = os.getpid()
    found: list[int] = []

    @WNDENUMPROC
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or is_cloaked(hwnd):
            return True
        if window_pid(hwnd) == me or window_class(hwnd) in SKIP_CLASSES:
            return True
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex & (WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT):
            return True
        left, top, right, bottom = frame_bounds(hwnd)
        if right - left < 80 or bottom - top < 80:
            return True
        if left <= x < right and top <= y < bottom:
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def window_of_pid(pid: int) -> int | None:
    """그 프로세스의 보이는 최상위 창 (최소 80px)."""
    found: list[int] = []

    @WNDENUMPROC
    def cb(hwnd, _):
        if window_pid(hwnd) != pid or not user32.IsWindowVisible(hwnd) or is_cloaked(hwnd):
            return True
        left, top, right, bottom = frame_bounds(hwnd)
        if right - left >= 80 and bottom - top >= 80:
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def window_info(hwnd: int) -> dict:
    exe = process_path(window_pid(hwnd))
    w, h = client_size(hwnd)
    return {"hwnd": hwnd, "title": window_title(hwnd), "class": window_class(hwnd), "exe_path": exe,
            "exe": Path(exe).name if exe else "", "client_w": w, "client_h": h,
            "bounds": frame_bounds(hwnd)}


def fullscreen_state() -> str:
    state = ctypes.c_int(0)
    if shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return "알 수 없음"
    return QUNS.get(state.value, str(state.value))


def single_instance(name: str = "GameRefCapture.SingleInstance") -> bool:
    """이미 실행 중이면 False. 반환된 핸들은 프로세스가 끝날 때까지 유지된다."""
    single_instance._handle = kernel32.CreateMutexW(None, False, name)  # type: ignore[attr-defined]
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def beep() -> None:
    user32.MessageBeep(0)


def shutter(path) -> None:
    """카드 없이 저장할 때 내는 짧은 '찰칵' 소리 (게임을 가리지 않고 저장됐다는 표시)."""
    import math
    import struct
    import wave
    import winsound
    from pathlib import Path
    path = Path(path)
    try:
        if not path.exists():
            rate, frames = 44100, bytearray()
            for freq, ms, gap in ((1900, 28, 22), (1250, 55, 0)):
                n = int(rate * ms / 1000)
                for i in range(n):
                    env = math.exp(-5.0 * i / n)
                    frames += struct.pack("<h", int(9000 * env * math.sin(2 * math.pi * freq * i / rate)))
                frames += b"\x00\x00" * int(rate * gap / 1000)
            path.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(bytes(frames))
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        beep()


# ---------------------------------------------------------------- 화면 즉시 캡처 (GDI)

gdi32 = ctypes.WinDLL("gdi32")
for _fn, _res, _args in [
    (user32.GetDC, ctypes.c_void_p, [ctypes.c_void_p]),
    (user32.ReleaseDC, ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p]),
    (gdi32.CreateCompatibleDC, ctypes.c_void_p, [ctypes.c_void_p]),
    (gdi32.CreateCompatibleBitmap, ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]),
    (gdi32.SelectObject, ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p]),
    (gdi32.BitBlt, wintypes.BOOL, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_void_p, ctypes.c_int, ctypes.c_int, wintypes.DWORD]),
    (gdi32.GetDIBits, ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                                     ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]),
    (gdi32.DeleteObject, wintypes.BOOL, [ctypes.c_void_p]),
    (gdi32.DeleteDC, wintypes.BOOL, [ctypes.c_void_p]),
]:
    _fn.restype, _fn.argtypes = _res, _args


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def client_rect_screen(hwnd: int) -> tuple[int, int, int, int]:
    """게임 창 안쪽 영역 (화면 물리 좌표). (x, y, w, h)"""
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right - r.left, r.bottom - r.top


def grab_rect(x: int, y: int, w: int, h: int) -> bytes:
    """화면 영역을 바로 찍는다 (수십 ms). BGRA, 위에서 아래 순서. 전체화면 독점 게임에서는 검게 나올 수 있다."""
    hdc = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        gdi32.BitBlt(mem, 0, 0, w, h, hdc, x, y, 0x00CC0020)  # SRCCOPY (CAPTUREBLT는 화면을 잠깐 멈추게 해서 뺌)
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
        return buf.raw
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, hdc)


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", ctypes.c_void_p),
                ("ptScreenPos", wintypes.POINT)]


def cursor_visible() -> bool:
    """마우스 커서가 보이는지 (FPS 게임처럼 숨긴 경우 False)."""
    ci = CURSORINFO(ctypes.sizeof(CURSORINFO), 0, None, wintypes.POINT())
    if not user32.GetCursorInfo(ctypes.byref(ci)):
        return True
    return bool(ci.flags & 0x1)  # CURSOR_SHOWING


def set_foreground(hwnd: int) -> None:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)


def set_ime_hangul(hwnd: int) -> bool:
    """그 창의 입력기를 한글 입력 상태로 (게임이 영문으로 바꿔 둔 경우). 한국어 입력기가 없으면 아무 일도 안 함."""
    try:
        imm = ctypes.WinDLL("imm32", use_last_error=True)
        imm.ImmGetContext.restype = ctypes.c_void_p
        imm.ImmGetContext.argtypes = [wintypes.HWND]
        imm.ImmReleaseContext.argtypes = [wintypes.HWND, ctypes.c_void_p]
        imm.ImmGetConversionStatus.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
        imm.ImmSetConversionStatus.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
        imm.ImmSetOpenStatus.argtypes = [ctypes.c_void_p, wintypes.BOOL]
        himc = imm.ImmGetContext(hwnd)
        if not himc:
            return False
        try:
            conv, sent = wintypes.DWORD(), wintypes.DWORD()
            imm.ImmGetConversionStatus(himc, ctypes.byref(conv), ctypes.byref(sent))
            imm.ImmSetOpenStatus(himc, True)
            return bool(imm.ImmSetConversionStatus(himc, conv.value | 0x1, sent.value))  # IME_CMODE_NATIVE(한글)
        finally:
            imm.ImmReleaseContext(hwnd, himc)
    except (OSError, AttributeError):
        return False
