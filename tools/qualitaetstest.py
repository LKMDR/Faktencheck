"""Qualitätstest: Behauptungen mit bekannter Studienlage durch den Checker schicken und einen Bericht schreiben.

Ohne ANTHROPIC_API_KEY läuft nur die Studiensuche (zeigt, ob die richtigen Studien gefunden werden).
Mit Schlüssel zusätzlich die Einordnung pro/contra und der Vergleich mit der erwarteten Antwort.

Aufruf:  python -m tools.qualitaetstest
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline import check_claim  # noqa: E402
from app.pipeline.quality import filter_and_rank  # noqa: E402
from app.pipeline.http import redact  # noqa: E402
from app.pipeline.search import search_all  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(HERE, "qualitaet", "testfaelle.txt")
REPORT = os.path.join(HERE, "qualitaet", "bericht.md")


def load_cases():
    for line in open(CASES, encoding="utf-8"):
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 3 and not parts[0].startswith("#"):
            yield parts[0], parts[1], parts[2:]


def expected_bucket(verdict: str) -> str:
    if verdict.startswith("Studienlage stützt"):
        return "pro"
    if verdict.startswith("Studienlage spricht"):
        return "contra"
    if verdict.startswith("Studienlage ist gemischt"):
        return "gemischt"
    return "keine"


def study_line(s: dict) -> str:
    return f"  - {s['study_type']} · {s.get('year')} · {s.get('journal','')[:40]} · [{s['title'][:90]}](https://doi.org/{s['doi']})"


def main():
    full = bool(os.getenv("ANTHROPIC_API_KEY"))
    out = [f"# Qualitätstest – {time.strftime('%d.%m.%Y %H:%M')} UTC",
           "",
           f"Modus: **{'komplett (Suche + KI-Einordnung)' if full else 'nur Studiensuche (kein API-Schlüssel hinterlegt)'}**",
           ""]
    hits = total = 0
    rows = []
    for claim, expected, queries in load_cases():
        total += 1
        t0 = time.time()
        out.append(f"## {claim}")
        out.append(f"Erwartet: **{expected}** · Suchanfragen: {', '.join(queries)}")
        try:
            raw = search_all(queries)
            kept, dropped = filter_and_rank(list(raw))
            reasons = {}
            for d in dropped:
                reasons[d["grund"]] = reasons.get(d["grund"], 0) + 1
            out.append(f"- Treffer roh: {len(raw)} · nach Urquellen-Filter: {len(kept)} · aussortiert: "
                       + (", ".join(f"{k} ({v})" for k, v in reasons.items()) or "keine"))
            out.append("- Top-Studien nach Evidenz:")
            out.extend(study_line(s) for s in kept[:6])
            if full:
                res = check_claim(claim, queries)
                got = expected_bucket(res["ergebnis"])
                ok = got == expected
                hits += ok
                rows.append((claim, expected, got, ok))
                out.append(f"- **Ergebnis: {res['ergebnis']}** → {'✅ passt' if ok else '❌ weicht ab'}")
                for side in ("pro", "contra"):
                    for s in res[side][:4]:
                        out.append(f"  - {side.upper()}: {s['studientyp']} {s['jahr']} ({s.get('design')}, {s.get('bezug')}) – {s['kurz']}")
                        if s.get("beleg"):
                            out.append(f"    > {s['beleg'][:300]}")
                out.append(f"- Unklar eingeordnet: {len(res['unklar'])}")
        except Exception as err:
            out.append(f"- ⚠️ Fehler: {redact(err)}")
            rows.append((claim, expected, "Fehler", False))
        out.append(f"- Dauer: {time.time() - t0:.0f} s")
        out.append("")
    if full:
        summary = ["## Zusammenfassung", "", f"**{hits} von {total}** Behauptungen wie erwartet eingeordnet.", "",
                   "| Behauptung | erwartet | Checker | |", "|---|---|---|---|"]
        summary += [f"| {c} | {e} | {g} | {'✅' if ok else '❌'} |" for c, e, g, ok in rows]
        out[4:4] = summary + [""]
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write(redact("\n".join(out)) + "\n")
    print(redact("\n".join(out)))


if __name__ == "__main__":
    main()
