"""FastAPI application: REST + WebSocket surface for JARVIS."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import psutil
from fastapi import FastAPI, File, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import platform_auto
from .accounts import load_password, password_storage_kind, store_password
from .commands import CommandRouter
from .diagnostics import run_diagnostics
from .services import FAST_MODEL, RECOMMENDED_MODEL, TOOL_SCHEMA, ULTRA_FAST_MODEL, OllamaClient, WeatherService
from .state import (ConfigStore, Database, EventHub, build_system_prompt,
                    default_data_dir, setup_logging, telemetry)
from .vision import VisionService, classify_gesture, vision_status
from .agent import TaskAgent
from .lecture import generate_lecture, save_lecture_notes
from .screen import ScreenService
from .voice import VoiceService

VERSION = "2.1.0"


class CommandRequest(BaseModel):
    text: str
    confirm: bool = False
    speaker_matched: bool | None = None


class MemoryIn(BaseModel):
    content: str
    category: str = "general"
    pinned: bool = False


class NoteIn(BaseModel):
    content: str
    title: str = ""
    category: str = "general"
    pinned: bool = False


class ReminderIn(BaseModel):
    text: str
    due_at: str


class TodoIn(BaseModel):
    text: str
    priority: str = "normal"
    done: bool = False


class ChatIn(BaseModel):
    messages: list[dict] = Field(default_factory=list)
    message: str | None = None
    model: str | None = None
    tools: bool = False


class PullIn(BaseModel):
    model: str | None = None
    consent: bool = False


class SpeakIn(BaseModel):
    text: str


class PiperDownloadIn(BaseModel):
    voice: str | None = None


class GestureIn(BaseModel):
    landmarks: list[Any]


def create_app(data_dir: str | Path | None = None, token: str | None = None,
               ollama_transport=None, weather_transport=None) -> FastAPI:
    data_path = Path(data_dir).expanduser() if data_dir else default_data_dir()
    data_path.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(data_path)
    config_store = ConfigStore(data_path)
    db = Database(data_path)
    hub = EventHub()
    ollama = OllamaClient(config_store, transport=ollama_transport)
    weather = WeatherService(data_path, config_store, transport=weather_transport)
    voice = VoiceService(config_store, logger)
    vision = VisionService(hub, logger)
    agent = TaskAgent(db, config_store, hub, ollama, logger)
    screen = ScreenService(config_store, hub, ollama, logger)
    desktop = None
    try:
        from .desktop import DesktopController
        desktop = DesktopController(logger, hub=hub, config_store=config_store)
        agent.desktop = desktop  # chess/meeting on HIS screen with HIS mouse
    except Exception:  # noqa: BLE001 - desktop control degrades gracefully
        logger.exception("desktop controller unavailable")
    from .security import SecurityService
    security = SecurityService(config_store, hub, logger)
    router = CommandRouter(db, config_store, hub, ollama, weather, logger,
                           agent=agent, screen=screen, desktop=desktop,
                           security=security)
    auth_token = token or secrets.token_urlsafe(24)

    async def reminder_checker():
        while True:
            try:
                for table, item in db.due_items():
                    db.update(table, item["id"], {"done": 1})
                    kind = "reminder" if table == "reminders" else "timer"
                    label = item.get("text") or item.get("label") or kind
                    hub.publish(kind, {"id": item["id"], "text": label, "item": item})
                    hub.publish("log", {"level": "info", "message": f"{kind.capitalize()} fired: {label}"})
                    logger.info("%s fired id=%s", kind, item["id"])
            except Exception:  # noqa: BLE001
                logger.exception("reminder checker error")
            await asyncio.sleep(1.0)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(reminder_checker())
        voice.preload_background()  # daemon thread; never blocks startup/health
        if screen.enabled():
            screen.start_watch()  # opt-in Screen Watch (local-only)
        asyncio.create_task(ollama.preload())  # warm AI model if present
        logger.info("JARVIS backend started (data dir: %s)", data_path)
        hub.publish("log", {"level": "info", "message": "JARVIS backend online."})
        try:
            yield
        finally:
            task.cancel()
            vision.stop()
            screen.stop_watch()
            logger.info("JARVIS backend stopped")

    app = FastAPI(title="J.A.R.V.I.S.", version=VERSION, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1", "http://localhost", "null"],
                       allow_methods=["*"], allow_headers=["*"])
    app.state.data_dir = data_path
    app.state.token = auth_token
    app.state.config_store = config_store
    app.state.db = db
    app.state.hub = hub
    app.state.ollama = ollama
    app.state.weather = weather
    app.state.router = router
    app.state.agent = agent
    app.state.screen = screen
    app.state.security = security
    app.state.voice = voice
    app.state.logger = logger

    def authorised(request: Request) -> bool:
        supplied = request.headers.get("x-jarvis-token") or request.query_params.get("token")
        return bool(supplied) and secrets.compare_digest(supplied, auth_token)

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        if request.url.path in ("/health",) or request.method == "OPTIONS":
            return await call_next(request)
        if request.url.path.startswith("/api/") and not authorised(request):
            return JSONResponse({"detail": "unauthorised: missing or invalid X-Jarvis-Token"}, status_code=401)
        return await call_next(request)

    # ---- health / telemetry -------------------------------------------------
    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "jarvis-backend", "version": VERSION}

    @app.get("/api/telemetry")
    async def get_telemetry():
        return telemetry()

    @app.get("/api/apps")
    async def list_apps():
        return {"apps": platform_auto.discover_apps(), "allowlist": sorted(platform_auto.APP_ALLOWLIST),
                "windows": platform_auto.IS_WINDOWS}

    # ---- config -------------------------------------------------------------
    @app.get("/api/config")
    async def get_config():
        return config_store.get()

    @app.put("/api/config")
    async def put_config(patch: dict):
        patch = dict(patch or {})
        acc = patch.get("accounts")
        if isinstance(acc, dict) and "email_password" in acc:
            pw = str(acc.pop("email_password") or "")
            address = str(acc.get("email_address")
                          or config_store.get().get("accounts", {}).get("email_address") or "")
            if pw and pw != "********":
                # Prefer Windows Credential Manager; config only as fallback.
                if store_password(address, pw) == "config":
                    acc["email_password"] = pw
                else:
                    acc["email_password"] = ""
            # empty/masked password in a settings save never erases the stored one
        # Full control master toggle cascades to every permission.
        privacy = patch.get("privacy")
        if isinstance(privacy, dict) and "full_control" in privacy:
            on = bool(privacy["full_control"])
            privacy.update({"full_control": on, "desktop_automation": on,
                            "camera_permission": on, "microphone_permission": on})
            patch["camera"] = {**(patch.get("camera") or {}), "enabled": on}
        updated = config_store.update(patch)
        hub.publish("config", {"updated": True})
        return updated

    # ---- accounts (email + contacts) ---------------------------------------
    @app.get("/api/accounts")
    async def get_accounts():
        cfg = config_store.get()
        acc = dict(cfg.get("accounts", {}))
        address = str(acc.get("email_address") or "")
        acc.pop("email_password", None)
        return {"accounts": acc, "contacts": cfg.get("contacts", []),
                "has_password": bool(load_password(address, cfg)),
                "password_storage": password_storage_kind()}

    @app.put("/api/accounts")
    async def put_accounts(payload: dict):
        payload = payload or {}
        acc = dict(payload.get("accounts") or {})
        pw = str(acc.pop("email_password", "") or "")
        address = str(acc.get("email_address")
                      or config_store.get().get("accounts", {}).get("email_address") or "")
        storage = password_storage_kind()
        if pw and pw != "********":
            storage = store_password(address, pw)
            acc["email_password"] = pw if storage == "config" else ""
        patch: dict = {}
        if acc:
            patch["accounts"] = acc
        if isinstance(payload.get("contacts"), list):
            patch["contacts"] = [
                {"name": str(c.get("name", "")).strip(),
                 "email": str(c.get("email", "")).strip(),
                 "phone": str(c.get("phone", "")).strip()}
                for c in payload["contacts"] if isinstance(c, dict) and str(c.get("name", "")).strip()]
        if patch:
            config_store.update(patch)
        hub.publish("config", {"updated": True})
        return await get_accounts()

    # ---- generic CRUD -------------------------------------------------------
    def crud_routes(prefix: str, table: str, model, fields: tuple[str, ...]):
        @app.get(prefix, name=f"list_{table}")
        async def list_items(search: str | None = None, q: str | None = None,
                             category: str | None = None,
                             pinned: bool | None = None, done: bool | None = None):
            return {"items": db.list(table, search=search or q, category=category, pinned=pinned, done=done)}

        async def create_item(payload):
            data = payload.model_dump()
            for bool_field in ("pinned", "done"):
                if bool_field in data:
                    data[bool_field] = int(bool(data[bool_field]))
            return db.create(table, data)

        create_item.__annotations__ = {"payload": model}
        app.post(prefix, name=f"create_{table}", status_code=201)(create_item)

        @app.get(prefix + "/{item_id}", name=f"get_{table}")
        async def get_item(item_id: int):
            item = db.get(table, item_id)
            return item or JSONResponse({"detail": "not found"}, status_code=404)

        @app.put(prefix + "/{item_id}", name=f"update_{table}")
        async def update_item(item_id: int, patch: dict):
            clean = {k: (int(v) if k in ("pinned", "done") and isinstance(v, bool) else v)
                     for k, v in (patch or {}).items() if k in fields}
            item = db.update(table, item_id, clean)
            return item or JSONResponse({"detail": "not found"}, status_code=404)

        @app.patch(prefix + "/{item_id}", name=f"patch_{table}")
        async def patch_item(item_id: int, patch: dict):
            return await update_item(item_id, patch)

        @app.delete(prefix + "/{item_id}", name=f"delete_{table}")
        async def delete_item(item_id: int):
            if db.delete(table, item_id):
                return {"deleted": True, "id": item_id}
            return JSONResponse({"detail": "not found"}, status_code=404)

    crud_routes("/api/memory", "memories", MemoryIn, ("content", "category", "pinned"))
    crud_routes("/api/notes", "notes", NoteIn, ("title", "content", "category", "pinned"))
    crud_routes("/api/reminders", "reminders", ReminderIn, ("text", "due_at", "done"))
    crud_routes("/api/todos", "todos", TodoIn, ("text", "priority", "done"))

    @app.get("/api/timers")
    async def list_timers(done: bool | None = None):
        return {"items": db.list("timers", done=done)}

    @app.delete("/api/timers/{item_id}")
    async def delete_timer(item_id: int):
        return {"deleted": db.delete("timers", item_id), "id": item_id}

    # ---- command ------------------------------------------------------------
    @app.post("/api/command")
    async def command(payload: CommandRequest):
        result = await router.handle(payload.text, confirm=payload.confirm,
                                     speaker_matched=payload.speaker_matched)
        hub.publish("command", {"text": payload.text[:200], "action": result.get("action"),
                                "success": result.get("success")})
        return result

    # ---- AI -----------------------------------------------------------------
    @app.get("/api/ai/status")
    async def ai_status():
        return await ollama.status()

    @app.get("/api/ai/tools")
    async def ai_tools():
        return {"tools": TOOL_SCHEMA}

    @app.post("/api/ai/chat")
    async def ai_chat(payload: ChatIn):
        messages = payload.messages or ([{"role": "user", "content": payload.message}] if payload.message else [])
        if messages and not any(m.get("role") == "system" for m in messages):
            messages = [{"role": "system",
                         "content": build_system_prompt(config_store.get())},
                        *messages]
        if not messages:
            return JSONResponse({"detail": "messages or message required"}, status_code=422)

        detail = any("detail mein" in str(m.get("content") or "").lower()
                     or "detail:" in str(m.get("content") or "").lower()
                     for m in messages if m.get("role") == "user")
        async def stream():
            async for chunk in ollama.chat_stream(
                    messages, model=payload.model, tools=payload.tools,
                    num_predict=500 if detail else 80):
                if chunk["type"] == "token" and chunk.get("content"):
                    hub.publish("assistant_token", {"content": chunk["content"]})
                if chunk["type"] == "timing":
                    tps = chunk.get("tokens_per_second")
                    hub.publish("log", {"level": "info", "message":
                        f"AI ({chunk.get('model')}): first token {chunk.get('first_token_seconds')}s, "
                        f"total {chunk.get('total_seconds')}s" + (f", {tps} tok/s" if tps else "")})
                yield f"data: {json.dumps(chunk)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/api/ai/pull")
    async def ai_pull(payload: PullIn):
        cfg = config_store.get()
        model = payload.model or cfg.get("ai", {}).get("model", RECOMMENDED_MODEL)
        if not (payload.consent or cfg.get("ai", {}).get("allow_model_download")):
            return JSONResponse(
                {"success": False, "reason": "Model download requires consent: pass consent=true or enable ai.allow_model_download."},
                status_code=403)
        status = await ollama.status()
        if status["available"] and model in status["models"]:
            return {"success": True, "model": model, "already_present": True}
        if not status["available"]:
            return JSONResponse({"success": False, "reason": status.get("detail", "Ollama offline")}, status_code=503)

        async def run_pull():
            async for event in ollama.pull_stream(model):
                hub.publish("download_progress" if event["type"] != "error" else "log",
                            event if event["type"] != "error" else {"level": "error", "message": event["detail"]})
            hub.publish("download_progress", {"model": model, "status": "complete", "percent": 100})

        asyncio.create_task(run_pull())
        return {"success": True, "model": model, "started": True}

    @app.post("/api/ai/install-ollama")
    async def ai_install_ollama(payload: PullIn):
        """One-click Ollama setup (explicit user click = consent): download the
        official Windows installer with progress events, launch it for the
        user to confirm, then poll until the local API responds. Never
        silent-installs."""
        if not payload.consent:
            return JSONResponse(
                {"success": False, "reason": "Installing Ollama requires consent: pass consent=true."},
                status_code=403)
        status = await ollama.status()
        if status["available"]:
            return {"success": True, "already_running": True}

        async def run_install():
            import httpx as _httpx
            dest_dir = data_path / "downloads"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / "OllamaSetup.exe"
            url = "https://ollama.com/download/OllamaSetup.exe"
            try:
                hub.publish("download_progress", {"model": "Ollama", "status": "downloading installer", "percent": 0})
                async with _httpx.AsyncClient(timeout=1800.0, follow_redirects=True) as client:
                    async with client.stream("GET", url) as resp:
                        resp.raise_for_status()
                        total = int(resp.headers.get("content-length") or 0)
                        done = 0
                        with open(dest, "wb") as fh:
                            async for chunk in resp.aiter_bytes(262144):
                                fh.write(chunk)
                                done += len(chunk)
                                if total:
                                    hub.publish("download_progress", {
                                        "model": "Ollama", "status": "downloading installer",
                                        "percent": round(100 * done / total, 1),
                                        "completed": done, "total": total})
                hub.publish("log", {"level": "info",
                                    "message": "Ollama installer downloaded — please confirm the installer window."})
                if os.name == "nt":
                    os.startfile(str(dest))  # noqa: S606 - official installer, user-clicked
                else:
                    subprocess.Popen([str(dest)])  # noqa: S603
                # Poll until the local API responds (user completes installer).
                for _ in range(120):  # up to ~10 minutes
                    await asyncio.sleep(5)
                    st = await ollama.status()
                    if st["available"]:
                        hub.publish("download_progress", {"model": "Ollama", "status": "complete", "percent": 100})
                        hub.publish("log", {"level": "info",
                                            "message": "Ollama is running. Now download the AI model in Settings, AI."})
                        return
                hub.publish("log", {"level": "warn",
                                    "message": "Ollama installer launched but API not detected yet — finish the installer, then reopen Settings, AI."})
            except Exception as exc:  # noqa: BLE001
                logger.exception("Ollama install failed")
                hub.publish("log", {"level": "error",
                                    "message": f"Ollama download failed: {exc}. You can install manually from ollama.com."})

        asyncio.create_task(run_install())
        return {"success": True, "started": True}

    # ---- weather ------------------------------------------------------------
    @app.get("/api/weather")
    async def get_weather(latitude: float | None = None, longitude: float | None = None,
                          location: str | None = None):
        return await weather.current(latitude=latitude, longitude=longitude, location=location)

    @app.get("/api/weather/search")
    async def weather_search(q: str):
        return await weather.search(q)

    # ---- voice --------------------------------------------------------------
    @app.get("/api/voice/status")
    async def get_voice_status():
        return {**voice.status(), "piper": voice.piper_status()}

    @app.post("/api/voice/warmup")
    async def voice_warmup():
        """Preload the speech model (downloads ~140MB on first use)."""
        result = await asyncio.to_thread(voice.warmup)
        return result if result["success"] else JSONResponse(result, status_code=503)

    @app.post("/api/voice/transcribe")
    async def transcribe(request: Request):
        # Frontend posts raw audio bytes (webm/opus from MediaRecorder);
        # multipart upload with a `file` field is also accepted.
        content_type = request.headers.get("content-type", "")
        if content_type.startswith("multipart/form-data"):
            form = await request.form()
            upload = form.get("file")
            data = await upload.read() if upload is not None else b""
        else:
            data = await request.body()
        result = await asyncio.to_thread(voice.transcribe, data)
        return result if result["success"] else JSONResponse(result, status_code=503)

    @app.post("/api/voice/speak")
    async def speak(payload: SpeakIn):
        wav, status = await asyncio.to_thread(voice.speak, payload.text)
        if wav is None:
            return JSONResponse(status, status_code=503)
        return Response(content=wav, media_type="audio/wav")

    @app.post("/api/voice/download-piper")
    async def download_piper(payload: PiperDownloadIn | None = None):
        """Download a Piper voice — British or Urdu (click = consent)."""
        voice_name = payload.voice if payload else None
        def progress(percent):
            hub.publish("download_progress",
                        {"model": f"Voice {voice_name or 'British'} (Piper)",
                         "status": "downloading", "percent": percent})
        result = await voice.download_piper_voice(progress=progress,
                                                  voice_name=voice_name)
        return result if result["success"] else JSONResponse(result, status_code=503)

    # ---- security: PIN lock + voice authorization (all local) ----------
    @app.get("/api/security/status")
    async def security_status():
        return security.status()

    @app.post("/api/security/set-pin")
    async def security_set_pin(payload: dict):
        return security.set_pin(str(payload.get("pin") or ""))

    @app.post("/api/security/remove-pin")
    async def security_remove_pin(payload: dict):
        return security.remove_pin(str(payload.get("pin") or ""))

    @app.post("/api/security/unlock")
    async def security_unlock(payload: dict):
        return security.unlock(str(payload.get("pin") or ""))

    @app.post("/api/security/lock")
    async def security_lock():
        return security.lock()

    @app.post("/api/security/enroll/{name}")
    async def security_enroll(name: str, request: Request):
        data = await request.body()
        return await asyncio.to_thread(security.enroll, name, data)

    @app.post("/api/security/verify-voice")
    async def security_verify_voice(request: Request):
        data = await request.body()
        return await asyncio.to_thread(security.verify_voice, data)

    @app.post("/api/security/remove-speaker")
    async def security_remove_speaker(payload: dict):
        return security.remove_speaker(str(payload.get("name") or ""))

    # ---- optional cloud key (Advanced, default OFF; free local is
    # the product) + free local image model ------------------------------
    @app.post("/api/ai/cloud-key")
    async def cloud_key(payload: dict):
        from .cloud import has_key, save_key
        prov = str(payload.get("provider") or "").lower()
        key = str(payload.get("key") or "")
        if prov not in ("openai", "gemini") or not key:
            return JSONResponse({"success": False,
                                 "reason": "provider/key required"},
                                status_code=422)
        result = save_key(prov, key)  # Credential Manager; never logged
        return {**result, "provider": prov, "has_key": has_key(prov)}

    @app.get("/api/ai/cloud-status")
    async def cloud_status():
        from .cloud import has_key, provider as cloud_provider
        cfg = config_store.get()
        return {"provider": cloud_provider(cfg),
                "openai_key_saved": has_key("openai"),
                "gemini_key_saved": has_key("gemini"),
                "free_local_default": True}

    @app.get("/api/image/status")
    async def image_status():
        return router.images.status()

    @app.post("/api/image/download-model")
    async def image_download():
        def progress(percent):
            hub.publish("download_progress",
                        {"model": "Image model (free local)",
                         "status": "downloading", "percent": percent})
        result = await asyncio.to_thread(router.images.download_model,
                                         progress)
        return result if result["success"] else JSONResponse(
            result, status_code=503)

    # ---- agent / screen / lecture ------------------------------------------
    @app.post("/api/agent/stop")
    async def agent_stop():
        stopped = agent.cancel()
        if desktop is not None:
            try:
                desktop.stop()
                stopped = True
            except Exception:  # noqa: BLE001
                pass
        return {"success": stopped, "task": agent.running_task}

    @app.get("/api/agent/status")
    async def agent_status():
        return {"running_task": agent.running_task,
                "browser_available": agent.browser.available(),
                "desktop": desktop.status() if desktop is not None else {"available": False},
                "screen_watch": screen.enabled()}

    @app.post("/api/screen/describe")
    async def screen_describe(payload: CommandRequest):
        return await screen.describe(payload.text)

    @app.post("/api/screen/watch")
    async def screen_watch(payload: CommandRequest):
        enabled = payload.text.strip().lower() in ("on", "true", "1", "enable")
        config_store.update({"screen": {"watch_enabled": enabled}})
        if enabled:
            screen.start_watch()
        else:
            screen.stop_watch()
        return {"success": True, "watch_enabled": enabled}

    @app.post("/api/lecture/generate")
    async def lecture_generate(payload: CommandRequest):
        cfg = config_store.get().get("lecture", {})
        lecture = await generate_lecture(
            ollama, payload.text.strip(),
            level=cfg.get("level", "beginner"),
            language=cfg.get("language", "english"),
            course=cfg.get("course", ""))
        return {"success": True, "lecture": lecture}

    @app.post("/api/lecture/save")
    async def lecture_save(payload: dict):
        lecture = payload.get("lecture") or {}
        if not lecture.get("topic"):
            return JSONResponse({"success": False, "reason": "No lecture to save."},
                                status_code=400)
        path = save_lecture_notes(lecture)
        db.create("memories", {"content": f"Lecture taught: {lecture['topic']} "
                                          f"({lecture.get('level', 'beginner')}) — notes: {path}",
                               "category": "lecture", "pinned": 0})
        return {"success": True, "path": str(path)}

    # ---- vision -------------------------------------------------------------
    @app.get("/api/vision/status")
    async def get_vision_status():
        return {**vision_status(), "running": vision.running, "last_gesture": vision.last_gesture}

    @app.post("/api/vision/start")
    async def vision_start():
        cfg = config_store.get()
        if not cfg.get("privacy", {}).get("camera_permission"):
            return JSONResponse({"success": False,
                                 "reason": "Camera permission is disabled. Enable privacy.camera_permission first."},
                                status_code=403)
        result = vision.start(int(cfg.get("camera", {}).get("device_index", 0)))
        return result if result["success"] else JSONResponse(result, status_code=503)

    @app.post("/api/vision/stop")
    async def vision_stop():
        return vision.stop()

    @app.post("/api/vision/classify")
    async def vision_classify(payload: GestureIn):
        result = classify_gesture(payload.landmarks)
        hub.publish("gesture", result)
        return result

    # ---- diagnostics / setup ------------------------------------------------
    @app.get("/api/diagnostics")
    async def diagnostics():
        return await run_diagnostics(db, config_store, ollama, data_path)

    @app.get("/api/setup/status")
    async def setup_status():
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\" if platform_auto.IS_WINDOWS else "/")
        ai = await ollama.status()
        return {
            "setup_complete": bool(config_store.get().get("setup_complete")),
            "hardware": {"ram_total_gb": round(vm.total / 1e9, 1), "cpu_count": psutil.cpu_count(),
                         "disk_free_gb": round(disk.free / 1e9, 1)},
            "ollama_present": ai["available"], "model_present": ai["model_present"],
            "default_model": ai["default_model"], "recommended_model": RECOMMENDED_MODEL,
            "fast_model": FAST_MODEL, "ultra_fast_model": ULTRA_FAST_MODEL,
            "fast_model_installed": ai.get("fast_model_installed", False),
            "slow_model": ai.get("slow_model", False),
            "voice": voice.status(), "vision": vision_status(),
        }

    @app.post("/api/setup/complete")
    async def setup_complete(payload: dict | None = None):
        patch: dict = {"setup_complete": True}
        payload = payload or {}
        if "full_control" in payload or payload.get("desktop_automation"):
            on = bool(payload.get("full_control", payload.get("desktop_automation")))
            patch["privacy"] = {"full_control": on, "desktop_automation": on,
                                "camera_permission": on, "microphone_permission": on}
            patch["camera"] = {"enabled": on}
        config_store.update(patch)
        hub.publish("log", {"level": "info", "message": "First-run setup completed."})
        return {"success": True, "setup_complete": True}

    # ---- websocket ----------------------------------------------------------
    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket):
        supplied = ws.headers.get("x-jarvis-token") or ws.query_params.get("token")
        if not supplied or not secrets.compare_digest(supplied, auth_token):
            await ws.close(code=4401)
            return
        await ws.accept()
        queue = hub.subscribe()
        await ws.send_json({"type": "connected", "data": {"version": VERSION}})

        async def sender():
            while True:
                event = await queue.get()
                await ws.send_json(event)

        async def telemetry_loop():
            while True:
                await ws.send_json({"type": "telemetry", "data": telemetry()})
                await asyncio.sleep(1.0)

        async def receiver():
            while True:
                message = await ws.receive_text()
                try:
                    payload = json.loads(message)
                except json.JSONDecodeError:
                    continue
                if payload.get("type") == "command" and payload.get("text"):
                    result = await router.handle(str(payload["text"]), confirm=bool(payload.get("confirm")))
                    await ws.send_json({"type": "command_result", "data": result})
                elif payload.get("type") == "ping":
                    await ws.send_json({"type": "pong", "data": {}})

        tasks = [asyncio.create_task(sender()), asyncio.create_task(telemetry_loop()),
                 asyncio.create_task(receiver())]
        try:
            done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            for task in done:
                if task.exception() and not isinstance(task.exception(), WebSocketDisconnect):
                    logger.debug("websocket task ended: %s", task.exception())
        finally:
            for task in tasks:
                task.cancel()
            hub.unsubscribe(queue)

    return app
