"""Gesamter Ablauf: Transkript -> Behauptungen -> Studien -> Urquellen -> Volltext -> dafür/dagegen.

Die App urteilt nicht über die Behauptung – sie legt die Studien beider Seiten offen.
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import cache
from .claims import extract_claims, hinweise_fuer, karte
from .schutz import HINWEIS_SENSIBEL, anwenden, bewerten, sensibel
from .fulltext import load_context
from .judge import judge, konsens, konsens_satz, overview, reading_hints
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
    themen_sensibel = sensibel([claim])  # aus der Behauptung allein, damit Zwischenspeicher und Bot gleich urteilen
    buckets = judge(claim, selected, streng=bool(themen_sensibel))
    luecken = [f"{name} war nicht erreichbar" for name in ausgefallen] + buckets.get("luecken", [])
    hinweise = reading_hints(buckets)
    einig = konsens(buckets)
    if einig:
        hinweise.insert(0, konsens_satz(einig, buckets))
    if themen_sensibel:
        hinweise.append(HINWEIS_SENSIBEL)
    if luecken:
        hinweise.insert(0, "Teilergebnis: " + "; ".join(luecken) + ". Später erneut prüfen kann mehr Studien zeigen.")
    result = {
        "behauptung": claim,
        "geprueft_am": time.strftime("%Y-%m-%d"),
        "version": cache.PIPELINE_VERSION,
        "vollstaendig": not luecken,
        "luecken": luecken,
        "konsens": einig,
        "sensibel": themen_sensibel,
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


def _schutz(c: dict) -> dict:
    return bewerten([c.get("claim", ""), c.get("original", "")], c.get("gesundheit"))


def check_transcript(transcript: str, progress=_noop) -> dict:
    progress("Suche Aussagen im Video")
    claims = extract_claims(transcript)
    wiss = [c for c in claims if c["art"] == "wissenschaftlich"]
    if not claims:
        progress("Keine Aussage gefunden")
    elif wiss:
        progress(f"{len(wiss)} mit Studien prüfbare Aussage(n) gefunden")
    else:
        progress("Die Aussagen im Video lassen sich nicht mit Studien prüfen")
    results = []
    for i, c in enumerate(wiss, 1):
        prefix = f"Aussage {i} von {len(wiss)}: " if len(wiss) > 1 else ""
        res = dict(check_claim(c["claim"], c["queries"], lambda t, p=prefix: progress(p + t)))
        extra = hinweise_fuer(c)  # feste Hinweise je nach Herkunft (Zitat, Produkt, neue Studie …)
        res["lesehilfen"] = extra + list(res.get("lesehilfen", []))
        res.update({"original": c.get("original"), "art": "wissenschaftlich", "pruefbar": True})
        # Schutzstufe: feste Warnungen und Hilfsangebote bei Medikamenten, Krebs, Kindern, Krisen …
        results.append(anwenden(res, _schutz(c)))
    for c in claims:
        if c["art"] != "wissenschaftlich":
            k = karte(c)
            schutz = _schutz(c)
            k.update({"schutzstufe": schutz["stufe"], "warnung": schutz["warnung"],
                      "lesehilfen": schutz["hinweise"] if schutz["stufe"] != "normal" else []})
            results.append(k)
    progress("Fertig")
    return {
        "transkript": transcript,
        "behauptungen": results,
        "anzahl_geprueft": len(wiss),
        "hinweis": "Diese App bewertet keine Aussagen. Sie zeigt Studien, die dafür und dagegen sprechen – "
                   "automatisch ausgewählt und eingeordnet, deshalb können Fehler passieren. "
                   "Ob ein Video echt ist und wer darin spricht, prüfen wir nicht. "
                   "Öffne die Originalstudien und bilde dir deine eigene Meinung. Keine medizinische Beratung.",
    }
