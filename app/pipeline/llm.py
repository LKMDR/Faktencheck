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
USAGE = {"input": 0, "output": 0}  # Verbrauch seit Programmstart (für Kostenvergleich)


def ask(system: str, user: str, max_tokens: int = 2000) -> str:
    resp = _call({
        "model": MODEL,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    })
    return "".join(b.get("text", "") for b in resp.get("content", []))


def _call(payload: dict) -> dict:
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY fehlt (siehe .env.example)")
    if any(ch.isspace() for ch in key):
        raise RuntimeError("ANTHROPIC_API_KEY enthält Leerzeichen oder einen Zeilenumbruch – bitte neu und in einer Zeile einfügen")
    resp = post_json(API_URL, payload, {"x-api-key": key, "anthropic-version": "2023-06-01"})
    usage = resp.get("usage") or {}
    USAGE["input"] += int(usage.get("input_tokens") or 0)
    USAGE["output"] += int(usage.get("output_tokens") or 0)
    return resp


def ask_json(system: str, user: str, schema: dict, max_tokens: int = 2000) -> dict:
    """Fragt das Modell mit festem Antwortformat (Tool-Aufruf mit JSON-Schema).

    Die API liefert die Antwort dann als fertig geparstes Objekt – kein fehleranfälliges
    Herauslesen von JSON aus Text, auch wenn Zitate Anführungszeichen enthalten.
    """
    resp = _call({
        "model": MODEL,
        "max_tokens": max_tokens,
        "system": system + "\nGib deine Antwort ausschließlich über das Werkzeug „antwort“.",
        "messages": [{"role": "user", "content": user}],
        "tools": [{"name": "antwort", "description": "Strukturierte Antwort", "input_schema": schema}],
        "tool_choice": {"type": "tool", "name": "antwort"},
    })
    if resp.get("stop_reason") == "max_tokens":
        raise ValueError("Antwort der KI wurde abgeschnitten (Längenlimit) – weniger Studien pro Anfrage schicken")
    for block in resp.get("content", []):
        if block.get("type") == "tool_use":
            return block.get("input") or {}
    raise ValueError("Modell hat keine strukturierte Antwort geliefert")


def extract_json(text: str):
    match = re.search(r"(\{.*\}|\[.*\])", text, re.S)
    if not match:
        raise ValueError("Modell hat kein JSON geliefert")
    return json.loads(match.group(1))
