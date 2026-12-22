"""Ollama client and Open-Meteo weather service."""
from __future__ import annotations

import json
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
        model = cfg.get("model", "qwen3.5:4b")
        try:
            async with self._client(timeout=5.0) as client:
                resp = await client.get("/api/tags")
                resp.raise_for_status()
                data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            present = any(m == model or m.split(":")[0] == model.split(":")[0] and m == model for m in models) or model in models
            return {"available": True, "url": self._base(), "models": models,
                    "default_model": model, "model_present": present}
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "url": self._base(), "models": [], "default_model": model,
                    "model_present": False,
                    "detail": f"Ollama not reachable at {self._base()} ({type(exc).__name__}). "
                              "Install/start Ollama, then pull the model."}

    async def chat_stream(self, messages: list[dict], model: str | None = None,
                          tools: bool = False) -> AsyncIterator[dict]:
        cfg = self.config_store.get().get("ai", {})
        payload: dict = {"model": model or cfg.get("model", "qwen3.5:4b"),
                         "messages": messages, "stream": True,
                         "options": {"temperature": cfg.get("temperature", 0.7)}}
        if tools:
            payload["tools"] = TOOL_SCHEMA
        try:
            async with self._client(timeout=180.0) as client:
                async with client.stream("POST", "/api/chat", json=payload) as resp:
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", "replace")[:500]
                        yield {"type": "error", "detail": f"Ollama returned {resp.status_code}: {body}"}
                        return
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        msg = chunk.get("message", {})
                        yield {"type": "token", "content": msg.get("content", ""),
                               "tool_calls": msg.get("tool_calls"), "done": bool(chunk.get("done"))}
        except Exception as exc:  # noqa: BLE001
            yield {"type": "error",
                   "detail": f"Ollama is offline or unreachable at {self._base()} ({type(exc).__name__}). "
                             "Start Ollama and make sure the model is downloaded."}

    async def chat(self, messages: list[dict], model: str | None = None) -> dict:
        text, error = "", None
        async for chunk in self.chat_stream(messages, model=model):
            if chunk["type"] == "error":
                error = chunk["detail"]
            else:
                text += chunk.get("content", "")
        if error and not text:
            return {"success": False, "reply": error, "error": error}
        return {"success": True, "reply": text.strip()}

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
