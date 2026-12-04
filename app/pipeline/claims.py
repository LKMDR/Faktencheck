"""Transkript -> prüfbare Behauptungen + Suchbegriffe."""
from .llm import ask_json

SYSTEM = """Du extrahierst wissenschaftlich prüfbare Behauptungen aus dem Transkript eines Kurzvideos.
Regeln:
- Nur Aussagen, die sich mit Studien prüfen lassen (Gesundheit, Ernährung, Psychologie, Naturwissenschaft, Wirtschaft).
- Meinungen, Witze, Werbung und Selbstverständlichkeiten ignorieren.
- Formuliere jede Behauptung präzise und neutral, so wie sie im Video gemeint ist. Nichts hinzuerfinden.
- Für jede Behauptung: 2 englische Suchanfragen für wissenschaftliche Datenbanken (kurz, Fachbegriffe, z. B. "caffeine slow wave sleep").
- Maximal 5 Behauptungen, die wichtigste zuerst.
Wenn nichts prüfbar ist: leere Liste."""

SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "queries": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["claim", "queries"],
            },
        }
    },
    "required": ["claims"],
}


def extract_claims(transcript: str) -> list[dict]:
    data = ask_json(SYSTEM, f"Transkript:\n\"\"\"\n{transcript[:12000]}\n\"\"\"", SCHEMA)
    claims = []
    for c in data.get("claims", [])[:5]:
        if c.get("claim") and c.get("queries"):
            claims.append({"claim": c["claim"].strip(), "queries": [q.strip() for q in c["queries"][:3]]})
    return claims
