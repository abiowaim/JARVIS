"""Windows desktop automation layer with safe non-Windows degradation."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32" or os.name == "nt"

# Allowlisted applications: friendly name -> candidate executables / shell targets.
APP_ALLOWLIST: dict[str, list[str]] = {
    "chrome": ["chrome.exe", "chrome", "google-chrome"],
    "edge": ["msedge.exe", "msedge"],
    "firefox": ["firefox.exe", "firefox"],
    "vscode": ["code.exe", "code"],
    "code": ["code.exe", "code"],
    "terminal": ["wt.exe", "WindowsTerminal.exe"],
    "cmd": ["cmd.exe"],
    "powershell": ["powershell.exe", "pwsh.exe", "pwsh"],
    "spotify": ["Spotify.exe", "spotify"],
    "calculator": ["calc.exe", "CalculatorApp.exe"],
    "notepad": ["notepad.exe"],
    "explorer": ["explorer.exe"],
    "word": ["WINWORD.EXE"],
    "excel": ["EXCEL.EXE"],
    "discord": ["Discord.exe", "discord"],
    "steam": ["steam.exe", "steam"],
    "whatsapp": ["WhatsApp.exe", "WhatsApp"],
}

VK_CODES = {
    "media_play_pause": 0xB3, "media_next": 0xB0, "media_prev": 0xB1, "media_stop": 0xB2,
    "volume_up": 0xAF, "volume_down": 0xAE, "volume_mute": 0xAD,
}


def _fail(reason: str) -> dict:
    return {"success": False, "reason": reason}


def _gate(config: dict | None) -> dict | None:
    privacy = (config or {}).get("privacy", {})
    if config is not None and not (privacy.get("desktop_automation") or privacy.get("full_control")):
        return _fail("Desktop automation is disabled. Enable Full control in Settings, Privacy to allow it.")
    return None


def close_app(name: str, config: dict | None = None) -> dict:
    """Gracefully close an allowlisted app (taskkill without /F asks the app
    to close, so unsaved-work prompts still appear). Caller confirms first."""
    key = (name or "").strip().lower()
    key = key.replace("visual studio code", "vscode").replace("google chrome", "chrome") \
             .replace("microsoft edge", "edge").replace("file explorer", "explorer")
    if key not in APP_ALLOWLIST:
        return _fail(f"'{name}' is not in the application allowlist.")
    gated = _gate(config)
    if gated:
        return gated
    if not IS_WINDOWS:
        return _fail("Closing apps is only available on Windows.")
    exe = APP_ALLOWLIST[key][0]
    try:
        proc = subprocess.run(["taskkill", "/IM", exe], capture_output=True, text=True, timeout=15)
    except Exception as exc:  # noqa: BLE001
        return _fail(f"Could not close {key}: {exc}")
    if proc.returncode != 0:
        return _fail(f"{key} doesn't appear to be running, or Windows refused to close it.")
    return {"success": True, "app": key}


def discover_apps() -> list[dict]:
    """Discover installed apps: Start Menu shortcuts, registry App Paths, PATH."""
    apps: dict[str, dict] = {}
    if IS_WINDOWS:
        roots = []
        for env in ("ProgramData", "APPDATA"):
            base = os.environ.get(env)
            if base:
                roots.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        for root in roots:
            if root.exists():
                for lnk in root.rglob("*.lnk"):
                    apps.setdefault(lnk.stem.lower(), {"name": lnk.stem, "path": str(lnk), "source": "start_menu"})
        try:
            import winreg  # type: ignore

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths")
                except OSError:
                    continue
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(key, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        with winreg.OpenKey(key, sub) as sk:
                            path, _ = winreg.QueryValueEx(sk, None)
                        apps.setdefault(sub.lower(), {"name": sub, "path": path, "source": "app_paths"})
                    except OSError:
                        continue
        except ImportError:
            pass
    for name, candidates in APP_ALLOWLIST.items():
        for cand in candidates:
            found = shutil.which(cand)
            if found:
                apps.setdefault(name, {"name": name, "path": found, "source": "path"})
                break
    return sorted(apps.values(), key=lambda a: a["name"].lower())


def launch_app(name: str, config: dict | None = None) -> dict:
    key = (name or "").strip().lower()
    if key not in APP_ALLOWLIST:
        return _fail(f"'{name}' is not in the application allowlist.")
    gated = _gate(config)
    if gated:
        return gated
    if not IS_WINDOWS:
        return _fail("Application launching is only available on Windows.")
    # Prefer discovered Start Menu / App Paths entries, then PATH, then shell start.
    target = None
    for app in discover_apps():
        if app["name"].lower() in (key, *[c.lower() for c in APP_ALLOWLIST[key]]):
            target = app["path"]
            break
    if not target:
        for cand in APP_ALLOWLIST[key]:
            target = shutil.which(cand)
            if target:
                break
    try:
        if target:
            if target.lower().endswith(".lnk"):
                os.startfile(target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([target], close_fds=True)
        else:
            # Last resort: let Windows shell resolve registered app names.
            subprocess.Popen(["cmd", "/c", "start", "", APP_ALLOWLIST[key][0]], close_fds=True)
    except Exception as exc:  # noqa: BLE001
        return _fail(f"Could not launch {key}: {exc}")
    return {"success": True, "app": key, "target": target or APP_ALLOWLIST[key][0]}


def open_url(url: str, config: dict | None = None) -> dict:
    gated = _gate(config)
    if gated:
        return gated
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if IS_WINDOWS:
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return {"success": True, "url": url}
        except Exception as exc:  # noqa: BLE001
            return _fail(f"Could not open URL: {exc}")
    return _fail("Opening URLs in the default browser is only available on Windows.")


def send_media_key(action: str, config: dict | None = None) -> dict:
    if action not in VK_CODES:
        return _fail(f"Unknown media action '{action}'.")
    gated = _gate(config)
    if gated:
        return gated
    if not IS_WINDOWS:
        return _fail("Media/volume keys are only available on Windows.")
    try:
        import ctypes

        vk = VK_CODES[action]
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
    except Exception as exc:  # noqa: BLE001
        return _fail(f"Media key failed: {exc}")
    return {"success": True, "action": action}


def set_volume(percent: int, config: dict | None = None) -> dict:
    percent = max(0, min(100, int(percent)))
    gated = _gate(config)
    if gated:
        return gated
    if not IS_WINDOWS:
        return _fail("Volume control is only available on Windows.")
    try:
        import ctypes

        # Windows volume keys step ~2%: mute-off via down-to-zero then step up.
        for _ in range(50):
            ctypes.windll.user32.keybd_event(VK_CODES["volume_down"], 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK_CODES["volume_down"], 0, 2, 0)
        for _ in range(round(percent / 2)):
            ctypes.windll.user32.keybd_event(VK_CODES["volume_up"], 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK_CODES["volume_up"], 0, 2, 0)
    except Exception as exc:  # noqa: BLE001
        return _fail(f"Volume set failed: {exc}")
    return {"success": True, "volume_percent": percent}


def power_action(action: str, config: dict | None = None) -> dict:
    """lock/sleep/restart/shutdown. Caller must have obtained confirmation."""
    gated = _gate(config)
    if gated:
        return gated
    if not IS_WINDOWS:
        return _fail(f"'{action}' is only available on Windows.")
    commands = {
        "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
        "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
        "restart": ["shutdown.exe", "/r", "/t", "5"],
        "shutdown": ["shutdown.exe", "/s", "/t", "5"],
    }
    if action not in commands:
        return _fail(f"Unknown power action '{action}'.")
    try:
        subprocess.Popen(commands[action], close_fds=True)
    except Exception as exc:  # noqa: BLE001
        return _fail(f"{action} failed: {exc}")
    return {"success": True, "action": action}


def find_whatsapp_desktop() -> str | None:
    """WhatsApp Desktop install path (Start Menu / App Paths / PATH /
    Microsoft Store app folder), or None. User's WhatsApp is connected —
    prefer the desktop app over WhatsApp Web (v2.1.0 hardening)."""
    if not IS_WINDOWS:
        return None
    for app in discover_apps():
        if app["name"].lower() in ("whatsapp", "whatsapp.exe"):
            return app["path"]
    local = os.environ.get("LOCALAPPDATA") or ""
    candidates = [
        Path(local) / "WhatsApp" / "WhatsApp.exe",
        Path(local) / "Microsoft" / "WindowsApps" / "WhatsApp.exe",
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return shutil.which("WhatsApp.exe")


def launch_whatsapp_desktop(config: dict | None = None) -> dict:
    gated = _gate(config)
    if gated:
        return gated
    target = find_whatsapp_desktop()
    if not target:
        return _fail("WhatsApp Desktop app not installed.")
    try:
        if target.lower().endswith(".lnk"):
            os.startfile(target)  # type: ignore[attr-defined]
        else:
            subprocess.Popen([target], close_fds=True)
    except Exception as exc:  # noqa: BLE001
        return _fail(f"Could not launch WhatsApp Desktop: {exc}")
    return {"success": True, "app": "whatsapp", "target": target}


def set_brightness(percent: int, config: dict | None = None) -> dict:
    percent = max(0, min(100, int(percent)))
    gated = _gate(config)
    if gated:
        return gated
    if not IS_WINDOWS:
        return _fail("Brightness control is only available on Windows.")
    try:
        cmd = ("(Get-WmiObject -Namespace root/WMI "
               "-Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,"
               f"{percent})")
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True, text=True, timeout=20)
        if proc.returncode != 0:
            return _fail("Brightness change refused — external monitors "
                         "often don't support it; laptop screen should.")
    except Exception as exc:  # noqa: BLE001
        return _fail(f"Brightness failed: {exc}")
    return {"success": True, "brightness_percent": percent}


def read_clipboard() -> str:
    try:
        import pyperclip  # type: ignore
        return str(pyperclip.paste() or "")
    except Exception:
        pass
    if IS_WINDOWS:
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                capture_output=True, text=True, timeout=10)
            return proc.stdout.strip()
        except Exception:
            return ""
    return ""


def open_external(url: str, config: dict | None = None) -> dict:
    """Open an https/tel/whatsapp link in the default app (gated)."""
    gated = _gate(config)
    if gated:
        return gated
    if not url.startswith(("https://", "http://", "tel:", "whatsapp://")):
        return _fail("That link type isn't allowed.")
    if IS_WINDOWS:
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return {"success": True, "url": url}
        except Exception as exc:  # noqa: BLE001
            return _fail(f"Could not open link: {exc}")
    return _fail("Opening links is only available on Windows.")
