"""Gesamter Ablauf: Transkript -> Behauptungen -> Studien -> Urquellen -> Volltext -> dafür/dagegen.

Die App urteilt nicht über die Behauptung – sie legt die Studien beider Seiten offen.
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import cache
from .claims import extract_claims
from .fulltext import load_context
from .judge import judge, overview, reading_hints
from .quality import filter_and_rank, narrative_reviews, relevant_to
from .search import fetch_openalex_ids, merge_by_doi, search_all


MAX_STUDIEN = 12  # so viele Studien werden gelesen und eingeordnet (Kosten und Wartezeit)


def _noop(_text: str) -> None:
    pass


def check_claim(claim: str, queries: list[str], progress=_noop) -> dict:
    diagnose = os.getenv("DIAGNOSE") == "1"
    cached = None if diagnose else cache.get(claim)
    if cached:
        progress("Diese Aussage wurde kürzlich schon geprüft – Ergebnis aus dem Zwischenspeicher")
        return cached

    progress("Suche Studien in PubMed und OpenAlex")
    ausgefallen: list[str] = []  # Quellen, die nicht erreichbar waren -> Ergebnis unvollständig
    raw = search_all(queries, fehler=ausgefallen)
    raw_titles = [s.get("title", "") for s in raw]
    studies, dropped = filter_and_rank(raw, queries=queries)
    progress(f"{len(raw)} Treffer gefunden – prüfe Urquellen (DOI, zurückgezogen, Preprint, Zeitschrift)")

    # Urquellen-Prinzip: Narrative Reviews durch die Originalstudien aus ihrer Literaturliste ersetzen.
    replaced: set[str] = set()
    for review in narrative_reviews(studies[:MAX_STUDIEN]):
        try:
            refs = [r for r in fetch_openalex_ids(review["referenced_works"]) if relevant_to(r, queries)]
        except Exception as err:
            print(f"[urquelle] Literaturliste nicht abrufbar: {err}")
            if "Literaturlisten von Übersichtsarbeiten" not in ausgefallen:
                ausgefallen.append("Literaturlisten von Übersichtsarbeiten")
            continue
        if refs:
            replaced.add(review["doi"])
            dropped.append({"title": review["title"], "doi": review["doi"],
                            "grund": "Sekundärquelle – ersetzt durch zitierte Originalstudien"})
            raw.extend(refs)
    more_dropped: list = []
    if replaced:
        raw = [s for s in raw if s["doi"] not in replaced]
        studies, more_dropped = filter_and_rank(merge_by_doi(raw), queries=queries)

    cut = studies[MAX_STUDIEN:]
    progress(f"Lese Volltexte der {min(len(studies), MAX_STUDIEN)} aussagekräftigsten Studien, wo frei verfügbar")
    with ThreadPoolExecutor(max_workers=4) as pool:  # Kontext: Volltext lesen, wo frei verfügbar
        selected = list(pool.map(load_context, studies[:MAX_STUDIEN]))
    progress("Ordne die Studien ein – zwei unabhängige Prüfungen, Zitate werden kontrolliert")
    buckets = judge(claim, selected)
    luecken = [f"{name} war nicht erreichbar" for name in ausgefallen] + buckets.get("luecken", [])
    hinweise = reading_hints(buckets)
    if luecken:
        hinweise.insert(0, "Teilergebnis: " + "; ".join(luecken) + ". Später erneut prüfen kann mehr Studien zeigen.")
    result = {
        "behauptung": claim,
        "geprueft_am": time.strftime("%Y-%m-%d"),
        "version": cache.PIPELINE_VERSION,
        "vollstaendig": not luecken,
        "luecken": luecken,
        "uebersicht": overview(buckets),
        "lesehilfen": hinweise,
        "pro": buckets["pro"],
        "contra": buckets["contra"],
        "unklar": buckets["unklar"],
        "aussortiert": [{"titel": d.get("title"), "doi": d.get("doi"), "grund": d.get("grund")}
                        for d in dropped + more_dropped]
                       + [{"titel": c.get("title"), "doi": c.get("doi"),
                           "grund": f"nicht unter den {MAX_STUDIEN} aussagekräftigsten Treffern"} for c in cut],
    }
    if diagnose:  # nur für den Qualitätstest: an welcher Stelle gehen Studien verloren?
        result["_diagnose"] = {"roh": raw_titles}
        return result
    cache.put(claim, result)  # speichert nur vollständige Ergebnisse
    return result


def check_transcript(transcript: str, progress=_noop) -> dict:
    progress("Suche prüfbare Aussagen im Video")
    claims = extract_claims(transcript)
    progress(f"{len(claims)} prüfbare Aussage(n) gefunden" if claims else "Keine prüfbare Aussage gefunden")
    results = []
    for i, c in enumerate(claims, 1):
        prefix = f"Aussage {i} von {len(claims)}: " if len(claims) > 1 else ""
        results.append(check_claim(c["claim"], c["queries"], lambda t, p=prefix: progress(p + t)))
    progress("Fertig")
    return {
        "transkript": transcript,
        "behauptungen": results,
        "hinweis": "Diese App bewertet keine Aussagen. Sie zeigt Studien, die dafür und dagegen sprechen – "
                   "automatisch ausgewählt und eingeordnet, deshalb können Fehler passieren. "
                   "Öffne die Originalstudien und bilde dir deine eigene Meinung. Keine medizinische Beratung.",
    }
