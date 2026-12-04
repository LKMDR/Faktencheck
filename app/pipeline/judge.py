"""Bewertet je Studie: stützt sie die Behauptung, widerspricht sie, oder ist sie unklar?

Schutz vor KI-Erfindungen: Das Modell muss für jede Einordnung einen Satz WÖRTLICH aus dem
Abstract zitieren. Steht dieser Satz nicht im Abstract, wird die Einordnung verworfen.
"""
import re

from .llm import ask_json

SYSTEM = """Du bist ein strenger wissenschaftlicher Gutachter.
Du bekommst eine Behauptung und nummerierte Studien-Abstracts.
Für jede Studie entscheidest du:
  "pro"     = das Ergebnis der Studie stützt die Behauptung
  "contra"  = das Ergebnis widerspricht der Behauptung
  "unklar"  = Studie passt nicht genau, Ergebnis gemischt oder nicht aussagekräftig
Regeln:
- Urteile NUR anhand des Abstracts, nicht nach Vorwissen.
- "beleg" muss ein vollständiger Satz sein, wörtlich und unverändert aus dem Abstract kopiert.
- "kurz" = ein deutscher Satz, was die Studie gefunden hat (keine Übertreibung).
- Achte auf Unterschiede zwischen Behauptung und Studie (Tiere statt Menschen, andere Dosis, Korrelation statt Kausalität) und nenne sie in "einschraenkung".
Bewerte jede Studie genau einmal."""

SCHEMA = {
    "type": "object",
    "properties": {
        "bewertungen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nr": {"type": "integer"},
                    "haltung": {"type": "string", "enum": ["pro", "contra", "unklar"]},
                    "beleg": {"type": "string", "description": "Ein Satz, wörtlich aus dem Abstract kopiert"},
                    "kurz": {"type": "string", "description": "Ein deutscher Satz: was die Studie gefunden hat"},
                    "einschraenkung": {"type": "string"},
                },
                "required": ["nr", "haltung", "beleg", "kurz"],
            },
        }
    },
    "required": ["bewertungen"],
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s%.,-]", "", text.lower())).strip()


def quote_is_verbatim(quote: str, abstract: str) -> bool:
    q = _norm(quote)
    return len(q) >= 25 and q in _norm(abstract)


def judge(claim: str, studies: list[dict]) -> dict:
    if not studies:
        return {"pro": [], "contra": [], "unklar": []}
    listing = "\n\n".join(
        f"[{i}] {s['title']} ({s.get('year')}, {s['study_type']})\n{s['abstract'][:2500]}"
        for i, s in enumerate(studies, 1)
    )
    data = ask_json(SYSTEM, f"Behauptung: {claim}\n\nStudien:\n{listing}", SCHEMA, max_tokens=4000)
    return sort_judgements(studies, data.get("bewertungen", []))


def sort_judgements(studies: list[dict], judgements: list[dict]) -> dict:
    result = {"pro": [], "contra": [], "unklar": []}
    for j in judgements:
        idx = j.get("nr", 0) - 1
        if not 0 <= idx < len(studies):
            continue
        s = studies[idx]
        haltung = j.get("haltung", "unklar")
        if haltung not in result or not quote_is_verbatim(j.get("beleg", ""), s["abstract"]):
            haltung = "unklar"  # nicht belegbar -> nicht als Pro/Contra werten
        result[haltung].append({
            "titel": s["title"],
            "jahr": s.get("year"),
            "zeitschrift": s.get("journal"),
            "studientyp": s["study_type"],
            "evidenzstufe": s["evidence_level"],
            "doi": s["doi"],
            "link": f"https://doi.org/{s['doi']}",
            "beleg": j.get("beleg") if haltung != "unklar" else None,
            "kurz": j.get("kurz"),
            "einschraenkung": j.get("einschraenkung") or None,
        })
    return result


def verdict(buckets: dict) -> str:
    """Neutrale Zusammenfassung der Studienlage – bewusst kein 'wahr/falsch'."""
    def weight(items):
        return sum(i["evidenzstufe"] for i in items)
    pro, contra = weight(buckets["pro"]), weight(buckets["contra"])
    if pro == contra == 0:
        return "Keine belastbaren Studien gefunden"
    thin = " (dünne Studienlage)" if max(pro, contra) < 4 else ""
    if pro >= 2 * contra:
        return "Studienlage stützt die Aussage überwiegend" + thin
    if contra >= 2 * pro:
        return "Studienlage spricht überwiegend gegen die Aussage" + thin
    return "Studienlage ist gemischt"
