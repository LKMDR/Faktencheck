"""Gesamter Ablauf: Transkript -> Behauptungen -> Studien -> Urquellen -> Pro/Contra."""
from . import cache
from .claims import extract_claims
from .judge import judge, verdict
from .quality import filter_and_rank, narrative_reviews, relevant_to
from .search import fetch_openalex_ids, merge_by_doi, search_all


def check_claim(claim: str, queries: list[str]) -> dict:
    cached = cache.get(claim)
    if cached:
        return cached

    raw = search_all(queries)
    studies, dropped = filter_and_rank(raw)

    # Urquellen-Prinzip: Narrative Reviews durch die Originalstudien aus ihrer Literaturliste ersetzen.
    replaced: set[str] = set()
    for review in narrative_reviews(studies):
        try:
            refs = [r for r in fetch_openalex_ids(review["referenced_works"]) if relevant_to(r, queries)]
        except Exception as err:
            print(f"[urquelle] Literaturliste nicht abrufbar: {err}")
            continue
        if refs:
            replaced.add(review["doi"])
            dropped.append({"title": review["title"], "doi": review["doi"],
                            "grund": "Sekundärquelle – ersetzt durch zitierte Originalstudien"})
            raw.extend(refs)
    more_dropped: list = []
    if replaced:
        raw = [s for s in raw if s["doi"] not in replaced]
        studies, more_dropped = filter_and_rank(merge_by_doi(raw))

    buckets = judge(claim, studies[:14])
    result = {
        "behauptung": claim,
        "ergebnis": verdict(buckets),
        "pro": buckets["pro"],
        "contra": buckets["contra"],
        "unklar": buckets["unklar"],
        "aussortiert": len(dropped) + len(more_dropped),
    }
    cache.put(claim, result)
    return result


def check_transcript(transcript: str) -> dict:
    claims = extract_claims(transcript)
    return {
        "transkript": transcript,
        "behauptungen": [check_claim(c["claim"], c["queries"]) for c in claims],
        "hinweis": "Automatische Auswertung von Studien-Abstracts. Keine medizinische Beratung. "
                   "Bitte die verlinkten Originalstudien selbst prüfen.",
    }
