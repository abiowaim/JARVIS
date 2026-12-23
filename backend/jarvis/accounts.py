"""Email (IMAP/SMTP stdlib) + contacts + WhatsApp/call link helpers.

Password storage: Windows Credential Manager via `keyring` when available;
otherwise falls back to config.json on this machine only (UI says so).
Gmail needs an *app password* (myaccount.google.com/apppasswords), not the
normal account password.
"""
from __future__ import annotations

import email
import imaplib
import re
import smtplib
import ssl
from email.header import decode_header
from email.message import EmailMessage
from email.utils import parseaddr
from urllib.parse import quote

KEYRING_SERVICE = "JARVIS"
NOT_CONFIGURED = ("Connect your email in Settings, Accounts, Sir — "
                  "Gmail needs an app password (myaccount.google.com/apppasswords).")


def _keyring():
    try:
        import keyring  # type: ignore
        # Probe: some environments have keyring but no usable backend.
        keyring.get_password(KEYRING_SERVICE, "__probe__")
        return keyring
    except Exception:  # noqa: BLE001
        return None


def store_password(address: str, password: str) -> str:
    """Returns 'keyring' or 'config' (caller persists config fallback)."""
    kr = _keyring()
    if kr is not None and address:
        try:
            if password:
                kr.set_password(KEYRING_SERVICE, address, password)
            else:
                try:
                    kr.delete_password(KEYRING_SERVICE, address)
                except Exception:  # noqa: BLE001
                    pass
            return "keyring"
        except Exception:  # noqa: BLE001
            pass
    return "config"


def load_password(address: str, config: dict) -> str:
    kr = _keyring()
    if kr is not None and address:
        try:
            pw = kr.get_password(KEYRING_SERVICE, address)
            if pw:
                return pw
        except Exception:  # noqa: BLE001
            pass
    return str(config.get("accounts", {}).get("email_password") or "")


def password_storage_kind() -> str:
    return "keyring" if _keyring() is not None else "config"


def normalize_phone(raw: str) -> str:
    """Digits with country code, no +/spaces (wa.me format). PK local 03xx -> 923xx."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 11:  # Pakistan mobile 03xx-xxxxxxx
        digits = "92" + digits[1:]
    return digits


def whatsapp_url(phone: str, text: str = "") -> str:
    url = f"https://wa.me/{normalize_phone(phone)}"
    if text:
        url += f"?text={quote(text)}"
    return url


def resolve_contact(config: dict, name: str) -> dict | None:
    name = (name or "").strip().lower()
    contacts = config.get("contacts") or []
    for c in contacts:
        if str(c.get("name", "")).strip().lower() == name:
            return c
    matches = [c for c in contacts if name and name in str(c.get("name", "")).strip().lower()]
    return matches[0] if len(matches) == 1 else None


def _decode(value) -> str:
    if not value:
        return ""
    parts = []
    for chunk, charset in decode_header(str(value)):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", "replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def _body_text(msg: email.message.Message, limit: int = 4000) -> str:
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition") or ""):
                try:
                    body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                except Exception:  # noqa: BLE001
                    body = ""
                break
    else:
        try:
            payload = msg.get_payload(decode=True)
            body = payload.decode(msg.get_content_charset() or "utf-8", "replace") if payload else ""
        except Exception:  # noqa: BLE001
            body = ""
    return re.sub(r"\n{3,}", "\n\n", body).strip()[:limit]


def _snippet(msg: email.message.Message, limit: int = 160) -> str:
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition") or ""):
                try:
                    body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                except Exception:  # noqa: BLE001
                    body = ""
                break
    else:
        try:
            payload = msg.get_payload(decode=True)
            body = payload.decode(msg.get_content_charset() or "utf-8", "replace") if payload else ""
        except Exception:  # noqa: BLE001
            body = ""
    return re.sub(r"\s+", " ", body).strip()[:limit]


class EmailService:
    def __init__(self, config_store):
        self.config_store = config_store

    def _settings(self) -> dict:
        cfg = self.config_store.get()
        acc = cfg.get("accounts", {})
        return {
            "address": str(acc.get("email_address") or "").strip(),
            "password": load_password(str(acc.get("email_address") or "").strip(), cfg),
            "imap_host": str(acc.get("imap_host") or "imap.gmail.com"),
            "imap_port": int(acc.get("imap_port") or 993),
            "smtp_host": str(acc.get("smtp_host") or "smtp.gmail.com"),
            "smtp_port": int(acc.get("smtp_port") or 587),
        }

    def configured(self) -> bool:
        s = self._settings()
        return bool(s["address"] and s["password"])

    def fetch_latest(self, count: int = 5) -> dict:
        s = self._settings()
        if not (s["address"] and s["password"]):
            return {"success": False, "reason": NOT_CONFIGURED, "not_configured": True}
        try:
            with imaplib.IMAP4_SSL(s["imap_host"], s["imap_port"], timeout=30) as imap:
                imap.login(s["address"], s["password"])
                imap.select("INBOX", readonly=True)
                _typ, data = imap.search(None, "ALL")
                ids = (data[0].split() if data and data[0] else [])[-count:]
                messages = []
                for mid in reversed(ids):
                    _t, raw = imap.fetch(mid, "(RFC822)")
                    if not raw or not raw[0]:
                        continue
                    msg = email.message_from_bytes(raw[0][1])
                    sender_name, sender_addr = parseaddr(_decode(msg.get("From")))
                    messages.append({
                        "from": sender_name or sender_addr,
                        "from_address": sender_addr,
                        "subject": _decode(msg.get("Subject")) or "(no subject)",
                        "date": str(msg.get("Date") or ""),
                        "snippet": _snippet(msg),
                        "body": _body_text(msg),
                    })
            return {"success": True, "messages": messages}
        except imaplib.IMAP4.error:
            return {"success": False,
                    "reason": "Email login was rejected, Sir. Check the address and app password in Settings, Accounts — Gmail needs an app password, not your normal password."}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "reason": f"Couldn't reach your mailbox ({type(exc).__name__}). Check your internet and email settings, Sir."}

    def send(self, to_address: str, subject: str, body: str) -> dict:
        s = self._settings()
        if not (s["address"] and s["password"]):
            return {"success": False, "reason": NOT_CONFIGURED, "not_configured": True}
        msg = EmailMessage()
        msg["From"] = s["address"]
        msg["To"] = to_address
        msg["Subject"] = subject or "Message from JARVIS"
        msg.set_content(body)
        try:
            ctx = ssl.create_default_context()
            with smtplib.SMTP(s["smtp_host"], s["smtp_port"], timeout=30) as smtp:
                smtp.starttls(context=ctx)
                smtp.login(s["address"], s["password"])
                smtp.send_message(msg)
            return {"success": True, "to": to_address, "subject": msg["Subject"]}
        except smtplib.SMTPAuthenticationError:
            return {"success": False,
                    "reason": "Email login was rejected, Sir. Check the app password in Settings, Accounts."}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "reason": f"Sending failed ({type(exc).__name__}), Sir. The email was not sent."}
