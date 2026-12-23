"""Ollama client and Open-Meteo weather service."""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import AsyncIterator

import httpx

# Tool-calling schema exposed to the model (Ollama /api/chat `tools` format).
TOOL_SCHEMA = [
    {"type": "function", "function": {
        "name": "open_app", "description": "Open an allowlisted desktop application",
        "parameters": {"type": "object", "properties": {"app": {"type": "string"}}, "required": ["app"]}}},
    {"type": "function", "function": {
        "name": "remember", "description": "Store a fact in long-term memory",
        "parameters": {"type": "object", "properties": {"content": {"type": "string"},
                       "category": {"type": "string"}}, "required": ["content"]}}},
    {"type": "function", "function": {
        "name": "recall", "description": "Search long-term memory",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "create_reminder", "description": "Create a reminder at an ISO-8601 time",
        "parameters": {"type": "object", "properties": {"text": {"type": "string"},
                       "due_at": {"type": "string"}}, "required": ["text", "due_at"]}}},
    {"type": "function", "function": {
        "name": "get_weather", "description": "Get current weather for a place",
        "parameters": {"type": "object", "properties": {"location": {"type": "string"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "system_status", "description": "Report CPU, memory, disk and battery status",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
]


RECOMMENDED_MODEL = "qwen2.5:3b-instruct"  # fast on typical laptops, good instruction following
FAST_MODEL = RECOMMENDED_MODEL
ULTRA_FAST_MODEL = "qwen2.5:1.5b-instruct"  # smallest option for slow CPUs
LEGACY_MODEL = "qwen3.5:4b"  # previous default; reasoning model, slow on CPU
logger = logging.getLogger("jarvis")


def trim_history(messages: list[dict], max_turns: int = 4) -> list[dict]:
    """Keep system prompt + last ~4 turns; long history = slow prompt eval."""
    system = [m for m in messages if m.get("role") == "system"][:1]
    rest = [m for m in messages if m.get("role") != "system"]
    return system + rest[-(max_turns * 2):]


def physical_cores() -> int:
    try:
        import psutil
        return psutil.cpu_count(logical=False) or os.cpu_count() or 4
    except Exception:
        return os.cpu_count() or 4


class OllamaClient:
    def __init__(self, config_store, transport: httpx.AsyncBaseTransport | None = None):
        self.config_store = config_store
        self.transport = transport

    def _base(self) -> str:
        return str(self.config_store.get().get("ai", {}).get("ollama_url", "http://127.0.0.1:11434")).rstrip("/")

    def _client(self, timeout: float = 10.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self._base(), timeout=timeout, transport=self.transport, trust_env=False)  # localhost: never via proxy env

    async def status(self) -> dict:
        cfg = self.config_store.get().get("ai", {})
        model = cfg.get("model", RECOMMENDED_MODEL)
        try:
            async with self._client(timeout=5.0) as client:
                resp = await client.get("/api/tags")
                resp.raise_for_status()
                data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            # v2.0.4: qwen3.5:4b is a reasoning model and painfully slow on
            # CPU (20s+ replies). If the fast model is already installed,
            # migrate to it; if legacy is absent, point at the fast model.
            # Never silently download anything.
            if model == LEGACY_MODEL and (FAST_MODEL in models or model not in models):
                model = FAST_MODEL
                self.config_store.update({"ai": {"model": model}})
            present = model in models
            return {"available": True, "url": self._base(), "models": models,
                    "default_model": model, "current_model": model,
                    "recommended_model": RECOMMENDED_MODEL,
                    "fast_model": FAST_MODEL, "ultra_fast_model": ULTRA_FAST_MODEL,
                    "fast_model_installed": FAST_MODEL in models,
                    "ultra_fast_model_installed": ULTRA_FAST_MODEL in models,
                    "slow_model": model == LEGACY_MODEL,
                    "model_present": present, "needs_setup": not present}
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "url": self._base(), "models": [], "default_model": model,
                    "current_model": model, "recommended_model": RECOMMENDED_MODEL,
                    "fast_model": FAST_MODEL, "ultra_fast_model": ULTRA_FAST_MODEL,
                    "fast_model_installed": False, "ultra_fast_model_installed": False,
                    "slow_model": model == LEGACY_MODEL,
                    "model_present": False, "needs_setup": True,
                    "detail": "My AI engine (Ollama) isn't installed or running yet, Sir. "
                              "Open Settings, AI, and I'll set it up with you."}

    def build_payload(self, messages: list[dict], model: str | None = None,
                      tools: bool = False, num_predict: int | None = None,
                      num_ctx: int | None = None,
                      temperature: float | None = None) -> dict:
        """Conversational payload tuned for CPU speed. No tool schema by
        default (deterministic router handles commands; tools bloat prompt
        processing), trimmed history, small context, capped output."""
        cfg = self.config_store.get().get("ai", {})
        chosen = model or cfg.get("model", RECOMMENDED_MODEL)
        payload: dict = {
            "model": chosen,
            "messages": trim_history(messages),
            "stream": True,
            "keep_alive": "60m",
            "options": {"temperature": cfg.get("temperature", 0.7) if temperature is None else temperature,
                        "num_ctx": num_ctx or 2048,
                        "num_predict": num_predict or (
                            80 if str((self.config_store.get().get("general") or {})
                                      .get("reply_length") or "concise") == "concise"
                            else 120),
                        "num_thread": physical_cores()},
        }
        if "qwen3" in chosen:  # reasoning model: no silent thinking phase
            payload["think"] = False
        if tools:
            payload["tools"] = TOOL_SCHEMA
        return payload

    async def chat_stream(self, messages: list[dict], model: str | None = None,
                          tools: bool = False, **gen) -> AsyncIterator[dict]:
        payload = self.build_payload(messages, model=model, tools=tools, **gen)
        started = time.monotonic()
        first_token_at: float | None = None
        try:
            async with self._client(timeout=180.0) as client:
                async with client.stream("POST", "/api/chat", json=payload) as resp:
                    if resp.status_code != 200:
                        await resp.aread()
                        if resp.status_code == 404:
                            yield {"type": "error", "detail":
                                   "My AI model isn't downloaded yet, Sir. Open Settings, AI, "
                                   "and click Download model — one time only."}
                        else:
                            yield {"type": "error", "detail": f"The AI engine returned an error ({resp.status_code})."}
                        return
                    in_think = False
                    think_buf = ""
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        msg = chunk.get("message", {})
                        content = msg.get("content", "")
                        if in_think or "<think>" in content:
                            think_buf += content
                            if "</think>" in think_buf:
                                content = think_buf.split("</think>", 1)[1].lstrip("\n")
                                in_think, think_buf = False, ""
                            else:
                                in_think, content = True, ""
                        if content and first_token_at is None:
                            first_token_at = time.monotonic()
                        yield {"type": "token", "content": content,
                               "tool_calls": msg.get("tool_calls"), "done": bool(chunk.get("done"))}
                        if chunk.get("done"):
                            total = time.monotonic() - started
                            eval_count = chunk.get("eval_count") or 0
                            eval_ns = chunk.get("eval_duration") or 0
                            tok_s = round(eval_count / (eval_ns / 1e9), 1) if eval_count and eval_ns else None
                            timing = {
                                "model": payload["model"],
                                "first_token_seconds": round((first_token_at or started) - started, 2),
                                "total_seconds": round(total, 2),
                                "tokens_per_second": tok_s,
                                "eval_count": eval_count,
                                "prompt_eval_count": chunk.get("prompt_eval_count"),
                            }
                            logger.info("AI reply model=%s first_token=%.2fs total=%.2fs tok/s=%s",
                                        timing["model"], timing["first_token_seconds"],
                                        timing["total_seconds"], tok_s)
                            yield {"type": "timing", **timing}
        except Exception as exc:  # noqa: BLE001
            yield {"type": "error",
                   "detail": "My AI engine isn't installed yet, Sir. Open Settings, AI, "
                             "and I'll set it up — commands like opening apps still work meanwhile."}

    async def chat(self, messages: list[dict], model: str | None = None, **gen) -> dict:
        text, error, timing = "", None, None
        async for chunk in self.chat_stream(messages, model=model, **gen):
            if chunk["type"] == "error":
                error = chunk["detail"]
            elif chunk["type"] == "timing":
                timing = chunk
            else:
                text += chunk.get("content", "")
        if error and not text:
            return {"success": False, "reply": error, "error": error}
        return {"success": True, "reply": text.strip(), "timing": timing}

    async def generate_with_image(self, model: str, prompt: str, image_b64: str) -> dict:
        """Vision model call (moondream/llava) for screen awareness."""
        try:
            async with self._client(timeout=180.0) as client:
                resp = await client.post("/api/generate", json={
                    "model": model, "prompt": prompt, "images": [image_b64],
                    "stream": False, "keep_alive": "30m",
                    "options": {"temperature": 0.2, "num_predict": 200}})
                resp.raise_for_status()
                return {"success": True, "reply": (resp.json().get("response") or "").strip()}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "reply": "", "error": str(exc)}

    async def preload(self) -> None:
        """Warm the model in the background at startup (keep_alive 60m) so the
        first question doesn't pay cold-load latency. No-op if Ollama/model
        absent; never raises."""
        try:
            status = await self.status()
            if not (status["available"] and status["model_present"]):
                return
            async with self._client(timeout=300.0) as client:
                await client.post("/api/generate", json={
                    "model": status["default_model"], "prompt": "",
                    "stream": False, "keep_alive": "60m"})
        except Exception:  # noqa: BLE001 - background warm-up only
            pass

    async def pull_stream(self, model: str) -> AsyncIterator[dict]:
        try:
            async with self._client(timeout=3600.0) as client:
                async with client.stream("POST", "/api/pull", json={"model": model, "stream": True}) as resp:
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", "replace")[:500]
                        yield {"type": "error", "detail": f"Ollama pull returned {resp.status_code}: {body}"}
                        return
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        total, completed = chunk.get("total"), chunk.get("completed")
                        percent = round(100 * completed / total, 1) if total and completed is not None else None
                        yield {"type": "download_progress", "model": model,
                               "status": chunk.get("status", ""), "percent": percent,
                               "completed": completed, "total": total}
        except Exception as exc:  # noqa: BLE001
            yield {"type": "error", "detail": f"Model download failed: Ollama unreachable ({type(exc).__name__})."}


WEATHER_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Rime fog", 51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 71: "Light snow", 73: "Snow",
    75: "Heavy snow", 80: "Rain showers", 81: "Rain showers", 82: "Violent rain showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with hail",
}


def parse_weather(payload: dict, location: str = "", units: str = "metric") -> dict:
    current = payload.get("current", {}) or {}
    daily = payload.get("daily", {}) or {}
    code = current.get("weather_code")
    days = []
    times = daily.get("time", []) or []
    for i, day in enumerate(times):
        def at(key):
            vals = daily.get(key, []) or []
            return vals[i] if i < len(vals) else None
        days.append({"date": day, "temp_max": at("temperature_2m_max"), "temp_min": at("temperature_2m_min"),
                     "condition": WEATHER_CODES.get(at("weather_code"), "Unknown"),
                     "precipitation_probability": at("precipitation_probability_max")})
    return {
        "location": location,
        "units": units,
        "temperature": current.get("temperature_2m"),
        "feels_like": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"),
        "wind_speed": current.get("wind_speed_10m"),
        "condition": WEATHER_CODES.get(code, "Unknown"),
        "weather_code": code,
        "is_day": bool(current.get("is_day", 1)),
        "observed_at": current.get("time"),
        "daily": days,
        "source": "open-meteo",
        "cached": False,
    }


class WeatherService:
    def __init__(self, data_dir: Path, config_store, transport: httpx.AsyncBaseTransport | None = None):
        self.cache_path = Path(data_dir) / "weather_cache.json"
        self.config_store = config_store
        self.transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=10.0, transport=self.transport, trust_env=False)  # broken proxy env vars must not kill weather

    async def search(self, query: str) -> dict:
        try:
            async with self._client() as client:
                resp = await client.get("https://geocoding-api.open-meteo.com/v1/search",
                                        params={"name": query, "count": 5, "language": "en", "format": "json"})
                resp.raise_for_status()
                data = resp.json()
            results = [{"name": r.get("name"), "country": r.get("country"), "admin1": r.get("admin1"),
                        "latitude": r.get("latitude"), "longitude": r.get("longitude")}
                       for r in data.get("results", [])]
            return {"success": True, "results": results}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "results": [], "reason": f"Location search failed ({type(exc).__name__})."}

    def _cache_write(self, data: dict) -> None:
        try:
            self.cache_path.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass

    def _cache_read(self) -> dict | None:
        try:
            if self.cache_path.exists():
                data = json.loads(self.cache_path.read_text(encoding="utf-8"))
                data["cached"] = True
                return data
        except (OSError, json.JSONDecodeError):
            return None
        return None

    async def current(self, latitude: float | None = None, longitude: float | None = None,
                      location: str | None = None) -> dict:
        cfg = self.config_store.get().get("weather", {})
        units = cfg.get("units", "metric")
        if location and latitude is None:
            found = await self.search(location)
            if found["success"] and found["results"]:
                top = found["results"][0]
                latitude, longitude = top["latitude"], top["longitude"]
                location = f"{top['name']}, {top.get('country') or ''}".strip(", ")
        latitude = cfg.get("latitude") if latitude is None else latitude
        longitude = cfg.get("longitude") if longitude is None else longitude
        location = location or cfg.get("location", "")
        params = {
            "latitude": latitude, "longitude": longitude, "timezone": "auto",
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 5,
        }
        if units == "imperial":
            params["temperature_unit"] = "fahrenheit"
            params["wind_speed_unit"] = "mph"
        try:
            async with self._client() as client:
                resp = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
                resp.raise_for_status()
                payload = resp.json()
            result = parse_weather(payload, location=location, units=units)
            result["success"] = True
            self._cache_write(result)
            return result
        except Exception as exc:  # noqa: BLE001
            cached = self._cache_read()
            if cached:
                cached["success"] = True
                cached["detail"] = "Live weather unavailable; showing cached data."
                return cached
            return {"success": False, "location": location, "cached": False,
                    "reason": f"Weather unavailable offline and no cache exists ({type(exc).__name__})."}
