"""Zugriff auf das Sprachmodell (Anthropic Messages API).

Modell per Umgebungsvariable wählbar. Standard ist das günstigste Modell,
weil jeder Check Geld kostet.
"""
import json
import os
import re

from .http import post_json

API_URL = "https://api.anthropic.com/v1/messages"
MODEL = os.getenv("LLM_MODEL", "claude-haiku-5-5")


def ask(system: str, user: str, max_tokens: int = 2000) -> str:
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY fehlt (siehe .env.example)")
    if any(ch.isspace() for ch in key):
        raise RuntimeError("ANTHROPIC_API_KEY enthält Leerzeichen oder einen Zeilenumbruch – bitte neu und in einer Zeile einfügen")
    resp = post_json(
        API_URL,
        {
            "model": MODEL,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        },
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    return "".join(b.get("text", "") for b in resp.get("content", []))


def ask_json(system: str, user: str, max_tokens: int = 2000):
    """Fragt das Modell und liest die erste JSON-Struktur aus der Antwort."""
    text = ask(system + "\nAntworte ausschließlich mit gültigem JSON.", user, max_tokens)
    return extract_json(text)


def extract_json(text: str):
    match = re.search(r"(\{.*\}|\[.*\])", text, re.S)
    if not match:
        raise ValueError("Modell hat kein JSON geliefert")
    return json.loads(match.group(1))
