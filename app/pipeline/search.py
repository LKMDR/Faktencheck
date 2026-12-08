"""Studiensuche in freien Wissenschaftsdatenbanken.

Quellen:
  - PubMed (NCBI E-utilities): Medizin/Gesundheit, liefert verlässliche Studientypen
  - OpenAlex: alle Fachgebiete, liefert Zitationsgraph (für die Suche nach der Urquelle)

Jede Studie wird in ein einheitliches dict überführt:
  {doi, title, year, journal, abstract, pub_types, source_db, retracted, preprint,
   cited_by, openalex_id, referenced_works}
"""
import os
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

from .http import get_json, get_text

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
OPENALEX = "https://api.openalex.org/works"
NCBI_KEY = os.getenv("NCBI_API_KEY")          # optional, erhöht das Limit
OPENALEX_KEY = os.getenv("OPENALEX_API_KEY")  # optional bzw. je nach OpenAlex-Regeln nötig
CONTACT = os.getenv("CONTACT_EMAIL", "kontakt@example.com")


# ---------------------------------------------------------------- PubMed
def search_pubmed(query: str, limit: int = 8) -> list[dict]:
    params = {"db": "pubmed", "term": f"({query}) AND hasabstract", "retmode": "json",
              "retmax": limit, "sort": "relevance"}
    if NCBI_KEY:
        params["api_key"] = NCBI_KEY
    ids = get_json(f"{EUTILS}/esearch.fcgi", params)["esearchresult"].get("idlist", [])
    if not ids:
        return []
    fetch = {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"}
    if NCBI_KEY:
        fetch["api_key"] = NCBI_KEY
    return parse_pubmed_xml(get_text(f"{EUTILS}/efetch.fcgi", fetch))


def parse_pubmed_xml(xml: str) -> list[dict]:
    out = []
    for art in ET.fromstring(xml).findall(".//PubmedArticle"):
        # Nur die IDs der Studie selbst – NICHT die ArticleIdList der zitierten Literatur (ReferenceList)!
        doi = None
        for aid in art.findall("./PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi" and aid.text:
                doi = aid.text.strip().lower()
                break
        pmcid = None  # ID des frei zugänglichen Volltexts in PubMed Central, falls vorhanden
        for aid in art.findall("./PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "pmc" and aid.text:
                pmcid = aid.text.strip()
        if doi is None:  # Fallback: DOI direkt am Artikel (ELocationID)
            for eid in art.findall(".//Article/ELocationID"):
                if eid.get("EIdType") == "doi" and eid.text:
                    doi = eid.text.strip().lower()
                    break
        abstract = " ".join("".join(t.itertext()).strip() for t in art.findall(".//Abstract/AbstractText"))
        pub_types = [p.text for p in art.findall(".//PublicationTypeList/PublicationType") if p.text]
        year = art.findtext(".//JournalIssue/PubDate/Year") or art.findtext(".//ArticleDate/Year")
        if not year:  # z. B. <MedlineDate>1995 Nov 22-29</MedlineDate>
            m = re.match(r"(\d{4})", art.findtext(".//JournalIssue/PubDate/MedlineDate") or "")
            year = m.group(1) if m else None
        out.append({
            "doi": doi,
            "pmid": art.findtext(".//PMID"),
            "pmcid": pmcid,
            "title": "".join(art.find(".//ArticleTitle").itertext()).strip() if art.find(".//ArticleTitle") is not None else "",
            "year": int(year) if year and year.isdigit() else None,
            "journal": art.findtext(".//Journal/Title") or "",
            "abstract": abstract,
            "pub_types": pub_types,
            "source_db": "pubmed",
            "retracted": "Retracted Publication" in pub_types,
            "preprint": "Preprint" in pub_types,
            "cited_by": None,
            "indexed": True,  # in PubMed/MEDLINE gelistet
            "openalex_id": None,
            "referenced_works": [],
        })
    return out


# ---------------------------------------------------------------- OpenAlex
_SELECT = ("id,doi,title,publication_year,type,primary_location,abstract_inverted_index,"
           "cited_by_count,is_retracted,referenced_works")


def _openalex_params(extra: dict) -> dict:
    p = {"mailto": CONTACT, "select": _SELECT, **extra}
    if OPENALEX_KEY:
        p["api_key"] = OPENALEX_KEY
    return p


def search_openalex(query: str, limit: int = 8, sort: str | None = None) -> list[dict]:
    params = {"search": query, "filter": "has_doi:true,is_retracted:false,has_abstract:true", "per-page": limit}
    if sort:
        params["sort"] = sort
    data = get_json(OPENALEX, _openalex_params(params))
    return [openalex_to_study(w) for w in data.get("results", [])]


def search_classics(query: str, limit: int = 8) -> list[dict]:
    """Die meistzitierten Arbeiten zum Thema – findet Klassiker, die bei normaler Suche zu weit unten landen."""
    return search_openalex(query, limit, sort="cited_by_count:desc")


def fill_missing_abstracts(studies: list[dict]) -> None:
    """Fehlt einer Studie die Zusammenfassung, wird sie über die DOI bei PubMed nachgeladen."""
    missing = [s for s in studies if s.get("doi") and len(s.get("abstract") or "") < 200][:15]

    def fill(s):
        try:
            ids = get_json(f"{EUTILS}/esearch.fcgi", {"db": "pubmed", "term": f"{s['doi']}[doi]", "retmode": "json",
                                                     **({"api_key": NCBI_KEY} if NCBI_KEY else {})})["esearchresult"].get("idlist", [])
            if not ids:
                return
            found = parse_pubmed_xml(get_text(f"{EUTILS}/efetch.fcgi", {"db": "pubmed", "id": ids[0], "retmode": "xml",
                                                                         **({"api_key": NCBI_KEY} if NCBI_KEY else {})}))
            if found and len(found[0]["abstract"]) > len(s.get("abstract") or ""):
                s["abstract"] = found[0]["abstract"]
                s["pub_types"] = list(set((s.get("pub_types") or []) + found[0]["pub_types"]))
                s["indexed"] = True
                s["pmcid"] = s.get("pmcid") or found[0].get("pmcid")
        except Exception as err:
            print(f"[abstract] {s.get('doi')}: {err}")

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(fill, missing))


def fetch_openalex_ids(ids: list[str]) -> list[dict]:
    """Holt mehrere OpenAlex-Werke per ID (z. B. die Literaturliste eines Reviews)."""
    if not ids:
        return []
    short = [i.rsplit("/", 1)[-1] for i in ids[:50]]
    data = get_json(OPENALEX, _openalex_params({"filter": "openalex_id:" + "|".join(short), "per-page": 50}))
    return [openalex_to_study(w) for w in data.get("results", [])]


def openalex_to_study(w: dict) -> dict:
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    doi = (w.get("doi") or "").replace("https://doi.org/", "").lower() or None
    return {
        "doi": doi,
        "pmid": None,
        "pmcid": None,
        "title": w.get("title") or "",
        "year": w.get("publication_year"),
        "journal": src.get("display_name") or "",
        "abstract": rebuild_abstract(w.get("abstract_inverted_index")),
        "pub_types": [w.get("type") or ""],
        "source_db": "openalex",
        "retracted": bool(w.get("is_retracted")),
        "preprint": w.get("type") == "preprint" or src.get("type") == "repository",
        "cited_by": w.get("cited_by_count"),
        "indexed": bool(src.get("is_in_doaj") or src.get("is_core")),
        "openalex_id": w.get("id"),
        "referenced_works": w.get("referenced_works") or [],
    }


def rebuild_abstract(inv: dict | None) -> str:
    """OpenAlex speichert Abstracts als invertierten Index -> zurück in Fließtext."""
    if not inv:
        return ""
    pos = [(i, word) for word, idxs in inv.items() for i in idxs]
    return " ".join(word for _, word in sorted(pos))


# ---------------------------------------------------------------- Kombiniert
def expand_queries(queries: list[str]) -> list[str]:
    """Ergänzt gezielte Suchen, damit Schlüsselstudien BEIDER Seiten nicht fehlen.

    - stärkste Studientypen (randomisierte Studien, Übersichtsarbeiten)
    - ausdrücklich Studien ohne Effekt, damit die Gegenseite nicht untergeht
      (Studien mit „Effekt gefunden“ werden häufiger veröffentlicht und häufiger gefunden)
    """
    base = queries[0] if queries else ""
    extra = [f"{base} randomized controlled trial", f"{base} systematic review meta-analysis",
             f"{base} no effect", f"{base} no association"]
    out: list[str] = []
    for q in list(queries) + extra:
        if q and q not in out:
            out.append(q)
    return out


def search_all(queries: list[str], per_query: int = 8, fehler: list | None = None) -> list[dict]:
    """Alle Suchanfragen in beiden Datenbanken gleichzeitig (statt nacheinander).

    fehler: Liste, in die die Namen ausgefallener Quellen eingetragen werden. Dann weiß der
    Aufrufer, dass das Ergebnis unvollständig ist (und speichert es nicht dauerhaft).
    """
    quellen = (("PubMed", search_pubmed), ("OpenAlex", search_openalex))
    jobs = [(name, fn, q) for q in expand_queries(queries) for name, fn in quellen]
    jobs += [("OpenAlex", search_classics, q) for q in queries[:2]]  # Klassiker: meistzitierte Arbeiten

    def run(job):
        name, fn, q = job
        try:
            return fn(q, per_query)
        except Exception as err:  # eine Quelle darf ausfallen, die andere läuft weiter
            print(f"[search] {name} fehlgeschlagen: {err}")
            if fehler is not None and name not in fehler:
                fehler.append(name)
            return []

    studies: list[dict] = []
    # PubMed erlaubt ohne Schlüssel nur ~3 Anfragen/Sekunde – daher höchstens 3 gleichzeitig
    with ThreadPoolExecutor(max_workers=3) as pool:
        for found in pool.map(run, jobs):
            studies.extend(found)
    merged = merge_by_doi(studies)
    fill_missing_abstracts(merged)
    return merged


def merge_by_doi(studies: list[dict]) -> list[dict]:
    """Dubletten zusammenführen. PubMed-Daten (Studientyp) haben Vorrang, OpenAlex ergänzt."""
    merged: dict[str, dict] = {}
    by_title: dict[str, str] = {}
    for s in studies:
        tkey = re.sub(r"[^a-z0-9]", "", (s["title"] or "").lower())[:120]
        key = s["doi"] or tkey
        if key not in merged and tkey and tkey in by_title:
            key = by_title[tkey]  # gleiche Studie, nur anders gefunden
        if key not in merged:
            if tkey:
                by_title[tkey] = key
            merged[key] = s
            continue
        m = merged[key]
        for field in ("cited_by", "openalex_id", "pmcid"):
            m[field] = m.get(field) or s.get(field)
        m["referenced_works"] = m["referenced_works"] or s["referenced_works"]
        m["retracted"] = m["retracted"] or s["retracted"]
        m["indexed"] = m["indexed"] or s["indexed"]
        if len(s["abstract"]) > len(m["abstract"]):
            m["abstract"] = s["abstract"]
    return list(merged.values())
