"""Absicherung für die Bot-Videos (Lösungsplan H16, C, D, F4).

Grundsatz: Zahlen, Studien und Links kommen nur aus dem Prüfergebnis, nie von der KI.
  - beschreibung_bauen: Links in der Videobeschreibung werden aus den Daten gebaut. Links, die die KI
    geschrieben hat, werden entfernt (sie können vertippt oder erfunden sein).
  - zahlen_pruefen: findet Zahlen in KI-Texten, die nicht in den Daten stehen (erfundene Details).
  - freigabe: markiert Videos zu sensiblen Themen, die Leon einzeln freigeben muss.
"""
import os
import re

from app.pipeline.schutz import HINWEIS_VORSICHT, bewerten, sensibel

APP_URL = os.getenv("APP_URL") or "faktencheck.app"
KI_KENNZEICHNUNG = "Erstellt mit KI-Unterstützung. Die Studien sind echt und unten verlinkt."

_LINK = re.compile(r"(https?://\S+|www\.\S+|doi\.org/\S+|\b10\.\d{4,9}/\S+)", re.I)

ZAHLWOERTER = {"null": 0, "eins": 1, "ein": 1, "eine": 1, "einer": 1, "einem": 1, "einen": 1, "zwei": 2, "drei": 3,
               "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11,
               "zwölf": 12, "zwanzig": 20, "dreißig": 30, "hundert": 100, "tausend": 1000}
# „ein/eine“ sind meist Artikel, keine Zahlen – sie werden nicht geprüft
_ARTIKEL = {"ein", "eine", "einer", "einem", "einen", "eins"}


def ohne_links(text: str) -> str:
    out = _LINK.sub("", text or "")
    out = re.sub(r"[ \t]+\n", "\n", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def _zahlen(text: str) -> set[int]:
    gefunden = set()
    for z in re.findall(r"\d[\d.,]*", text or ""):
        ziffern = re.sub(r"[.,](?=\d{3}\b)", "", z).replace(",", ".").rstrip(".")
        try:
            gefunden.add(int(float(ziffern)))
        except ValueError:
            continue
    for wort in re.findall(r"[a-zäöüß]+", (text or "").lower()):
        if wort in ZAHLWOERTER and wort not in _ARTIKEL:
            gefunden.add(ZAHLWOERTER[wort])
    return gefunden


def zahlen_pruefen(text: str, quellen: list) -> list[int]:
    """Zahlen im KI-Text, die in keiner Quelle vorkommen. Leere Liste = alles in Ordnung."""
    erlaubt = set()
    for q in quellen:
        erlaubt |= _zahlen(str(q) if q is not None else "")
    return sorted(z for z in _zahlen(text) if z not in erlaubt)


def studien_links(studien: list[dict]) -> list[str]:
    zeilen = []
    for s in studien:
        if not s or not s.get("doi"):
            continue
        titel = (s.get("titel") or "Studie").strip()
        zeilen.append(f"• {titel} ({s.get('jahr') or 'o. J.'}): https://doi.org/{s['doi']}")
    return zeilen


def beschreibung_bauen(ki_text: str, studien: list[dict], claim: str) -> str:
    """Videobeschreibung: KI-Text ohne Links + Links aus den Daten + feste Hinweise."""
    teile = [ohne_links(ki_text)]
    links = studien_links(studien)
    if links:
        teile.append("Studien im Video:\n" + "\n".join(links))
    teile.append(f"Alle Studien zur Aussage, dafür und dagegen: {APP_URL}")
    if bewerten([claim])["stufe"] != "normal":
        teile.append(HINWEIS_VORSICHT)
    teile.append(KI_KENNZEICHNUNG)
    return "\n\n".join(t for t in teile if t)


def freigabe(claim: str) -> dict:
    """Sensible Themen: Video nie automatisch posten, Leon gibt es einzeln frei (Entscheidung 8.12.)."""
    themen = sensibel([claim])
    return {"einzelfreigabe": bool(themen), "themen": themen}


def freigabe_datei(ordner: str, name: str, info: dict) -> str | None:
    """Legt neben dem Video eine gut sichtbare Datei an, wenn eine Einzelfreigabe nötig ist."""
    if not info.get("einzelfreigabe"):
        return None
    pfad = os.path.join(ordner, f"{name}_FREIGABE_NOETIG.txt")
    with open(pfad, "w", encoding="utf-8") as f:
        f.write("Sensibles Thema (" + ", ".join(info["themen"]) + ").\n"
                "Dieses Video darf nur nach einzelner Prüfung durch Leon veröffentlicht werden, "
                "auch wenn das automatische Posten später eingeschaltet ist.\n")
    print(f"::warning::Sensibles Thema ({', '.join(info['themen'])}): Video braucht Einzelfreigabe")
    return pfad
