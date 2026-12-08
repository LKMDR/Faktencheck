"""Testet die Erkennung der Art einer Behauptung mit echter KI (Lösungsplan A1–A6, F1, H15).

Prüft je Testfall: richtige Art der ersten Behauptung, kein verbotener Name in der Behauptung.
Ergebnis: qualitaet/bericht-arten.md     Aufruf: python -m tools.artentest
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline.claims import extract_claims  # noqa: E402
from app.pipeline.http import redact  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(HERE, "qualitaet", "behauptungsarten.txt")
REPORT = os.path.join(HERE, "qualitaet", "bericht-arten.md")


def main() -> None:
    zeilen, richtig, gesamt, namen_fehler, weiche_richtig = [], 0, 0, 0, 0
    for line in open(CASES, encoding="utf-8"):
        if not line.strip() or line.startswith("#"):
            continue
        transkript, erwartet, verboten = (p.strip() for p in (line.split("|") + ["", ""])[:3])
        gesamt += 1
        try:
            claims = extract_claims(transkript)
        except Exception as err:
            zeilen.append(f"| {transkript[:60]} | {erwartet} | Fehler: {redact(err)[:80]} | |")
            continue
        art = claims[0]["art"] if claims else "keine"
        text = " ".join(c["claim"] + " " + c.get("original", "") for c in claims)
        name_ok = not verboten or verboten.lower() not in text.lower()
        ok = art == erwartet
        richtig += ok
        # Wichtigste Frage: geht die Aussage in die Studiensuche oder nicht?
        weiche_richtig += (art == "wissenschaftlich") == (erwartet == "wissenschaftlich")
        namen_fehler += not name_ok
        zeilen.append(f"| {transkript[:60]}… | {erwartet} | {art} {'✓' if ok else '✗'} | "
                      f"{'✓' if name_ok else '✗ Name: ' + verboten} | {claims[0]['claim'] if claims else ''} |")
    bericht = [
        "# Bericht: Art der Behauptung", "",
        f"Richtig in Studiensuche oder nicht: **{weiche_richtig} von {gesamt}** (am wichtigsten). "
        f"Genaue Art richtig: **{richtig} von {gesamt}**. Namen durchgerutscht: **{namen_fehler}**.", "",
        "| Transkript | erwartet | erkannt | Namen | geprüfte Form |", "|---|---|---|---|---|", *zeilen, "",
    ]
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(bericht))
    print("\n".join(bericht))


if __name__ == "__main__":
    main()
