"""Kontext der Studie: Volltext lesen, wo er frei verfügbar ist.

Ein Abstract ist eine Zusammenfassung und kann täuschen. Beispiel Kreatin: Im Abstract steht
„Serumkreatinin stieg“ – erst die Diskussion erklärt, dass das am Kreatin-Stoffwechsel liegt und
kein Nierenschaden ist. Deshalb lesen wir bei frei zugänglichen Studien (Open Access, über Europe PMC)
zusätzlich Ergebnisse, Diskussion, Schlussfolgerung und Limitationen.

Nicht frei zugängliche Studien bleiben auf das Abstract beschränkt – das wird in der App angezeigt.
"""
import os
import re
import xml.etree.ElementTree as ET

from .http import get_json, get_text

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

# Abschnitte, die für das Verständnis zählen, und wie viel wir davon höchstens lesen (Zeichen)
SECTIONS = [
    ("Ergebnisse", r"result|finding", 3500),
    ("Diskussion", r"discussion", 3000),
    ("Limitationen", r"limitation|strength", 1500),
    ("Schlussfolgerung", r"conclusion|summary", 1000),
]


def find_pmcid(doi: str) -> str | None:
    """Sucht die frei zugängliche Volltext-ID (PMCID) zu einer DOI. None = kein freier Volltext."""
    data = get_json(f"{EPMC}/search", {"query": f'DOI:"{doi}"', "format": "json", "resultType": "lite"}, timeout=8)
    for hit in data.get("resultList", {}).get("result", []):
        if hit.get("pmcid") and hit.get("isOpenAccess") == "Y":
            return hit["pmcid"]
    return None


def _text(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def extract_sections(xml: str) -> dict[str, str]:
    """Liest aus dem JATS-XML die wichtigen Abschnitte des Hauptteils (ohne Literaturliste)."""
    root = ET.fromstring(xml)
    body = root.find(".//body")
    if body is None:
        return {}
    found: dict[str, str] = {}
    for sec in body.iter("sec"):
        title = (sec.findtext("title") or "") + " " + (sec.get("sec-type") or "")
        for name, pattern, limit in SECTIONS:
            if name not in found and re.search(pattern, title, re.I):
                paras = " ".join(_text(p) for p in sec.iter("p"))
                if paras:
                    found[name] = paras[:limit]
    # Limitationen stehen oft mitten in der Diskussion statt in einem eigenen Abschnitt
    if "Limitationen" not in found:
        paras = [_text(p) for p in body.iter("p")]
        lim = [p for p in paras if re.search(r"\blimitation", p, re.I)]
        if lim:
            found["Limitationen"] = " ".join(lim)[:1500]
    return found


def fetch_sections(pmcid: str) -> dict[str, str]:
    """Volltext aus PubMed Central holen – zuerst bei NCBI, sonst bei Europe PMC (zwei unabhängige Quellen)."""
    try:
        params = {"db": "pmc", "id": pmcid.replace("PMC", ""), "retmode": "xml"}
        if os.getenv("NCBI_API_KEY"):
            params["api_key"] = os.environ["NCBI_API_KEY"]
        sections = extract_sections(get_text(NCBI, params, timeout=15))
        if sections:
            return sections
    except Exception as err:
        print(f"[volltext] NCBI {pmcid}: {err}")
    return extract_sections(get_text(f"{EPMC}/{pmcid}/fullTextXML", timeout=15))


def load_context(study: dict) -> dict:
    """Ergänzt eine Studie um 'kontext' (gelesener Volltext) und 'gelesen' (was gelesen wurde)."""
    study["kontext"] = ""
    study["gelesen"] = "nur Zusammenfassung (Abstract)"
    if not study.get("doi") and not study.get("pmcid"):
        return study
    try:
        pmcid = study.get("pmcid") or find_pmcid(study["doi"])
        if not pmcid:
            return study
        sections = fetch_sections(pmcid)
    except Exception as err:
        print(f"[volltext] {study.get('doi')}: {err}")
        return study
    if sections:
        study["kontext"] = "\n".join(f"{k}: {v}" for k, v in sections.items())
        study["gelesen"] = "Abstract + Volltext (" + ", ".join(sections) + ")"
    return study
