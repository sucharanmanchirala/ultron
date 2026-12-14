"""Hands for the Ultron desktop app: run real actions on this Windows PC.

Voice commands are matched here before the cloud brain is called, so they answer
at once and never depend on the network. Supported:

- open an app, or close it again
- type or write text into Notepad (or the window you have focused)
- copy, cut and paste
- delete a file or folder (it goes to the Recycle Bin)
- Wi-Fi: connect to a saved network, disconnect, on/off, status
- Bluetooth: on/off, status

Nothing here runs on its own: ``try_action`` returns None when the sentence is
not a PC command, and the normal chat then answers it.

Self-check (no action is run):  python -m ultron.ultron_pc --check
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import subprocess
import time
import webbrowser
from pathlib import Path

log = logging.getLogger("ultron.pc")

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Apps Windows can start by name (App Paths), plus a few shop links.
APPS = {
    "notepad": "notepad.exe",
    "notepad plus plus": "notepad++.exe",
    "notepad++": "notepad++.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "command prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
    "control panel": "control.exe",
    "camera": "microsoft.windows.camera:",
    "photos": "ms-photos:",
    "clock": "ms-clock:",
    "mail": "outlookmail:",
    "store": "ms-windows-store:",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "word": "winword",
    "microsoft word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "outlook": "outlook",
    "whatsapp": "whatsapp:",
    "spotify": "spotify:",
    "telegram": "telegram",
    "discord": "discord:",
    "steam": "steam:",
    "vlc": "vlc",
    "code": "code",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "obs": "obs64",
    "zoom": "zoom",
}

SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "openrouter": "https://openrouter.ai",
    "whatsapp web": "https://web.whatsapp.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "linkedin": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.com",
}

# -- patterns -----------------------------------------------------------------

_WRITE = re.compile(
    r"^(?:please\s+)?(?:can you\s+|could you\s+)?(?:write|type|enter|note|jot)"
    r"(?:\s+(?:down|out|this|that|the following))?\s*(?:text)?\s*[:\-]?\s*(?P<text>.+)$",
    re.I,
)
_OPEN = re.compile(
    r"^(?:please\s+)?(?:can you\s+|could you\s+)?(?:open|launch|start|run)\s+"
    r"(?:up\s+|the\s+|my\s+)?(?P<what>.+)$",
    re.I,
)
_CLOSE = re.compile(
    r"^(?:please\s+)?(?:close|quit|exit|kill)\s+(?:the\s+|my\s+)?(?P<what>.+)$", re.I
)
_COPY = re.compile(
    r"^(?:please\s+)?copy(?:\s+(?:that|this|it|the text|selected text))?$", re.I
)
_CUT = re.compile(
    r"^(?:please\s+)?(?:cut|scissors)(?:\s+(?:that|this|it|the text))?$", re.I
)
_PASTE = re.compile(
    r"^(?:please\s+)?paste(?:\s+(?:that|this|it|here|the text))?$", re.I
)
_DELETE = re.compile(
    r"^(?:please\s+)?(?:delete|remove|trash|bin)\s+(?:the\s+)?"
    r"(?:file|folder|document|picture)?\s*(?P<name>.+)$",
    re.I,
)
_RADIO = re.compile(r"\bwi[\s\-]?fi\b|\bwireless\b|\bbluetooth\b", re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().strip(" .!?,;:")).strip()


# -- low level ----------------------------------------------------------------


def _run(cmd: list[str], timeout: int = 25) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            creationflags=NOWIN,
        )
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def _powershell(script: Path, *args: str, timeout: int = 40) -> tuple[int, str]:
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / (
        "WindowsPowerShell/v1.0/powershell.exe"
    )
    return _run(
        [
            str(exe),
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            *args,
        ],
        timeout=timeout,
    )


_u32 = ctypes.WinDLL("user32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_VK_CONTROL, _VK_C, _VK_V, _VK_X, _KEYUP = 0x11, 0x43, 0x56, 0x58, 2

_u32.OpenClipboard.argtypes = [ctypes.c_void_p]
_u32.OpenClipboard.restype = ctypes.c_bool
_u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
_u32.SetClipboardData.restype = ctypes.c_void_p
_k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
_k32.GlobalAlloc.restype = ctypes.c_void_p
_k32.GlobalLock.argtypes = [ctypes.c_void_p]
_k32.GlobalLock.restype = ctypes.c_void_p
_k32.GlobalUnlock.argtypes = [ctypes.c_void_p]


def set_clipboard(text: str) -> bool:
    data = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(20):  # another app may hold the clipboard for a moment
        if _u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        _u32.EmptyClipboard()
        h = _k32.GlobalAlloc(_GMEM_MOVEABLE, len(data))
        if not h:
            return False
        p = _k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        _k32.GlobalUnlock(h)
        return bool(_u32.SetClipboardData(_CF_UNICODETEXT, h))
    finally:
        _u32.CloseClipboard()


def _combo(vk: int) -> None:
    _u32.keybd_event(_VK_CONTROL, 0, 0, 0)
    _u32.keybd_event(vk, 0, 0, 0)
    _u32.keybd_event(vk, 0, _KEYUP, 0)
    _u32.keybd_event(_VK_CONTROL, 0, _KEYUP, 0)
    time.sleep(0.15)


def paste_text(text: str) -> bool:
    """Type text into the focused window (clipboard paste: keeps any characters)."""
    if not set_clipboard(text):
        return False
    _combo(_VK_V)
    return True


def _resolve_app(what: str) -> str | None:
    w = re.sub(r"^(the|my|a)\s+", "", what.strip().strip(".").lower())
    w = re.sub(r"\s+(app|application|program|window)$", "", w)
    if w in APPS:
        return APPS[w]
    for alias in sorted(APPS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", w):
            return APPS[alias]
    return None


def _resolve_site(what: str) -> str | None:
    w = what.strip().strip(".").lower()
    w = re.sub(r"\s+(dot|point)\s+", ".", w)
    w = w.replace(" ", "")
    if not w:
        return None
    if w in SITES:
        return SITES[w]
    if re.fullmatch(r"(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?", w):
        return w if w.startswith("http") else "https://" + w
    return None


_SW_RESTORE = 9


def _focus_window(pid: int, timeout: float = 3.0) -> bool:
    """Bring the newest visible window of `pid` to the front (so typing lands there)."""
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(  # noqa: N806 - ctypes type
        ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
    )

    def each(hwnd, _lparam):
        owner = ctypes.c_ulong()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and _u32.IsWindowVisible(hwnd):
            n = _u32.GetWindowTextLengthW(hwnd)
            if n > 0 or _u32.IsWindowEnabled(hwnd):
                found.append(hwnd)
        return True

    deadline = time.time() + timeout
    while time.time() < deadline:
        found.clear()
        _u32.EnumWindows(proc(each), None)
        if found:
            hwnd = found[-1]
            _u32.ShowWindow(hwnd, _SW_RESTORE)
            _u32.SetForegroundWindow(hwnd)
            return True
        time.sleep(0.2)
    return False


def open_target(what: str) -> str | None:
    """Open an app or a web page. Returns a short name for the reply."""
    site = _resolve_site(what)
    if site:
        webbrowser.open(site)
        return site.split("//")[-1]
    app = _resolve_app(what)
    if app is None:
        return None
    pid = None
    if app.lower().endswith(".exe"):
        try:
            pid = subprocess.Popen(  # gives the pid, so the window can be focused
                [app], creationflags=NOWIN
            ).pid
        except OSError:
            pid = None
    if pid is None:
        if app.endswith(":") or app.endswith(".exe") or "/" in app:
            try:
                os.startfile(app)  # noqa: S606 - fixed list above, no user paths
            except OSError:
                _run(["cmd", "/c", "start", "", app])
        else:
            _run(["cmd", "/c", "start", "", app])
    else:
        _focus_window(pid)
    return what.strip().strip(".")


def close_target(what: str) -> str | None:
    app = _resolve_app(what)
    if app is None:
        return None
    name = Path(app).name
    if not name.lower().endswith(".exe"):
        return None
    _run(["taskkill", "/IM", name])
    return name[:-4]


# -- file search (for delete) -------------------------------------------------

_SEARCH = [
    Path.home() / "Desktop",
    Path.home() / "Downloads",
    Path.home() / "Documents",
    Path.home() / "Pictures",
    Path.home() / "Videos",
    Path.home() / "Music",
    Path("D:/"),
]

_GUARD = (
    Path(os.environ.get("SystemRoot", r"C:\Windows")),
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
)


def find_path(name: str) -> Path | None:
    raw = name.strip().strip('"').strip("'")
    if not raw or raw in (".", ".."):
        return None
    direct = Path(raw).expanduser()
    if direct.exists():
        return direct
    low = raw.lower()
    for base in _SEARCH:
        if not base.is_dir():
            continue
        shown = base / raw
        if shown.exists():
            return shown
        try:
            for entry in base.iterdir():  # case-insensitive, one level
                if low in entry.name.lower():
                    return entry
        except OSError:
            continue
    return None


def _safe_to_delete(p: Path) -> bool:
    try:
        p = p.resolve()
    except OSError:
        return False
    if p.parent == p:  # a drive root
        return False
    return not any(
        p == g or g in p.parents for g in _GUARD if str(g) not in ("", ".")
    )


# -- Wi-Fi / Bluetooth --------------------------------------------------------


def wifi_profiles() -> list[str]:
    code, out = _run(["netsh", "wlan", "show", "profiles"])
    if code != 0:
        return []
    return re.findall(r"All User Profile\s*:\s*(.+)", out)


def _wifi(text: str) -> str | None:
    low = text.lower()
    if "bluetooth" in low:
        return _bluetooth(low)

    if re.search(
        r"\b(status|connected|which network|what network|is it on|am i|is the|do i have)\b",
        low,
    ):
        code, out = _run(["netsh", "wlan", "show", "interfaces"])
        if code != 0 or "not running" in out.lower():
            return "Wi-Fi is off, sir."
        state = re.search(r"^\s*State\s*:\s*(\w+)", out, re.M)
        ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.M)
        if state and state.group(1).lower() == "connected" and ssid:
            return f"Wi-Fi is connected to {ssid.group(1).strip()}, sir."
        return "Wi-Fi is on but not connected, sir."

    if re.search(r"\b(disconnect|turn off|switch off|disable|stop)\b", low):
        code, out = _run(["netsh", "wlan", "disconnect"])
        if code == 0:
            return "Wi-Fi disconnected, sir."
        return "I could not disconnect Wi-Fi, sir."

    if re.search(r"\b(turn on|switch on|enable|start)\b", low):
        code, out = _powershell(SCRIPTS / "ultron_radio.ps1", "WiFi", "on")
        if code == 0 and "Denied" not in out and "Unspecified" not in out:
            return "Wi-Fi is on, sir."
        return "Windows would not let me turn Wi-Fi on, sir. Please use the tray."

    m = re.search(
        r"(?:to|with|on)?\s*(?:the\s+)?(?:wifi|wi-fi|wireless|network)\s+(?:called\s+|named\s+)?(.+)$",
        low,
    )
    name = _norm(m.group(1)) if m else ""
    name = re.sub(r"^(called|named|to)\s+", "", name)
    profiles = wifi_profiles()
    if not name and len(profiles) == 1:
        name = profiles[0]
    if name:
        hit = next((p for p in profiles if p.lower() == name), None) or next(
            (p for p in profiles if name in p.lower() or p.lower() in name), None
        )
        if hit:
            code, out = _run(["netsh", "wlan", "connect", f"name={hit}"])
            if code == 0 and "completed" in out.lower():
                return f"Connecting to {hit}, sir."
        return f"I have no saved Wi-Fi network called {name}, sir."
    if profiles:
        return "Which network, sir? I have " + ", ".join(profiles[:5]) + "."
    return "No Wi-Fi networks are saved on this PC, sir."


def _bluetooth(low: str) -> str | None:
    if re.search(r"\b(turn on|switch on|enable|start)\b", low):
        code, out = _powershell(SCRIPTS / "ultron_radio.ps1", "Bluetooth", "on")
        if code == 0 and "Denied" not in out and "Unspecified" not in out:
            return "Bluetooth is on, sir."
        return "Windows would not let me turn Bluetooth on, sir. Please use Settings."
    if re.search(r"\b(turn off|switch off|disable|stop)\b", low):
        code, out = _powershell(SCRIPTS / "ultron_radio.ps1", "Bluetooth", "off")
        if code == 0 and "Denied" not in out and "Unspecified" not in out:
            return "Bluetooth is off, sir."
        return "Windows would not let me turn Bluetooth off, sir. Please use Settings."
    if re.search(r"\b(settings|panel|open|connect)\b", low):
        os.startfile("ms-settings:bluetooth")  # noqa: S606 - fixed URI
        return "Opening Bluetooth settings, sir."
    code, out = _powershell(SCRIPTS / "ultron_radio.ps1", "Bluetooth", "")
    if code != 0:
        return "This PC has no Bluetooth radio, sir."
    state = "On" if re.search(r"\bOn$", out.strip(), re.M) else "Off"
    return f"Bluetooth is {state.lower()}, sir."


# -- the dispatcher -----------------------------------------------------------


def _write(text: str) -> str | None:
    target = None
    m = re.search(r"\s+(?:in|into|inside|on)\s+(?:the\s+)?(?P<app>[\w.+ ]+)$", text, re.I)
    if m:
        target = _resolve_app(m.group("app"))
        if target:
            text = text[: m.start()].strip()
    text = text.strip().strip('"').strip("'")
    if not text:
        return "What should I write, sir?"
    if target:
        open_target(target)
        time.sleep(1.6)  # let the window take focus
    if not paste_text(text):
        return "I could not reach the clipboard, sir."
    return f"Written, sir: {text[:60]}."


def try_action(text: str, dry: bool = False) -> str | None:
    """Run the PC command in `text`. None means: not a PC command."""
    t = _norm(text)
    if not t:
        return None
    low = t.lower()

    # "open notepad and write dear sir"
    m = _OPEN.match(t)
    if m:
        what = m.group("what")
        split = re.split(r"\s+and\s+(?:then\s+)?(?:write|type)\s+", what, maxsplit=1, flags=re.I)
        if len(split) == 2 and split[1].strip():
            opened = open_target(split[0])
            if opened is None:
                return None
            if dry:
                return f"[open {split[0]}] then [write {split[1]}]"
            time.sleep(1.6)
            paste_text(split[1].strip())
            return f"Opened {opened} and wrote your text, sir."
        if dry:
            return f"[open {what}]"
        name = open_target(what)
        return f"Opening {name}, sir." if name else None

    m = _CLOSE.match(t)
    if m:
        if dry:
            return f"[close {m.group('what')}]"
        name = close_target(m.group("what"))
        return f"Closed {name}, sir." if name else None

    if _RADIO.search(low) and not _WRITE.match(t):
        if dry:
            return f"[radio] {t}"
        wifi = bool(re.search(r"\bwi[\s\-]?fi\b|\bwireless\b", low))
        got = _wifi(low) if wifi else _bluetooth(low)
        return got

    m = _WRITE.match(t)
    if m:
        if dry:
            body = m.group("text")
            tail = re.search(
                r"\s+(?:in|into|inside|on)\s+(?:the\s+)?(?P<app>[\w.+ ]+)$", body, re.I
            )
            where = _resolve_app(tail.group("app")) if tail else None
            if where:
                body = body[: tail.start()].strip()
            return f"[write {body!r}] -> {where or 'focused window'}"
        return _write(m.group("text"))

    if _COPY.match(t):
        if not dry:
            _combo(_VK_C)
        return "Copied, sir."
    if _CUT.match(t):
        if not dry:
            _combo(_VK_X)
        return "Cut, sir."
    if _PASTE.match(t):
        if not dry:
            _combo(_VK_V)
        return "Pasted, sir."

    m = _DELETE.match(t)
    if m:
        name = m.group("name").strip().strip('"').strip("'")
        if dry:
            return f"[delete] {name}"
        p = find_path(name)
        if p is None:
            return f"I cannot find {name}, sir."
        if not _safe_to_delete(p):
            return f"I will not delete {p.name}, sir. It is a system item."
        kind = "folder" if p.is_dir() else "file"
        code, out = _powershell(SCRIPTS / "ultron_recycle.ps1", str(p))
        if code == 0:
            return f"Deleted the {kind} {p.name}, sir. It is in the Recycle Bin."
        log.warning("Delete failed for %s: %s", p, out.strip()[:200])
        return f"I could not delete {p.name}, sir."

    return None


def main() -> int:
    samples = [
        "open notepad",
        "open chrome",
        "open youtube",
        "open notepad and write dear sir, good morning",
        "write hello world in notepad",
        "copy that",
        "paste",
        "delete report.pdf",
        "connect to wifi home",
        "is the wifi on",
        "turn on bluetooth",
        "what is the weather in Lahore",
        "who are you",
    ]
    for s in samples:
        print(f"{s!r:60} -> {try_action(s, dry=True)}")
    return 0


if __name__ == "__main__":
    import sys

    if "--check" in sys.argv:
        raise SystemExit(main())
    print(try_action(" ".join(sys.argv[1:])))
