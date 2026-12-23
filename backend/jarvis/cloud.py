"""OPTIONAL cloud brain (v2.1.0) — hidden advanced setting, default OFF.

Product rule (user): "mai free banana chahta hon, na koi api issue aur
na credit issue" — everything works free/local with no API key. This
module only activates if the user explicitly picks OpenAI/Gemini in
Settings → AI → Advanced and pastes their own key. Keys live in Windows
Credential Manager via keyring — never in config.json, chat, or logs.
Cloud = data leaves the PC (UI says so); confidential content needs
confirmation before it is sent. Any error/offline falls back to local.
"""
from __future__ import annotations

SERVICE = "jarvis-cloud-brain"


def provider(config: dict | None) -> str:
    val = str(((config or {}).get("ai") or {}).get("provider")
              or "local").strip().lower()
    return val if val in ("local", "openai", "gemini") else "local"


def save_key(prov: str, key: str) -> dict:
    try:
        import keyring
        keyring.set_password(SERVICE, prov, key.strip())
        return {"success": True}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "reason": f"Key save nahi hui: {exc}"}


def load_key(prov: str) -> str:
    try:
        import keyring
        return keyring.get_password(SERVICE, prov) or ""
    except Exception:  # noqa: BLE001
        return ""


def has_key(prov: str) -> bool:
    return bool(load_key(prov))


async def cloud_chat(config: dict, messages: list[dict],
                     num_predict: int = 300) -> dict:
    """Chat via the selected cloud provider. Never raises; caller falls
    back to local Ollama on any failure."""
    prov = provider(config)
    if prov == "local":
        return {"success": False, "reason": "local provider"}
    key = load_key(prov)
    if not key:
        return {"success": False, "reason": "no cloud key saved"}
    model = str((config.get("ai") or {}).get("cloud_model") or
                ("gpt-4o-mini" if prov == "openai" else "gemini-2.0-flash"))
    try:
        import httpx
        async with httpx.AsyncClient(timeout=60.0) as client:
            if prov == "openai":
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": model, "messages": messages,
                          "max_tokens": num_predict})
                resp.raise_for_status()
                text = resp.json()["choices"][0]["message"]["content"]
            else:
                system = "\n".join(m["content"] for m in messages
                                   if m.get("role") == "system")
                contents = [{"role": "user" if m["role"] == "user" else "model",
                             "parts": [{"text": m["content"]}]}
                            for m in messages if m.get("role") != "system"]
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/"
                    f"models/{model}:generateContent",
                    headers={"x-goog-api-key": key},
                    json={"system_instruction": {"parts": [{"text": system}]},
                          "contents": contents,
                          "generationConfig": {"maxOutputTokens": num_predict}})
                resp.raise_for_status()
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        return {"success": True, "reply": (text or "").strip(),
                "model": f"{prov}:{model}"}
    except Exception as exc:  # noqa: BLE001 - key never in message
        return {"success": False,
                "reason": f"cloud brain fail ({type(exc).__name__}) — local use kar raha hoon"}
