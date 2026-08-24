import ctypes
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8787"
PY = ROOT / ".venv" / "Scripts" / "python.exe"
ICON = ROOT / "lumenbox.ico"
CREATE_NO_WINDOW = 0x08000000
MUTEX_NAME = "Local\\LumenboxApp"
APP_ID = "Lumenbox.Desktop.1"
TITLE = "流光影匣"

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from lumenbox_stop import stop as stop_server

WM_SETICON = 0x0080
ICON_SMALL = 0
ICON_BIG = 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040


def apply_app_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def load_icon():
    if not ICON.is_file():
        return None
    return ctypes.windll.user32.LoadImageW(
        None, str(ICON), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
    )


def apply_window_icon(hwnd, hicon) -> None:
    if not hwnd or not hicon:
        return
    ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon)
    ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon)


def find_hwnd():
    return ctypes.windll.user32.FindWindowW(None, TITLE)


def up() -> bool:
    try:
        with urllib.request.urlopen(URL + "/api/health", timeout=2) as r:
            return r.status < 400
    except Exception:
        return False


def already_running() -> bool:
    handle = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    last = ctypes.windll.kernel32.GetLastError()
    if last == 183:
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
        hwnd = find_hwnd()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        return True
    return False


def ensure_server() -> bool:
    if up():
        return True
    if not PY.is_file():
        ctypes.windll.user32.MessageBoxW(0, "還沒安裝環境。請先雙擊 start.bat 一次。", TITLE, 0x10)
        return False
    subprocess.Popen(
        [str(PY), "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8787"],
        cwd=str(ROOT),
        creationflags=CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        if up():
            return True
        time.sleep(0.2)
    ctypes.windll.user32.MessageBoxW(0, "服務沒有起來。請再試一次。", TITLE, 0x10)
    return False


def run_window() -> bool:
    try:
        import webview
    except ImportError:
        return False

    apply_app_id()
    hicon = load_icon()
    icon_arg = str(ICON) if ICON.is_file() else None
    kwargs = {"width": 1180, "height": 800, "min_size": (880, 600)}
    if icon_arg:
        kwargs["icon"] = icon_arg
    try:
        window = webview.create_window(TITLE, URL, **kwargs)
    except TypeError:
        kwargs.pop("icon", None)
        window = webview.create_window(TITLE, URL, **kwargs)

    def on_closed():
        stop_server()

    def on_shown():
        hwnd = 0
        try:
            native = getattr(window, "native", None)
            hwnd = int(native) if native else 0
        except Exception:
            hwnd = 0
        if not hwnd:
            hwnd = find_hwnd()
        apply_window_icon(hwnd, hicon)

    try:
        window.events.closed += on_closed
    except Exception:
        pass
    try:
        window.events.shown += on_shown
    except Exception:
        pass

    try:
        webview.start(gui="edgechromium")
    except Exception:
        webview.start()
    return True


def main() -> int:
    apply_app_id()
    if already_running():
        return 0
    if not ensure_server():
        return 1
    if run_window():
        return 0
    ctypes.windll.user32.MessageBoxW(
        0,
        "獨立視窗套件還沒裝好。請再開一次桌面捷徑，或先跑 start.bat。",
        TITLE,
        0x10,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
