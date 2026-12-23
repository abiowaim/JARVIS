"""v2.0.5: domain-biased STT initial_prompt construction."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from jarvis.voice import build_initial_prompt, resolve_stt_model  # noqa: E402


def test_prompt_contains_domain_vocabulary():
    prompt = build_initial_prompt({})
    for word in ("Jarvis", "Chrome", "YouTube", "WhatsApp", "chess.com",
                 "Lahore", "volume", "screenshot"):
        assert word in prompt


def test_prompt_includes_contact_names():
    cfg = {"contacts": [{"name": "Ahmed", "phone": "+92"},
                        {"name": "Fatima", "email": "f@example.com"},
                        {"name": ""}, {"bad": True}, "junk"]}
    prompt = build_initial_prompt(cfg)
    assert "Ahmed" in prompt and "Fatima" in prompt


def test_prompt_handles_missing_config():
    assert "Jarvis" in build_initial_prompt(None)


def test_resolve_stt_model_variants():
    # v2.1.0: default Roman Urdu -> multilingual small; English-only
    # models only stay when language is English.
    assert resolve_stt_model({}) == "small"
    assert resolve_stt_model({"voice": {"stt_model": "base.en"}}) == "small"
    en = {"general": {"language": "en"}}
    assert resolve_stt_model({**en, "voice": {"stt_model": "base"}}) == "base.en"
    assert resolve_stt_model({**en, "voice": {"stt_model": "small.en"}}) == "small.en"
