"""Execution Mode (v2.1.0): smooth multi-step cursor tasks.

User feedback: mouse only made a circle and stopped. This engine performs
real tasks with the cursor: screenshot -> locate (OCR/vision) -> smooth
tween move -> click/type -> verify -> next step. Ultra-short spoken step
updates, progress on the HUD core (agent_progress), stop anytime.
Confidential rule kept: WhatsApp/email sending stops before send and
asks; only the user's confirmation presses send.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from urllib.parse import quote_plus

from . import platform_auto
from .accounts import whatsapp_url
from .i18n import t


class StepFail(Exception):
    def __init__(self, step: str, reason: str):
        super().__init__(reason)
        self.step, self.reason = step, reason


class ExecutionEngine:
    def __init__(self, desktop, hub, logger, config_store, sleep=time.sleep):
        self.desktop, self.hub, self.logger = desktop, hub, logger
        self.config_store = config_store
        self._sleep = sleep

    # -- plumbing -----------------------------------------------------------
    def _cfg(self) -> dict:
        return self.config_store.get()

    def progress(self, message: str, speak: bool = False):
        self.hub.publish("log", {"level": "info", "message": f"🖱️ {message}"})
        self.hub.publish("agent_progress",
                         {"message": message, "speak": speak,
                          "task": "execution"})

    def _check_stop(self, step: str):
        d = self.desktop
        if d is not None and hasattr(d, "stopped") and d.stopped():
            raise StepFail(step, "stopped")

    def _step(self, name: str, fn, speak: bool = False):
        self._check_stop(name)
        self.progress(name, speak=speak)
        result = fn()
        if isinstance(result, dict) and result.get("success") is False:
            raise StepFail(name, str(result.get("reason")
                                     or result.get("reply") or "failed"))
        return result

    def _failure_shot(self) -> str | None:
        try:
            folder = Path.home() / "Pictures" / "JARVIS"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"task-failed-{int(time.time())}.png"
            res = self.desktop.save_screenshot(path)
            return str(path) if res.get("success") else None
        except Exception:  # noqa: BLE001
            return None

    def _run(self, name: str, fn, sir: str) -> dict:
        cfg = self._cfg()
        try:
            return fn()
        except StepFail as exc:
            if exc.reason == "stopped":
                return {"reply": t(cfg, "stopped", sir), "success": False,
                        "action": "execution", "data": {"step": exc.step}}
            shot = self._failure_shot()
            self.progress(f"Ruk gaya: {exc.step} — {exc.reason}", speak=True)
            return {"reply": f"{exc.step} par ruk gaya, {sir}: {exc.reason}"
                             + (f" Screenshot: {shot}" if shot else ""),
                    "success": False, "action": "execution",
                    "data": {"step": exc.step, "screenshot": shot}}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("execution task failed")
            return {"reply": f"Task fail ho gaya, {sir}: {exc}",
                    "success": False, "action": "execution", "data": {}}

    def _click_text(self, target: str, step: str):
        return self._step(step, lambda: self.desktop.click_target(target))

    # -- WhatsApp: open chat, type draft, STOP before send ------------------
    # Hardened v2.1.0 ("wo whatsapp pe message nahi kar raha"): prefer
    # WhatsApp Desktop app, else WhatsApp Web; wait for load; QR/login
    # detection; OCR search box -> type name -> click chat (multiple
    # matches ask); message box -> type -> screenshot-verify text;
    # confirmation -> click send/Enter -> verify. wa.me only as last
    # fallback, and JARVIS says so. Every step logged.
    def _whatsapp_open(self, cfg) -> str:
        desktop = platform_auto.launch_whatsapp_desktop(cfg)
        if desktop.get("success"):
            self.progress("WhatsApp Desktop app khol diya")
            return "desktop"
        self.progress(f"WhatsApp Desktop nahi mila ({desktop.get('reason')})"
                      " — WhatsApp Web khol raha hoon")
        web = platform_auto.open_external("https://web.whatsapp.com", cfg)
        if not web.get("success"):
            raise StepFail("WhatsApp kholna", web.get("reason") or "failed")
        return "web"

    def _whatsapp_qr_visible(self) -> bool:
        try:
            text = self.desktop.ocr_text().lower()
        except Exception:  # noqa: BLE001
            return False
        return any(k in text for k in
                   ("scan the qr", "link a device", "log in to whatsapp",
                    "use whatsapp on your computer", "qr code"))

    def whatsapp_type_draft(self, name: str, body: str, sir: str = "Sir",
                            phone: str = "") -> dict:
        cfg = self._cfg()

        def flow():
            self.progress(t(cfg, "executing", sir), speak=True)
            surface = self._step("WhatsApp khol raha hoon",
                                 lambda: {"success": True,
                                          "surface": self._whatsapp_open(cfg)})
            self._sleep(5.0 if surface.get("surface") == "web" else 3.5)
            if self._whatsapp_qr_visible():
                raise StepFail(
                    "WhatsApp login",
                    "QR code screen par hai — phone se scan karein "
                    "(WhatsApp, Settings, Linked devices), phir dobara bolein")
            # Search for the contact.
            search = self.desktop.click_target("Search")
            if search.get("success"):
                self.progress("Search box mila, naam likh raha hoon")
                self._step("Chat dhoond raha hoon",
                           lambda: self.desktop.type_text(name))
                self._sleep(1.5)
            else:
                self.progress("Search box OCR se nahi mila — chat list "
                              "mein direct dhoond raha hoon")
            # Multiple matches -> ask instead of guessing.
            matches = []
            if hasattr(self.desktop, "locate_all_text"):
                try:
                    matches = self.desktop.locate_all_text(name)
                except Exception:  # noqa: BLE001
                    matches = []
            # Chat-list hit + open-chat header can both show the name;
            # only treat as ambiguous when 3+ distinct spots match.
            if len(matches) >= 3:
                return {"reply": f"'{name}' naam ki {len(matches)} chats "
                                 f"milin, {sir}. Poora naam bolein taake "
                                 "ghalat chat na khule.",
                        "success": False, "action": "whatsapp_ambiguous",
                        "data": {"matches": len(matches)}}
            hit = self.desktop.click_target(name)
            if not hit.get("success"):
                if phone:
                    self.progress("Chat click nahi hua — wa.me fallback "
                                  "use kar raha hoon (aakhri rasta)")
                    self._step("Chat direct khol raha hoon (wa.me fallback)",
                               lambda: platform_auto.open_external(
                                   whatsapp_url(phone), cfg))
                    self._sleep(4.0)
                    if self._whatsapp_qr_visible():
                        raise StepFail(
                            "WhatsApp login",
                            "QR code screen par hai — phone se scan karein, "
                            "phir dobara bolein")
                else:
                    raise StepFail(
                        f"{name} ki chat kholna",
                        f"'{name}' chat list mein nahi mila. Naam check "
                        "karein ya Settings, Accounts, Contacts mein "
                        "phone number add karein")
            else:
                self.progress(f"{name} ki chat khul gayi")
            self._sleep(0.9)
            box = self.desktop.click_target("Type a message")
            if not box.get("success"):
                box = self.desktop.click_target("Message")
            if not box.get("success"):
                size = self.desktop.screen_size()
                if not size:
                    raise StepFail("Message box", "screen size nahi mila")
                self.progress("Message box OCR se nahi mila — neeche "
                              "wali jagah click kar raha hoon")
                self._step("Message box par click",
                           lambda: self.desktop.click(
                               int(size[0] * 0.55), int(size[1] * 0.94)))
            self._step("Message likh raha hoon",
                       lambda: self.desktop.type_text(body))
            self._sleep(0.6)
            # Verify the typed text is actually on screen.
            verified = False
            try:
                screen_text = self.desktop.ocr_text().lower()
                probe = " ".join(body.lower().split()[:3])
                verified = bool(probe) and probe in screen_text
            except Exception:  # noqa: BLE001
                verified = False
            self.progress("Message screen par verify ho gaya" if verified
                          else "Message likha, OCR verify nahi ho saka "
                               "(text chota/Urdu ho sakta hai)")
            return {"reply": t(cfg, "confirm_send", sir)
                             + f"\n\n\"{body}\"",
                    "success": False, "action": "whatsapp_cursor_draft",
                    "needs_confirmation": True,
                    "data": {"draft": body, "to": name,
                             "verified_on_screen": verified,
                             "surface": surface.get("surface")}}

        return self._run("whatsapp", flow, sir)

    def whatsapp_press_send(self, sir: str = "Sir",
                            body: str = "") -> dict:
        """Only ever called after explicit user confirmation."""
        cfg = self._cfg()

        def flow():
            sent = self.desktop.click_target("Send")
            if sent.get("success"):
                self.progress("Send button click kar diya")
            else:
                self.progress("Send button nahi mila — Enter dabaa raha hoon")
                self._step("Send dabaa raha hoon",
                           lambda: self.desktop.press("enter"))
            self._sleep(1.0)
            verified = False
            if body:
                try:
                    screen_text = self.desktop.ocr_text().lower()
                    probe = " ".join(body.lower().split()[:3])
                    verified = bool(probe) and probe in screen_text
                except Exception:  # noqa: BLE001
                    verified = False
            self.progress("Message chat mein nazar aa gaya" if verified
                          else "Send kar diya, OCR verify nahi ho saka")
            return {"reply": t(cfg, "sent", sir), "success": True,
                    "action": "whatsapp_cursor_send",
                    "data": {"verified_on_screen": verified}}

        return self._run("whatsapp_send", flow, sir)

    # -- WhatsApp CALL via cursor (confirm before calling) -----------------
    def whatsapp_call(self, name: str, video: bool = False,
                      sir: str = "Sir", phone: str = "") -> dict:
        cfg = self._cfg()

        def flow():
            self.progress(t(cfg, "executing", sir), speak=True)
            self._step("WhatsApp khol raha hoon",
                       lambda: {"success": True,
                                "surface": self._whatsapp_open(cfg)})
            self._sleep(4.0)
            if self._whatsapp_qr_visible():
                raise StepFail("WhatsApp login",
                               "QR code screen par hai — phone se scan "
                               "karein, phir dobara bolein")
            search = self.desktop.click_target("Search")
            if search.get("success"):
                self._step("Chat dhoond raha hoon",
                           lambda: self.desktop.type_text(name))
                self._sleep(1.5)
            hit = self.desktop.click_target(name)
            if not hit.get("success"):
                if phone:
                    self._step("Chat direct khol raha hoon (wa.me fallback)",
                               lambda: platform_auto.open_external(
                                   whatsapp_url(phone), cfg))
                    self._sleep(4.0)
                else:
                    raise StepFail(f"{name} ki chat kholna",
                                   f"'{name}' chat list mein nahi mila")
            self._sleep(0.9)
            label = "Video call" if video else "Voice call"
            found = None
            if hasattr(self.desktop, "locate"):
                found = self.desktop.locate(label) or \
                    self.desktop.locate("Call")
            if not found:
                raise StepFail(
                    "Call button dhoondna",
                    f"{name} ki chat khul gayi lekin {label} button OCR "
                    "se nahi mila — screen par dekh kar bataein kahan hai")
            self.progress(f"{label} button mil gaya — call se pehle "
                          "confirmation chahiye")
            return {"reply": f"{name} ko WhatsApp "
                             f"{'video ' if video else ''}call karun, {sir}?",
                    "success": False, "action": "whatsapp_call_confirm",
                    "needs_confirmation": True,
                    "data": {"to": name, "video": video,
                             "x": found["x"], "y": found["y"]}}

        return self._run("whatsapp_call", flow, sir)

    def whatsapp_press_call(self, x: float, y: float, name: str = "",
                            sir: str = "Sir") -> dict:
        cfg = self._cfg()

        def flow():
            self._step("Call button dabaa raha hoon",
                       lambda: self.desktop.click(x, y))
            self._sleep(2.0)
            return {"reply": f"{name} ko call mil rahi hai, {sir}."
                             if name else f"Call mil rahi hai, {sir}.",
                    "success": True, "action": "whatsapp_call", "data": {}}

        return self._run("whatsapp_press_call", flow, sir)

    # -- Go to any site/app BY CURSOR + verify (Gmail example) -------------
    _VERIFY_WORDS = {
        "gmail": ("inbox", "compose", "primary"),
        "youtube": ("search", "home", "subscriptions"),
        "whatsapp": ("chats", "search", "type a message"),
        "facebook": ("home", "watch", "marketplace"),
        "github": ("repositories", "pull requests", "issues"),
    }

    def go_to(self, target: str, url: str = "", sir: str = "Sir") -> dict:
        cfg = self._cfg()
        name = target.strip().lower()

        def flow():
            self.progress(t(cfg, "executing", sir), speak=True)
            if url:
                # Open browser, click address bar (Ctrl+L), type, Enter —
                # visible cursor work, not a silent background open.
                launched = platform_auto.launch_app("chrome", cfg)
                if not launched.get("success"):
                    launched = platform_auto.launch_app("edge", cfg)
                if not launched.get("success"):
                    self._step("Browser khol raha hoon",
                               lambda: platform_auto.open_url(url, cfg))
                else:
                    self._sleep(2.5)
                    size = self.desktop.screen_size()
                    if size:
                        self._step("Address bar par click",
                                   lambda: self.desktop.click(
                                       int(size[0] * 0.4), int(size[1] * 0.045)))
                    self._step("Address bar select",
                               lambda: self.desktop.hotkey("ctrl", "l"))
                    self._step(f"{url} likh raha hoon",
                               lambda: self.desktop.type_text(url))
                    self._step("Enter dabaa raha hoon",
                               lambda: self.desktop.press("enter"))
                self._sleep(4.0)
            else:
                self._step(f"{target} khol raha hoon",
                           lambda: platform_auto.launch_app(name, cfg))
                self._sleep(2.5)
            # Screenshot + OCR verify we actually arrived.
            verified, seen = False, ""
            try:
                seen = self.desktop.ocr_text().lower()
                words = self._VERIFY_WORDS.get(name, (name,))
                verified = any(w in seen for w in words)
            except Exception:  # noqa: BLE001
                verified = False
            self.progress(f"{target} khul gaya, screen par verify ho gaya"
                          if verified else
                          f"{target} khola, OCR verify nahi ho saka")
            if name == "gmail" and any(k in seen for k in
                                       ("sign in", "choose an account")):
                return {"reply": f"Gmail khul gaya, {sir} — sign-in screen "
                                 "hai. Password aap khud likhein, main kabhi "
                                 "nahi likhta.", "success": True,
                        "action": "go_to_cursor",
                        "data": {"target": target, "verified": verified,
                                 "login_needed": True}}
            return {"reply": f"{target} khol diya, {sir}."
                             + ("" if verified else
                                " Screen dekh kar confirm kar lein."),
                    "success": True, "action": "go_to_cursor",
                    "data": {"target": target, "verified": verified}}

        return self._run("go_to", flow, sir)

    # -- Browser search + click first result --------------------------------
    def browser_search(self, query: str, open_first: bool = False,
                       sir: str = "Sir") -> dict:
        cfg = self._cfg()

        def flow():
            self.progress(t(cfg, "executing", sir), speak=True)
            url = f"https://www.google.com/search?q={quote_plus(query)}"
            self._step("Chrome mein search kar raha hoon",
                       lambda: platform_auto.open_url(url, cfg))
            self._sleep(3.0)
            if open_first:
                words = " ".join(query.split()[:3])
                hit = self.desktop.click_target(words)
                if not hit.get("success"):
                    raise StepFail(
                        "Pehla result kholna",
                        f"search khul gayi lekin '{words}' result click nahi hua")
                return {"reply": f"Pehla result khol diya, {sir}.",
                        "success": True, "action": "browser_search",
                        "data": {"query": query}}
            return {"reply": f"'{query}' search kar diya, {sir}.",
                    "success": True, "action": "browser_search",
                    "data": {"query": query}}

        return self._run("browser_search", flow, sir)

    # -- YouTube via cursor ---------------------------------------------------
    def youtube_play(self, query: str, sir: str = "Sir") -> dict:
        cfg = self._cfg()

        def flow():
            self.progress(t(cfg, "executing", sir), speak=True)
            url = ("https://www.youtube.com/results?search_query="
                   + quote_plus(query))
            self._step("YouTube khol raha hoon",
                       lambda: platform_auto.open_url(url, cfg))
            self._sleep(3.5)
            words = " ".join(query.split()[:4])
            hit = self.desktop.click_target(words)
            if not hit.get("success"):
                raise StepFail("Video click karna",
                               f"results khul gaye lekin '{words}' click nahi hua")
            return {"reply": f"'{query}' chala diya, {sir}.",
                    "success": True, "action": "youtube_cursor",
                    "data": {"query": query}}

        return self._run("youtube", flow, sir)

    # -- Notepad / Word dictation --------------------------------------------
    def type_in_app(self, app: str, text: str, save_as: str = "",
                    sir: str = "Sir") -> dict:
        cfg = self._cfg()

        def flow():
            self.progress(t(cfg, "executing", sir), speak=True)
            self._step(f"{app.capitalize()} khol raha hoon",
                       lambda: platform_auto.launch_app(app, cfg))
            self._sleep(2.0)
            size = self.desktop.screen_size()
            if size:
                self._step("Page par click",
                           lambda: self.desktop.click(
                               int(size[0] * 0.5), int(size[1] * 0.45)))
            self._step("Likh raha hoon",
                       lambda: self.desktop.type_text(text))
            if save_as:
                self._step("Save kar raha hoon",
                           lambda: self.desktop.hotkey("ctrl", "s"))
                self._sleep(1.0)
                self._step("File name likh raha hoon",
                           lambda: self.desktop.type_text(save_as))
                self._step("Save confirm",
                           lambda: self.desktop.press("enter"))
            return {"reply": t(cfg, "done", sir), "success": True,
                    "action": "type_in_app", "data": {"app": app}}

        return self._run("type_in_app", flow, sir)

    # -- Open file / folder by name -------------------------------------------
    def open_file(self, name: str, sir: str = "Sir") -> dict:
        cfg = self._cfg()
        key = name.strip().lower()
        folders = {"documents": Path.home() / "Documents",
                   "downloads": Path.home() / "Downloads",
                   "desktop": Path.home() / "Desktop",
                   "pictures": Path.home() / "Pictures"}
        target: Path | None = folders.get(key)
        if target is None:
            for root in folders.values():
                if not root.exists():
                    continue
                for path in root.rglob("*"):
                    if key in path.name.lower():
                        target = path
                        break
                if target:
                    break
        if target is None or not target.exists():
            return {"reply": f"'{name}' nahi mila, {sir} — Documents, "
                             "Downloads, Desktop check kar liye.",
                    "success": False, "action": "open_file", "data": {}}

        def flow():
            self._step(f"{target.name} khol raha hoon",
                       lambda: platform_auto.open_external(
                           target.as_uri(), cfg)
                       if platform_auto.IS_WINDOWS else
                       {"success": _open_path(target)})
            return {"reply": f"{target.name} khol diya, {sir}.",
                    "success": True, "action": "open_file",
                    "data": {"path": str(target)}}

        return self._run("open_file", flow, sir)

    # -- Generic LLM-planned steps ---------------------------------------------
    def run_steps(self, steps: list[dict], sir: str = "Sir",
                  max_steps: int = 12) -> dict:
        cfg = self._cfg()
        allowed = {"click_text", "type", "press", "hotkey", "scroll",
                   "wait", "open_url", "move_to"}

        def flow():
            self.progress(t(cfg, "executing", sir), speak=True)
            done = []
            for i, step in enumerate(steps[:max_steps], 1):
                action = str(step.get("action") or "").strip()
                if action not in allowed:
                    raise StepFail(f"Step {i}", f"unknown action '{action}'")
                label = f"Step {i}: {action}"
                if action == "click_text":
                    self._click_text(str(step.get("target") or ""), label)
                elif action == "type":
                    text = str(step.get("text") or "")
                    if any(w in text.lower() for w in
                           ("password", "otp")):
                        raise StepFail(label, "password/OTP kabhi type nahi karta")
                    self._step(label, lambda: self.desktop.type_text(text))
                elif action == "press":
                    self._step(label, lambda: self.desktop.press(
                        str(step.get("key") or "enter")))
                elif action == "hotkey":
                    keys = [str(k) for k in step.get("keys") or []]
                    self._step(label, lambda: self.desktop.hotkey(*keys))
                elif action == "scroll":
                    amount = int(step.get("amount") or -5)
                    self._step(label, lambda: self.desktop.scroll(amount))
                elif action == "wait":
                    self._sleep(min(10.0, float(step.get("seconds") or 1)))
                elif action == "open_url":
                    url = str(step.get("url") or "")
                    self._step(label, lambda: platform_auto.open_url(url, cfg))
                elif action == "move_to":
                    self._step(label, lambda: self.desktop.move_to(
                        float(step.get("x") or 0), float(step.get("y") or 0)))
                done.append(action)
                self._sleep(0.4)
            return {"reply": t(cfg, "done", sir), "success": True,
                    "action": "execution_steps", "data": {"steps": done}}

        return self._run("steps", flow, sir)


def _open_path(path: Path) -> bool:
    try:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(path)], close_fds=True)
        return True
    except Exception:  # noqa: BLE001
        return False
