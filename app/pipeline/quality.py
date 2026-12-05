"""Qualitätsfilter und Evidenz-Rangfolge – das Herzstück des Urquellen-Prinzips.

Regeln:
  1. Ohne DOI keine Studie (kein Blog, keine Pressemitteilung, kein Zitat vom Zitat).
  2. Zurückgezogene Studien fliegen raus.
  3. Preprints (nicht begutachtet) fliegen standardmäßig raus.
  4. Zeitschrift muss in PubMed oder einem seriösen Index (DOAJ/Kernbestand) stehen
     und darf nicht auf der eigenen Sperrliste stehen.
  5. Narrative Reviews sind Sekundärquellen -> wir folgen ihrer Literaturliste zur Urquelle.
"""
import math
import os
import re

LEVELS = {  # höher = stärkere Evidenz
    "Meta-Analyse": 6,
    "Systematisches Review": 5,
    "RCT": 4,
    "Kohortenstudie": 3,
    "Fall-Kontroll-/Querschnittsstudie": 2,
    "Narratives Review": 1,
    "Sonstige Studie": 1,
    "Tier-/Laborstudie": 0,
}

_BLOCKLIST_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "data", "blocklist_journals.txt")


def _blocklist() -> set[str]:
    try:
        with open(_BLOCKLIST_FILE, encoding="utf-8") as f:
            return {ln.strip().lower() for ln in f if ln.strip() and not ln.startswith("#")}
    except FileNotFoundError:
        return set()


def study_type(s: dict) -> str:
    pt = " ".join(s.get("pub_types") or []).lower()
    title = (s.get("title") or "").lower()
    journal = (s.get("journal") or "").lower()
    doi = (s.get("doi") or "").lower()
    text = f"{pt} {title}"
    if "meta-analysis" in text or "meta analysis" in text:
        return "Meta-Analyse"
    # Cochrane-Reviews sind immer systematische Übersichtsarbeiten – ältere Einträge sind in PubMed aber nur als „Review“ markiert
    if "systematic review" in text or "cochrane database" in journal or doi.startswith("10.1002/14651858"):
        return "Systematisches Review"
    if "randomized controlled trial" in pt or re.search(r"\brandomi[sz]ed\b.*\btrial\b", title):
        return "RCT"
    if re.search(r"\b(cohort|prospective|longitudinal)\b", text):
        return "Kohortenstudie"
    if re.search(r"\b(case-control|cross-sectional|survey)\b", text):
        return "Fall-Kontroll-/Querschnittsstudie"
    if re.search(r"\b(mice|mouse|rats?|in vitro|cell line|animal model)\b", text):
        return "Tier-/Laborstudie"
    if "review" in text:
        return "Narratives Review"
    return "Sonstige Studie"


def is_acceptable(s: dict, allow_preprints: bool = False) -> tuple[bool, str]:
    if not s.get("doi"):
        return False, "keine DOI"
    if s.get("retracted"):
        return False, "zurückgezogen"
    if s.get("preprint") and not allow_preprints:
        return False, "Preprint (nicht begutachtet)"
    if not s.get("abstract") or len(s["abstract"]) < 200:
        return False, "kein auswertbarer Abstract"
    if (s.get("journal") or "").lower() in _blocklist():
        return False, "Zeitschrift auf Sperrliste"
    if not s.get("indexed"):
        return False, "Zeitschrift nicht seriös indexiert"
    return True, ""


# Wörter, die in fast jeder Suchanfrage stehen und nichts über das Thema sagen
_GENERIC = {"randomized", "randomised", "controlled", "trial", "trials", "systematic", "review", "meta", "analysis",
            "effect", "effects", "association", "associated", "risk", "study", "studies", "versus", "with",
            "from", "healthy", "human", "humans", "prevention", "cohort"}
MIN_RELEVANZ = 0.25  # darunter passt eine Studie thematisch kaum zur Aussage


def _terms(queries: list[str]) -> set[str]:
    return {w for q in queries for w in re.findall(r"[a-z]{4,}", q.lower()) if w not in _GENERIC}


def relevance(s: dict, queries: list[str]) -> float:
    """Wie gut passt die Studie zum Thema? 0 = gar nicht, 1 = alle Suchbegriffe im Titel.

    Begriffe im Titel zählen doppelt. Verglichen wird über den Wortanfang (5 Buchstaben),
    damit „vaccine“/„vaccination“ oder „homeopathy“/„homoeopathy“ zusammenpassen.
    """
    terms = _terms(queries)
    if not terms:
        return 1.0
    def stems(text):
        return {w[:5] for w in re.findall(r"[a-z]{4,}", (text or "").lower().replace("oeo", "eo"))}
    title, abstract = stems(s.get("title")), stems(s.get("abstract"))
    points = sum(2 if t.replace("oeo", "eo")[:5] in title else 1 if t.replace("oeo", "eo")[:5] in abstract else 0
                 for t in terms)
    return points / (2 * len(terms))


def score(s: dict) -> float:
    """Sortierschlüssel: Evidenzstufe, Themen-Relevanz und Bedeutung (Zitationen) zusammen.

    Früher zählte die Evidenzstufe allein – dann verdrängte jede Meta-Analyse, auch eine kaum
    passende, die genau passenden Einzelstudien. Jetzt zählt Relevanz stark mit.
    """
    level = LEVELS[study_type(s)]
    year = s.get("year") or 1990
    cites = s.get("cited_by") or 0
    rel = s.get("relevanz", 1.0)
    return level * 100 + rel * 600 + math.log10(1 + cites) * 30 + min(year - 1990, 40)


def filter_and_rank(studies: list[dict], max_n: int = 10**6,
                    queries: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    keep, dropped = [], []
    for s in studies:
        ok, reason = is_acceptable(s)
        if ok and queries:
            s["relevanz"] = relevance(s, queries)
            if s["relevanz"] < MIN_RELEVANZ:
                ok, reason = False, "passt thematisch kaum zur Aussage"
        if ok:
            s["study_type"] = study_type(s)
            s["evidence_level"] = LEVELS[s["study_type"]]
            keep.append(s)
        else:
            dropped.append({"title": s.get("title"), "doi": s.get("doi"), "grund": reason})
    keep.sort(key=score, reverse=True)
    return keep[:max_n], dropped


def narrative_reviews(studies: list[dict]) -> list[dict]:
    return [s for s in studies if s.get("study_type") == "Narratives Review" and s.get("referenced_works")]


def relevant_to(s: dict, queries: list[str]) -> bool:
    """Grober Relevanztest für Werke aus Literaturlisten: mind. 2 Suchwörter im Titel/Abstract."""
    hay = f"{s.get('title','')} {s.get('abstract','')}".lower()
    words = {w for q in queries for w in re.findall(r"[a-z]{4,}", q.lower())}
    return sum(w in hay for w in words) >= 2
