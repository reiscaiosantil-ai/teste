"""Capture a window of another program (0.3.15), e.g. QGroundControl.

Windows only, standard library + NumPy (nothing to install on the portable
copy). Two methods, chosen when the capture opens:

* "janela": the window is asked for its own picture (PrintWindow with full
  content). It keeps working while the window is covered by another one, but
  some GPU-drawn programs answer with a black picture;
* "tela": the picture is copied from the screen at the window's client area.
  It always shows what is visible, so the window must not be covered.

The window must not be minimized in either method.

WindowCapture mimics the small part of cv2.VideoCapture the engine uses.
"""
import ctypes
import sys
import time

import numpy as np

SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
DWMWA_CLOAKED = 14


def available():
    return sys.platform == "win32"


def _api():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    wt = ctypes.wintypes
    HANDLE = ctypes.c_void_p
    for function, result, arguments in [
            (user32.GetDC, HANDLE, [HANDLE]),
            (user32.ReleaseDC, ctypes.c_int, [HANDLE, HANDLE]),
            (user32.IsWindow, wt.BOOL, [HANDLE]),
            (user32.IsWindowVisible, wt.BOOL, [HANDLE]),
            (user32.IsIconic, wt.BOOL, [HANDLE]),
            (user32.GetClientRect, wt.BOOL, [HANDLE, ctypes.POINTER(wt.RECT)]),
            (user32.ClientToScreen, wt.BOOL, [HANDLE, ctypes.POINTER(wt.POINT)]),
            (user32.GetWindowTextLengthW, ctypes.c_int, [HANDLE]),
            (user32.GetWindowTextW, ctypes.c_int, [HANDLE, wt.LPWSTR, ctypes.c_int]),
            (user32.PrintWindow, wt.BOOL, [HANDLE, HANDLE, wt.UINT]),
            (user32.GetWindowThreadProcessId, wt.DWORD, [HANDLE, ctypes.POINTER(wt.DWORD)]),
            (gdi32.CreateCompatibleDC, HANDLE, [HANDLE]),
            (gdi32.CreateCompatibleBitmap, HANDLE, [HANDLE, ctypes.c_int, ctypes.c_int]),
            (gdi32.SelectObject, HANDLE, [HANDLE, HANDLE]),
            (gdi32.DeleteObject, wt.BOOL, [HANDLE]),
            (gdi32.DeleteDC, wt.BOOL, [HANDLE]),
            (gdi32.BitBlt, wt.BOOL, [HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     HANDLE, ctypes.c_int, ctypes.c_int, wt.DWORD]),
            (gdi32.GetDIBits, ctypes.c_int, [HANDLE, HANDLE, wt.UINT, wt.UINT, ctypes.c_void_p,
                                             ctypes.c_void_p, wt.UINT])]:
        function.restype, function.argtypes = result, arguments
    return user32, gdi32


def _dpi_aware():
    """Work in real screen pixels. With Windows display scaling (125 %, 150 %)
    a process that is not DPI-aware receives a reduced, stretched picture of
    other windows: everything looks blurred (seen in the first field test).
    The process setting fails when something already fixed it, so the calling
    thread is set too (Windows 10 1607+), which always applies."""
    user32 = ctypes.windll.user32
    for context in (-4, -3):          # per-monitor v2, then per-monitor
        try:
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(context)):
                break
        except Exception:
            break
    else:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    for context in (-4, -3):
        try:
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            if user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(context)):
                break
        except Exception:
            break


def scale_percent(handle):
    """Display scaling of the window's monitor (100 = none), 0 if unknown."""
    try:
        ctypes.windll.user32.GetDpiForWindow.argtypes = [ctypes.c_void_p]
        return round(ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(handle)) * 100 / 96)
    except Exception:
        return 0


def list_windows(own_pid=None):
    """Visible top-level windows with a title: [{'handle', 'title'}]."""
    if not available():
        return []
    import ctypes.wintypes  # noqa: F401  (registers ctypes.wintypes)
    user32, _ = _api()
    wt = ctypes.wintypes
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, ctypes.c_void_p, ctypes.c_void_p)
    def visit(handle, _):
        try:
            if not user32.IsWindowVisible(handle) or user32.IsIconic(handle):
                return True
            length = user32.GetWindowTextLengthW(handle)
            if length <= 0:
                return True
            text = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(handle, text, length + 1)
            title = text.value.strip()
            cloaked = wt.DWORD(0)
            try:  # Hidden store apps and windows on other virtual desktops.
                ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    ctypes.c_void_p(handle), DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            except Exception:
                pass
            rect = wt.RECT()
            user32.GetClientRect(handle, ctypes.byref(rect))
            pid = wt.DWORD(0)
            user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            if (title and not cloaked.value and rect.right >= 160 and rect.bottom >= 120
                    and pid.value != own_pid and title != "Program Manager"):
                found.append({"handle": int(handle), "title": title})
        except Exception:
            pass
        return True

    user32.EnumWindows.argtypes = [type(visit), ctypes.c_void_p]
    user32.EnumWindows.restype = wt.BOOL
    user32.EnumWindows(visit, None)
    return found


def find_window(title, handle=0):
    """Handle for a saved choice: the same handle if it still has that
    title, otherwise the first window with the same or a similar title."""
    windows = list_windows()
    for window in windows:
        if window["handle"] == handle and window["title"] == title:
            return handle
    for window in windows:
        if window["title"] == title:
            return window["handle"]
    key = title.lower()
    for window in windows:
        if key and (key in window["title"].lower() or window["title"].lower() in key):
            return window["handle"]
    return 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


def even(value):
    return max(2, int(value) - int(value) % 2)


class WindowCapture:
    """read() returns (ok, BGR frame) of the window's client area, paced."""

    def __init__(self, title, handle=0, fps=30):
        self.fps = float(min(max(fps, 1), 120))
        self.handle = 0
        self.error = ""
        self.size = None
        self.next_time = time.perf_counter()
        self.screen = self.memory = self.bitmap = self.previous = None
        self.mode, self.black = "tela", 0
        if not available():
            self.error = "A captura de janela só funciona no Windows."
            return
        import ctypes.wintypes  # noqa: F401
        _dpi_aware()
        self.user32, self.gdi32 = _api()
        self.handle = find_window(title, handle)
        if not self.handle:
            self.error = "Janela não encontrada: " + title
            return
        self.screen = self.user32.GetDC(None)
        self.mode = self._choose_mode()

    def isOpened(self):
        return bool(self.handle and self.screen)

    def get(self, _):
        return self.fps

    def set(self, *_):
        return False

    def area(self):
        """(left, top, width, height) of the client area on the screen."""
        wt = ctypes.wintypes
        if not self.user32.IsWindow(self.handle):
            self.error = "A janela foi fechada."
            return None
        if self.user32.IsIconic(self.handle):
            self.error = "A janela está minimizada. Restaure-a e reconecte."
            return None
        rect, point = wt.RECT(), wt.POINT(0, 0)
        if not self.user32.GetClientRect(self.handle, ctypes.byref(rect)) or \
                not self.user32.ClientToScreen(self.handle, ctypes.byref(point)):
            self.error = "Não foi possível localizar a janela."
            return None
        width, height = even(rect.right), even(rect.bottom)
        if rect.right < 16 or rect.bottom < 16:
            self.error = "A janela está pequena demais."
            return None
        return point.x, point.y, width, height

    def _buffers(self, width, height):
        if self.size == (width, height):
            return
        self._release_bitmap()
        self.memory = self.gdi32.CreateCompatibleDC(self.screen)
        self.bitmap = self.gdi32.CreateCompatibleBitmap(self.screen, width, height)
        self.previous = self.gdi32.SelectObject(self.memory, self.bitmap)
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth, header.biHeight = width, -height      # top-down rows
        header.biPlanes, header.biBitCount, header.biCompression = 1, 32, 0
        self.header = header
        self.pixels = np.empty((height, width, 4), np.uint8)
        self.size = (width, height)

    def _choose_mode(self):
        """Prefer the window's own picture; fall back to the screen copy when
        the program answers black but the screen at that place is not."""
        try:
            own, frame = self.grab("janela")
            if own and int(frame[::8, ::8].max()) > 8:
                return "janela"
            ok, frame = self.grab("tela")
            if ok and int(frame[::8, ::8].max()) > 8:
                return "tela"
        except Exception:
            return "tela"
        return "janela" if own else "tela"   # both black: nothing on screen yet

    def read(self):
        wait = self.next_time - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        self.next_time = max(self.next_time + 1 / self.fps, time.perf_counter() - 1 / self.fps)
        ok, frame = self.grab(self.mode)
        if self.mode == "janela":
            if not ok and self.isOpened() and self.area() is not None:
                self.mode = "tela"
                return self.grab("tela")
            # A program that answers black for a second while the screen at
            # that place has a picture cannot be read by this method.
            self.black = self.black + 1 if ok and int(frame[::16, ::16].max()) <= 8 else 0
            if self.black >= self.fps:
                self.black = 0
                seen, screen = self.grab("tela")
                if seen and int(screen[::16, ::16].max()) > 8:
                    self.mode = "tela"
                    return seen, screen
        return ok, frame

    def grab(self, mode):
        if not self.isOpened():
            return False, None
        area = self.area()
        if area is None:
            return False, None
        left, top, width, height = area
        self._buffers(width, height)
        if not self.memory or not self.bitmap:
            self.error = "O Windows não liberou memória para copiar a tela."
            return False, None
        if mode == "janela":
            # 1 = client area only, 2 = full content (GPU-composed windows).
            copied = self.user32.PrintWindow(self.handle, self.memory, 3)
        else:
            copied = self.gdi32.BitBlt(self.memory, 0, 0, width, height, self.screen, left, top,
                                       SRCCOPY | CAPTUREBLT)
        if not copied:
            self.error = "O Windows recusou a cópia da janela (tela bloqueada ou conteúdo protegido)."
            return False, None
        # The bitmap must not be selected in a DC while GetDIBits reads it.
        self.gdi32.SelectObject(self.memory, self.previous)
        rows = self.gdi32.GetDIBits(self.memory, self.bitmap, 0, height,
                                    self.pixels.ctypes.data_as(ctypes.c_void_p),
                                    ctypes.byref(self.header), 0)
        self.gdi32.SelectObject(self.memory, self.bitmap)
        if rows != height:
            self.error = "Falha ao ler a imagem da janela."
            return False, None
        return True, np.ascontiguousarray(self.pixels[:, :, :3])

    def _release_bitmap(self):
        if self.memory:
            if self.previous:
                self.gdi32.SelectObject(self.memory, self.previous)
            self.gdi32.DeleteDC(self.memory)
        if self.bitmap:
            self.gdi32.DeleteObject(self.bitmap)
        self.memory = self.bitmap = self.previous = None
        self.size = None

    def release(self):
        if self.screen:
            self._release_bitmap()
            self.user32.ReleaseDC(None, self.screen)
            self.screen = None
