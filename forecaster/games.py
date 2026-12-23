"""Is a game running? Looks only at programs with a visible window, so launchers in the tray and wallpapers do not count."""
import ctypes
import sys
from ctypes import wintypes
from pathlib import PureWindowsPath

from . import config


def looks_like_a_game(path, known=()):
    p = PureWindowsPath(path)
    low = str(p).lower()
    if p.name.lower() in config.NOT_GAMES or any(part in low for part in config.NOT_GAME_FOLDERS):
        return False
    return low in known or p.name.lower() in config.EXTRA_GAMES or any(part in low for part in config.GAME_FOLDERS)


def known_games():
    """Games Windows itself has recognised on this PC (the Game Bar list). Read only, never saved."""
    import winreg
    found, root = set(), r"System\GameConfigStore\Children"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root) as top:
            for i in range(winreg.QueryInfoKey(top)[0]):
                try:
                    with winreg.OpenKey(top, winreg.EnumKey(top, i)) as k:
                        found.add(str(winreg.QueryValueEx(k, "MatchedExeFullPath")[0]).lower())
                except OSError:
                    continue
    except OSError:
        pass
    return found


def programs_with_windows():
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype, kernel.OpenProcess.argtypes = wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    pids, paths = set(), set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(pid.value)
        return True

    user.EnumWindows(each, 0)
    for pid in pids:
        h = kernel.OpenProcess(0x1000, False, pid)      # may only ask for basic information
        if h:
            text, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if kernel.QueryFullProcessImageNameW(h, 0, text, ctypes.byref(size)):
                paths.add(text.value)
            kernel.CloseHandle(h)
    return paths


def full_screen_3d():
    """Windows' own answer to "is a full-screen 3D program running?"."""
    state = ctypes.c_int()
    return ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value == 3


def running():
    """The name of a running game, or None."""
    if sys.platform != "win32":
        return None
    known = known_games()
    for path in sorted(programs_with_windows()):
        if looks_like_a_game(path, known):
            return PureWindowsPath(path).stem
    return "a full-screen 3D program" if full_screen_3d() else None
