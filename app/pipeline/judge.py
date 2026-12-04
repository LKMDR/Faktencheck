"""Bewertet je Studie: stützt sie die Behauptung, widerspricht sie, oder ist sie unklar?

Schutz vor KI-Erfindungen: Das Modell muss für jede Einordnung einen Satz WÖRTLICH aus dem
Abstract zitieren. Steht dieser Satz nicht im Abstract, wird die Einordnung verworfen.
"""
import re

from .llm import ask_json

SYSTEM = """Du bist ein strenger wissenschaftlicher Gutachter.
Du bekommst eine Behauptung und nummerierte Studien-Abstracts.
Für jede Studie notierst du zuerst in "befund", was die Studie gefunden hat, und entscheidest dann,
wie sich dieser Befund zur BEHAUPTUNG verhält (nicht, ob das Ergebnis "positiv" ist):
  "stuetzt"       = der Befund bestätigt die Behauptung
  "widerspricht"  = der Befund spricht gegen die Behauptung
  "unklar"        = Studie passt nicht genau, Ergebnis gemischt oder nicht aussagekräftig
Beispiele:
  Behauptung „Kreatin schadet den Nieren“, Befund „keine Verschlechterung der Nierenfunktion“ → widerspricht.
  Behauptung „Kreatin schadet den Nieren“, Befund „Nierenfunktion verschlechtert“ → stuetzt.
  Behauptung „Sport senkt Depressionsrisiko“, Befund „weniger Depressionen bei Aktiven“ → stuetzt.
Regeln:
- Urteile NUR anhand des Abstracts, nicht nach Vorwissen.
- "beleg" muss ein vollständiger Satz sein, wörtlich und unverändert aus dem Abstract kopiert.
- "kurz" = ein deutscher Satz, was die Studie gefunden hat (keine Übertreibung).
- Werte das HAUPTERGEBNIS der Studie für die Allgemeinbevölkerung bzw. die Gruppe, um die es in der Behauptung geht.
  Ergebnisse von Untergruppen (z. B. nur Leistungssportler, nur Kranke) zählen nicht als pro/contra, sondern als "unklar" mit Hinweis in "einschraenkung".
  Der "beleg" muss das Hauptergebnis wiedergeben, nicht eine Untergruppe.
- "design": "experimentell" (randomisiert/kontrolliert oder Meta-Analyse solcher Studien), "beobachtend" (Kohorte, Fall-Kontrolle, Querschnitt oder Meta-Analyse solcher Studien), sonst "sonstiges".
- "bezug": "direkt", wenn die Studie genau die Aussage der Behauptung prüft (gleiche Ursache, gleiche Wirkung, Menschen); "indirekt", wenn nur verwandt (andere Wirkung, z. B. ADHS-Diagnose statt kurzfristiges Verhalten, andere Gruppe, Tiere).
- Achte auf Unterschiede zwischen Behauptung und Studie (Tiere statt Menschen, andere Dosis, Korrelation statt Kausalität) und nenne sie in "einschraenkung".
- Wenn ein Abstract sagt, dass die methodisch besten Studien (geringes Verzerrungsrisiko, hohe Qualität) keinen Effekt zeigen, dann IST das das Hauptergebnis, auch wenn die Gesamtanalyse einen Effekt zeigt.
- Neuere und größere Übersichtsarbeiten wiegen schwerer als ältere, kleinere.
- "kausal" (einmal für die Behauptung): true, wenn die Behauptung Ursache und Wirkung behauptet ("macht", "verursacht", "verhindert", "senkt", "schadet").
Bewerte jede Studie genau einmal."""

SCHEMA = {
    "type": "object",
    "properties": {
        "kausal": {"type": "boolean", "description": "Behauptet die Aussage Ursache und Wirkung?"},
        "bewertungen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nr": {"type": "integer"},
                    "befund": {"type": "string", "description": "Was die Studie gefunden hat, ein Satz"},
                    "haltung": {"type": "string", "enum": ["stuetzt", "widerspricht", "unklar"]},
                    "beleg": {"type": "string", "description": "Ein Satz, wörtlich aus dem Abstract kopiert"},
                    "kurz": {"type": "string", "description": "Ein deutscher Satz: was die Studie gefunden hat"},
                    "einschraenkung": {"type": "string"},
                    "design": {"type": "string", "enum": ["experimentell", "beobachtend", "sonstiges"]},
                    "bezug": {"type": "string", "enum": ["direkt", "indirekt"]},
                },
                "required": ["nr", "befund", "haltung", "beleg", "kurz", "design", "bezug"],
            },
        }
    },
    "required": ["kausal", "bewertungen"],
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s%.,-]", "", text.lower())).strip()


def quote_is_verbatim(quote: str, abstract: str) -> bool:
    q = _norm(quote)
    return len(q) >= 25 and q in _norm(abstract)


BATCH = 5  # Studien pro Anfrage – kleiner = keine abgeschnittenen Antworten, genauer


def judge(claim: str, studies: list[dict]) -> dict:
    if not studies:
        return {"pro": [], "contra": [], "unklar": [], "kausal": False}
    judgements, causal_votes = [], []
    for start in range(0, len(studies), BATCH):
        chunk = studies[start:start + BATCH]
        listing = "\n\n".join(
            f"[{i}] {s['title']} ({s.get('year')}, {s['study_type']})\n{s['abstract'][:2500]}"
            for i, s in enumerate(chunk, start + 1)
        )
        data = ask_json(SYSTEM, f"Behauptung: {claim}\n\nStudien:\n{listing}", SCHEMA, max_tokens=4000)
        judgements.extend(data.get("bewertungen", []))
        causal_votes.append(bool(data.get("kausal")))
    return sort_judgements(studies, judgements, any(causal_votes))


def design_of(study: dict) -> str | None:
    """Studiendesign aus den Metadaten bestimmen – verlässlicher als die Einschätzung der KI.

    None = nicht eindeutig, dann gilt die Einschätzung der KI.
    """
    typ = study.get("study_type")
    text = f"{study.get('title', '')} {study.get('abstract', '')}".lower()
    randomized = bool(re.search(r"randomi[sz]ed|randomi[sz]ation|\brcts?\b|placebo-controlled", text))
    observational = bool(re.search(r"cohort|case-control|cross-sectional|observational|prospective stud", text))
    if typ == "RCT":
        return "experimentell"
    if typ in ("Kohortenstudie", "Fall-Kontroll-/Querschnittsstudie"):
        return "beobachtend"
    if typ in ("Meta-Analyse", "Systematisches Review"):
        if randomized and not observational:
            return "experimentell"
        if observational and not randomized:
            return "beobachtend"
    return None


def weight(item: dict, causal: bool) -> float:
    """Gewicht einer Studie für das Gesamturteil.

    Evidenzstufe als Basis; indirekte Studien zählen wenig; bei Ursache-Wirkungs-Aussagen
    zählen Beobachtungsstudien (nur Zusammenhang) halb so viel wie Experimente.
    """
    w = float(item["evidenzstufe"])
    if item.get("bezug") == "indirekt":
        w *= 0.3
    if causal and item.get("design") == "beobachtend":
        w *= 0.5
    return w


def sort_judgements(studies: list[dict], judgements: list[dict], causal: bool = False) -> dict:
    result = {"pro": [], "contra": [], "unklar": [], "kausal": causal}
    for j in judgements:
        if not isinstance(j, dict):  # unerwartetes Format der KI – überspringen statt abstürzen
            continue
        try:
            idx = int(j.get("nr", 0)) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= idx < len(studies):
            continue
        s = studies[idx]
        haltung = {"stuetzt": "pro", "widerspricht": "contra"}.get(j.get("haltung"), j.get("haltung", "unklar"))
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
            "design": design_of(s) or j.get("design") or "sonstiges",
            "bezug": j.get("bezug") or "direkt",
        })
    return result


def verdict(buckets: dict) -> str:
    """Neutrale Zusammenfassung der Studienlage – bewusst kein 'wahr/falsch'."""
    causal = bool(buckets.get("kausal"))
    pro = sum(weight(i, causal) for i in buckets["pro"])
    contra = sum(weight(i, causal) for i in buckets["contra"])
    if pro == contra == 0:
        return "Keine belastbaren Studien gefunden"
    thin = " (dünne Studienlage)" if max(pro, contra) < 4 else ""
    if pro >= 2 * contra:
        return "Studienlage stützt die Aussage überwiegend" + thin
    if contra >= 2 * pro:
        return "Studienlage spricht überwiegend gegen die Aussage" + thin
    return "Studienlage ist gemischt"
