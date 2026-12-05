"""Qualitätstest: Findet der Checker die wichtigen Studien beider Seiten und sortiert er sie richtig ein?

Die App urteilt nicht über Behauptungen. Deshalb misst der Test nicht „richtiges Urteil“, sondern:
  1. Schlüsselstudien gefunden?            (qualitaet/schluesselstudien.txt)
  2. Schlüsselstudien auf der richtigen Seite?
  3. Beide Seiten vertreten? Wie viel Volltext gelesen?
  4. Stichprobe: 5 zufällige Einordnungen zum Nachprüfen durch einen Menschen (qualitaet/stichprobe.md)

Aufruf:  python -m tools.qualitaetstest
"""
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline import check_claim, llm  # noqa: E402
from app.pipeline.http import redact  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(HERE, "qualitaet", "testfaelle.txt")
KEYS = os.path.join(HERE, "qualitaet", "schluesselstudien.txt")
_TAG = re.sub(r"[^a-z0-9.-]", "", os.getenv("LLM_MODEL", "standard").lower())
REPORT = os.path.join(HERE, "qualitaet", f"bericht-{_TAG}.md")      # pro Modell eigene Datei,
SAMPLE = os.path.join(HERE, "qualitaet", f"stichprobe-{_TAG}.md")   # damit sich Läufe nicht überschreiben
SIDE = {"dafür": "pro", "dagegen": "contra"}


def rows(path):
    for line in open(path, encoding="utf-8"):
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 2 and not parts[0].startswith("#"):
            yield parts


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def find_key(result: dict, title_start: str):
    """Sucht eine Schlüsselstudie im Ergebnis. Gibt die Seite zurück (pro/contra/unklar) oder None."""
    for side in ("pro", "contra", "unklar"):
        for s in result[side]:
            if norm(s["titel"]).startswith(norm(title_start)[:40]):
                return side
    return None


def lost_where(result: dict, title_start: str) -> str:
    """Diagnose für nicht eingeordnete Schlüsselstudien: Wo sind sie verloren gegangen?"""
    key = norm(title_start)[:40]
    for d in result.get("aussortiert", []):
        if norm(d.get("titel")).startswith(key):
            return f"aussortiert: {d.get('grund')}"
    if any(norm(t).startswith(key) for t in result.get("_diagnose", {}).get("roh", [])):
        return "gefunden, dann verloren (Dublette/Review-Ersatz)"
    return "von der Suche nicht gefunden"


def main():
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("Kein API-Schlüssel – Test übersprungen.")
        return
    keys: dict[str, list] = {}
    independent: set[str] = set()  # Schlüsselstudien, deren erwartete Seite NICHT von Claude stammt
    for claim, title, side, why in rows(KEYS):
        keys.setdefault(claim, []).append((title, SIDE[side], why))
        if why.startswith("[unabhängig]"):
            independent.add(title)

    model = os.getenv("LLM_MODEL", llm.MODEL)
    out, key_rows, all_items = [], [], []
    t_start = time.time()
    for claim, *queries in rows(CASES):
        t0 = time.time()
        out.append(f"## {claim}")
        try:
            res = check_claim(claim, queries)
        except Exception as err:
            out += [f"- ⚠️ Fehler: {redact(err)}", ""]
            for title, exp, why in keys.get(claim, []):
                key_rows.append((claim, title, exp, "Fehler"))
            continue
        full = sum("Volltext" in s["gelesen"] for side in ("pro", "contra", "unklar") for s in res[side])
        n = len(res["pro"]) + len(res["contra"]) + len(res["unklar"])
        out.append(f"- {res['uebersicht']} · Volltext gelesen: {full} von {n} · Dauer {time.time() - t0:.0f} s")
        for h in res["lesehilfen"]:
            out.append(f"- Lesehilfe: {h}")
        for side, label in (("pro", "DAFÜR"), ("contra", "DAGEGEN")):
            for s in res[side]:
                all_items.append((claim, label, s))
                out.append(f"  - {label}: {s['studientyp']} {s['jahr']} ({s['design']}, {s['bezug']}, {s['gelesen']}) – {s['kurz']}")
                if s.get("autoren_deutung"):
                    out.append(f"    Deutung der Autoren: {s['autoren_deutung']}")
                out.append(f"    > {(s.get('beleg') or '')[:300]}")
                out.append(f"    {s['link']}")
        for s in res["unklar"]:
            out.append(f"  - UNKLAR: {s['studientyp']} {s['jahr']} – {s['kurz']} ({s.get('einschraenkung') or ''})"[:300])
        for title, exp, why in keys.get(claim, []):
            got = find_key(res, title)
            key_rows.append((claim, title, exp, got))
            if got is None:
                out.append(f"- 🔎 Schlüsselstudie „{title[:60]}“: {lost_where(res, title)}")
        out.append("")

    found = sum(1 for *_, got in key_rows if got not in (None, "Fehler"))
    right = sum(1 for _, _, exp, got in key_rows if got == exp)
    indep = [r for r in key_rows if r[1] in independent]
    i_found = sum(1 for *_, got in indep if got not in (None, "Fehler"))
    i_right = sum(1 for _, _, exp, got in indep if got == exp)
    label = {"pro": "dafür", "contra": "dagegen", "unklar": "unklar", None: "nicht gefunden", "Fehler": "Fehler"}
    head = [f"# Qualitätstest – {time.strftime('%d.%m.%Y %H:%M')} UTC",
            "",
            f"Modell: `{model}` · Zweite Meinung: {'an' if os.getenv('ZWEITE_MEINUNG', '1') == '1' else 'aus'} · "
            f"Dauer gesamt: {(time.time() - t_start) / 60:.1f} min · KI-Verbrauch: {llm.USAGE['input']:,} Eingabe- / "
            f"{llm.USAGE['output']:,} Ausgabe-Tokens",
            "",
            "## Schlüsselstudien",
            "",
            f"**Alle: gefunden {found} von {len(key_rows)} · richtig einsortiert {right} von {len(key_rows)}**",
            "",
            f"**Davon unabhängig (Erwartung aus Cochrane, nicht von Claude): gefunden {i_found} von {len(indep)} · "
            f"richtig einsortiert {i_right} von {len(indep)}**",
            "",
            "| Behauptung | Schlüsselstudie | erwartet | App | |",
            "|---|---|---|---|---|"]
    head += [f"| {c}{' (unabhängig)' if t in independent else ''} | {t[:60]} | {label[e]} | {label[g]} | "
             f"{'✅' if g == e else ('➖' if g == 'unklar' else '❌')} |" for c, t, e, g in key_rows]
    head += ["", "➖ = gefunden, aber als unklar eingestuft (nicht falsch, aber nicht hilfreich)", ""]

    with open(REPORT, "w", encoding="utf-8") as f:
        f.write(redact("\n".join(head + out)) + "\n")

    random.seed(time.strftime("%Y%m%d%H"))
    pick = random.sample(all_items, min(5, len(all_items)))
    sample = ["# Stichprobe zum Selbst-Prüfen",
              "",
              "Öffne jeden Link und beantworte zwei Fragen. Dauer: ca. 10 Minuten.",
              "1. Steht das Zitat wirklich in der Studie (Zusammenfassung oder Volltext)?",
              "2. Spricht die Studie wirklich für bzw. gegen die Aussage, so wie die App es zeigt?",
              ""]
    for i, (claim, side, s) in enumerate(pick, 1):
        sample += [f"## {i}. {claim}",
                   f"- App sagt: **spricht {side.lower()}**",
                   f"- Studie: {s['titel']} ({s['jahr']}) – {s['link']}",
                   f"- Zitat: „{s.get('beleg')}“",
                   f"- Gelesen: {s['gelesen']}",
                   "- [ ] Zitat steht in der Studie",
                   "- [ ] Einordnung stimmt",
                   ""]
    with open(SAMPLE, "w", encoding="utf-8") as f:
        f.write(redact("\n".join(sample)) + "\n")
    print(redact("\n".join(head)))


if __name__ == "__main__":
    main()
