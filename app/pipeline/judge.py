"""Ordnet jede Studie ein: stützt sie die Behauptung, widerspricht sie, oder ist sie unklar?

Grundsatz: Die App urteilt NICHT über die Behauptung. Sie sortiert Studien in „spricht dafür“ und
„spricht dagegen“ und zeigt zu jeder Studie Befund, Zitat, Studienart und Einschränkungen –
die Meinung bilden sich die Nutzer selbst.

Schutzmechanismen:
  1. Wörtliches Zitat: Jede Einordnung braucht einen Satz, der wörtlich im gelesenen Text steht.
     Der Code prüft das. Erfundene Belege landen bei „unklar“.
  2. Kontext: Wo frei verfügbar, liest die KI auch Ergebnisse, Diskussion und Limitationen.
  3. Zweite Meinung: Ein zweiter, unabhängiger Durchgang ordnet erneut ein.
     Sind sich beide uneinig, landet die Studie bei „unklar“.
  4. Studienart wird aus den Datenbank-Angaben bestimmt, nicht von der KI geraten.
"""
import os
import re
from concurrent.futures import ThreadPoolExecutor

from .llm import ask_json

SYSTEM = """Du bist ein strenger, unparteiischer wissenschaftlicher Gutachter.
Du bekommst eine Behauptung und nummerierte Studien. Zu jeder Studie gibt es das Abstract und,
wenn verfügbar, Auszüge aus dem Volltext (Ergebnisse, Diskussion, Limitationen, Schlussfolgerung).

Für jede Studie:
1. "befund": Was hat die Studie gefunden? Ein Satz.
2. "autoren_deutung": Wie deuten die Autoren selbst ihr Ergebnis? Lies dafür Diskussion, Limitationen
   und Schlussfolgerung. Beispiel: „Serumkreatinin stieg“ kann laut Autoren am Kreatin-Stoffwechsel
   liegen und KEIN Nierenschaden sein. Die Deutung der Autoren hat Vorrang vor einer einzelnen Zahl.
3. "haltung" – wie verhält sich der Befund zur BEHAUPTUNG (nicht: ist das Ergebnis "positiv")?
   "stuetzt" = bestätigt die Behauptung · "widerspricht" = spricht gegen sie · "unklar" = passt nicht genau,
   gemischt oder nicht aussagekräftig.
   Beispiele: Behauptung „Kreatin schadet den Nieren“ + Befund „keine Verschlechterung der Nierenfunktion“ → widerspricht.
   Behauptung „Kreatin schadet den Nieren“ + Befund „Nierenfunktion verschlechtert“ → stuetzt.
   Behauptung „Sport senkt Depressionsrisiko“ + Befund „weniger Depressionen bei Aktiven“ → stuetzt.

Regeln:
- Urteile NUR anhand des gegebenen Textes, nicht nach Vorwissen.
- "beleg": ein vollständiger Satz, wörtlich und unverändert aus dem gegebenen Text kopiert, der das Hauptergebnis zeigt.
- Werte das HAUPTERGEBNIS für die Gruppe, um die es in der Behauptung geht. Ergebnisse von Untergruppen
  (z. B. nur Leistungssportler, nur Kranke) → "unklar" mit Hinweis in "einschraenkung".
- Sagen die Autoren, dass die methodisch besten Studien keinen Effekt zeigen, ist DAS das Hauptergebnis.
- "bezug": "direkt", wenn die Studie genau die Aussage prüft (gleiche Ursache, gleiche Wirkung, Menschen);
  sonst "indirekt" (andere Wirkung, andere Gruppe, Tiere).
- "einschraenkung": was Leser wissen sollten (Tiere statt Menschen, kleine Gruppe, kurze Dauer, nur Zusammenhang
  statt Ursache, Finanzierung durch Hersteller, von den Autoren genannte Limitationen).
- "teilnehmer": Anzahl der Teilnehmer bzw. einbezogenen Studien, wenn genannt, sonst leer.
- "kausal" (einmal für die Behauptung): true, wenn die Behauptung Ursache und Wirkung behauptet.
Bewerte jede Studie genau einmal."""

SECOND_OPINION = """Du bist ein zweiter, unabhängiger Gutachter. Ein Kollege hat diese Studien bereits eingeordnet,
du siehst sein Ergebnis aber nicht. Prüfe besonders sorgfältig, ob der Befund die Behauptung wirklich stützt
oder ihr widerspricht – Richtungsfehler sind der häufigste Fehler. Im Zweifel: "unklar".

""" + SYSTEM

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
                    "befund": {"type": "string"},
                    "autoren_deutung": {"type": "string"},
                    "haltung": {"type": "string", "enum": ["stuetzt", "widerspricht", "unklar"]},
                    "beleg": {"type": "string", "description": "Ein Satz, wörtlich aus dem gegebenen Text kopiert"},
                    "kurz": {"type": "string", "description": "Ein deutscher Satz in einfachen Worten: was die Studie gefunden hat"},
                    "einschraenkung": {"type": "string"},
                    "teilnehmer": {"type": "string"},
                    "bezug": {"type": "string", "enum": ["direkt", "indirekt"]},
                },
                "required": ["nr", "befund", "autoren_deutung", "haltung", "beleg", "kurz", "bezug"],
            },
        },
    },
    "required": ["kausal", "bewertungen"],
}

DESIGN_ERKLAERUNG = {
    "experimentell": "Experiment mit Vergleichsgruppe: kann Ursache und Wirkung zeigen.",
    "beobachtend": "Beobachtungsstudie: zeigt einen Zusammenhang, beweist aber keine Ursache.",
    "sonstiges": "Andere Studienart: Aussagekraft im Einzelfall prüfen.",
}

BATCH = 3  # Studien pro Anfrage (mit Volltext-Auszügen) – klein halten, damit nichts abgeschnitten wird
USE_SECOND_OPINION = os.getenv("ZWEITE_MEINUNG", "1") == "1"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s%.,-]", "", text.lower())).strip()


def quote_is_verbatim(quote: str, source_text: str) -> bool:
    q = _norm(quote)
    return len(q) >= 25 and q in _norm(source_text)


def _listing(chunk: list[dict], offset: int) -> str:
    parts = []
    for i, s in enumerate(chunk, offset + 1):
        block = f"[{i}] {s['title']} ({s.get('year')}, {s['study_type']})\nAbstract: {s['abstract'][:2500]}"
        if s.get("kontext"):
            block += f"\nVolltext-Auszüge:\n{s['kontext']}"
        parts.append(block)
    return "\n\n".join(parts)


def _rate_chunk(args) -> dict:
    system, claim, chunk, start = args
    try:
        return ask_json(system, f"Behauptung: {claim}\n\nStudien:\n{_listing(chunk, start)}", SCHEMA, max_tokens=4000)
    except Exception as err:  # ein Paket darf scheitern – seine Studien landen dann bei „unklar“
        print(f"[einordnung] Paket ab Studie {start + 1} fehlgeschlagen: {err}")
        return {"_fehlgeschlagen": True}


def judge(claim: str, studies: list[dict], streng: bool = False) -> dict:
    """streng=True bei sensiblen Themen: zweite Prüfung immer an, strengere Regeln (siehe sort_judgements)."""
    if not studies:
        return {"pro": [], "contra": [], "unklar": [], "kausal": False}
    systems = [SYSTEM] + ([SECOND_OPINION] if USE_SECOND_OPINION or streng else [])
    jobs = [(sys_, claim, studies[i:i + BATCH], i) for sys_ in systems for i in range(0, len(studies), BATCH)]
    with ThreadPoolExecutor(max_workers=4) as pool:  # alle Pakete und beide Prüfungen gleichzeitig
        answers = list(pool.map(_rate_chunk, jobs))
    per_system: dict[str, list] = {sys_: [] for sys_ in systems}
    causal = False
    luecken: list[str] = []
    for (sys_, *_), data in zip(jobs, answers):
        if data.get("_fehlgeschlagen"):
            text = ("Die Einordnung einiger Studien ist fehlgeschlagen" if sys_ == SYSTEM
                    else "Die zweite Prüfung war für einige Studien nicht verfügbar")
            if text not in luecken:
                luecken.append(text)
            continue
        per_system[sys_].extend(j for j in data.get("bewertungen", []) if isinstance(j, dict))
        causal = causal or bool(data.get("kausal"))
    second = per_system.get(SECOND_OPINION) if SECOND_OPINION in per_system else None
    if not per_system[SYSTEM]:
        raise RuntimeError("Einordnung durch die KI ist vollständig fehlgeschlagen")
    result = sort_judgements(studies, per_system[SYSTEM], causal, second, streng=streng)
    result["luecken"] = luecken
    return result


def design_of(study: dict) -> str | None:
    """Studienart aus den Metadaten bestimmen – verlässlicher als die Einschätzung der KI."""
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
    """Aussagekraft einer Studie – nur zum SORTIEREN innerhalb einer Spalte, nicht für ein Urteil."""
    w = float(item["evidenzstufe"])
    if item.get("bezug") == "indirekt":
        w *= 0.3
    if causal and item.get("design") == "beobachtend":
        w *= 0.5
    return w


def _stance(j: dict | None) -> str:
    if not j:
        return "unklar"
    return {"stuetzt": "pro", "widerspricht": "contra"}.get(j.get("haltung"), "unklar")


# Bei sensiblen Themen stehen auf „dafür“/„dagegen“ nur diese Studienarten (Lösungsplan C)
STRENG_ARTEN = {"Meta-Analyse", "Systematisches Review", "RCT", "Kohortenstudie", "Fall-Kontroll-/Querschnittsstudie"}
STRENG_MIN_ZITAT = 60  # Zeichen: ein ganzer Satz statt eines Satzfetzens


def sort_judgements(studies: list[dict], judgements: list, causal: bool = False,
                    second: list | None = None, streng: bool = False) -> dict:
    result = {"pro": [], "contra": [], "unklar": [], "kausal": causal}
    second_by_nr = {}
    for j in second or []:
        try:
            second_by_nr[int(j.get("nr"))] = j
        except (TypeError, ValueError, AttributeError):
            continue
    seen = set()
    for j in judgements:
        if not isinstance(j, dict):  # unerwartetes Format der KI – überspringen statt abstürzen
            continue
        try:
            nr = int(j.get("nr", 0))
        except (TypeError, ValueError):
            continue
        idx = nr - 1
        if not 0 <= idx < len(studies) or nr in seen:
            continue
        seen.add(nr)
        s = studies[idx]
        haltung = _stance(j)
        grund = None
        source = f"{s['abstract']} {s.get('kontext', '')}"
        if haltung != "unklar" and not quote_is_verbatim(j.get("beleg", ""), source):
            haltung, grund = "unklar", "Zitat nicht wörtlich im Text gefunden"
        if streng and haltung != "unklar":
            if s.get("study_type") not in STRENG_ARTEN:
                haltung, grund = "unklar", ("Bei diesem Thema zeigen wir auf dafür und dagegen nur "
                                            "aussagekräftige Studienarten")
            elif len(_norm(j.get("beleg", ""))) < STRENG_MIN_ZITAT:
                haltung, grund = "unklar", "Bei diesem Thema muss das Zitat ein ganzer, eindeutiger Satz sein"
        if haltung != "unklar" and second is not None and nr not in second_by_nr:
            haltung, grund = "unklar", "Zweite Prüfung nicht verfügbar, deshalb vorsichtshalber unklar"
        elif haltung != "unklar" and second is not None and _stance(second_by_nr.get(nr)) != haltung:
            haltung, grund = "unklar", "Zwei unabhängige Prüfungen kamen zu unterschiedlichen Einordnungen"
        design = design_of(s) or "sonstiges"
        einschraenkung = j.get("einschraenkung") or ""
        if grund:
            einschraenkung = f"{grund}. {einschraenkung}".strip()
        result[haltung].append({
            "titel": s["title"],
            "jahr": s.get("year"),
            "zeitschrift": s.get("journal"),
            "studientyp": s["study_type"],
            "evidenzstufe": s["evidence_level"],
            "doi": s["doi"],
            "link": f"https://doi.org/{s['doi']}",
            "kurz": j.get("kurz"),
            "autoren_deutung": j.get("autoren_deutung") or None,
            "beleg": j.get("beleg") if haltung != "unklar" else None,
            "einschraenkung": einschraenkung or None,
            "teilnehmer": j.get("teilnehmer") or None,
            "design": design,
            "design_erklaerung": DESIGN_ERKLAERUNG[design],
            "bezug": j.get("bezug") or "direkt",
            "gelesen": s.get("gelesen", "nur Zusammenfassung (Abstract)"),
        })
    for idx, s in enumerate(studies):  # nicht eingeordnete Studien verschwinden nicht still
        if idx + 1 not in seen:
            design = design_of(s) or "sonstiges"
            result["unklar"].append({
                "titel": s["title"], "jahr": s.get("year"), "zeitschrift": s.get("journal"),
                "studientyp": s["study_type"], "evidenzstufe": s["evidence_level"], "doi": s["doi"],
                "link": f"https://doi.org/{s['doi']}", "kurz": None, "autoren_deutung": None, "beleg": None,
                "einschraenkung": "Diese Studie konnte nicht eingeordnet werden.", "teilnehmer": None,
                "design": design, "design_erklaerung": DESIGN_ERKLAERUNG[design], "bezug": "direkt",
                "gelesen": s.get("gelesen", "nur Zusammenfassung (Abstract)"),
            })
    for side in ("pro", "contra", "unklar"):
        result[side].sort(key=lambda i: weight(i, causal), reverse=True)
    return result


UEBERSICHTS_ARTEN = {"Meta-Analyse", "Systematisches Review"}


def konsens(buckets: dict) -> str | None:
    """'pro' oder 'contra', wenn mindestens zwei direkte Übersichtsarbeiten auf einer Seite stehen
    und keine auf der anderen. Sonst None. Beschreibt nur die gefundenen Studien, urteilt nicht."""
    stark = {seite: [i for i in buckets.get(seite, [])
                     if i.get("studientyp") in UEBERSICHTS_ARTEN and i.get("bezug") == "direkt"]
             for seite in ("pro", "contra")}
    for seite, andere in (("pro", "contra"), ("contra", "pro")):
        if len(stark[seite]) >= 2 and not stark[andere]:
            return seite
    return None


def konsens_satz(seite: str, buckets: dict) -> str:
    n = sum(1 for i in buckets[seite] if i.get("studientyp") in UEBERSICHTS_ARTEN and i.get("bezug") == "direkt")
    andere = "dagegen" if seite == "pro" else "dafür"
    richtung = "dafür" if seite == "pro" else "dagegen"
    return (f"Die aussagekräftigsten gefundenen Studien sind sich einig: {n} Auswertungen vieler Einzelstudien "
            f"sprechen {richtung}, keine {andere}. Einzelne Studien auf der anderen Seite sind schwächere Belege.")


def overview(buckets: dict) -> str:
    """Neutrale Übersicht – zählt nur, urteilt nicht."""
    return (f"{len(buckets['pro'])} Studien sprechen dafür, {len(buckets['contra'])} dagegen, "
            f"{len(buckets['unklar'])} sind unklar oder passen nicht genau.")


def reading_hints(buckets: dict) -> list[str]:
    """Neutrale Lesehilfen, damit Nutzer die Studien selbst einschätzen können."""
    hints = []
    for side, label in (("pro", "dafür"), ("contra", "dagegen")):
        items = buckets[side]
        if items and buckets.get("kausal") and all(i["design"] == "beobachtend" for i in items):
            hints.append(f"Alle Studien {label} sind Beobachtungsstudien. Sie zeigen einen Zusammenhang, "
                         "aber keinen Beweis für Ursache und Wirkung.")
        if items and all(i["bezug"] == "indirekt" for i in items):
            hints.append(f"Die Studien {label} prüfen die Aussage nur indirekt (z. B. andere Gruppe oder andere Wirkung).")
    if not buckets["pro"] and not buckets["contra"]:
        hints.append("Es wurden keine Studien gefunden, die die Aussage eindeutig prüfen. "
                     "Das heißt nicht, dass sie stimmt oder nicht stimmt – es fehlt schlicht an passenden Belegen.")
    read_full = sum("Volltext" in i["gelesen"] for side in ("pro", "contra") for i in buckets[side])
    total = len(buckets["pro"]) + len(buckets["contra"])
    if total:
        hints.append(f"Bei {read_full} von {total} eingeordneten Studien wurde auch der Volltext gelesen, "
                     "bei den übrigen nur die Zusammenfassung.")
    return hints
