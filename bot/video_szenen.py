"""Neues Videoformat (Remotion): aus einem Prüfergebnis eine Szenenliste machen, vertonen und rendern.

Zahlen und Studien kommen direkt aus dem Prüfergebnis der App. Claude schreibt nur die kurzen Texte.
So kann das Video keine Studien oder Zahlen erfinden.
"""
import json
import os
import shutil
import subprocess

from app.pipeline.llm import ask_json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEO_DIR = os.path.join(ROOT, "video")
PUBLIC = os.path.join(VIDEO_DIR, "public")
PIPER_MODEL = os.getenv("PIPER_MODEL")
APP_URL = os.getenv("APP_URL") or "faktencheck.app"

TEXTE_SYSTEM = """Du schreibst die Texte für ein 25–35-sekündiges Hochkant-Video eines Faktencheck-Kanals.
Ton: ruhig, neutral, freundlich. Niemals Personen oder Creator angreifen, nie "Lüge" oder "Fake" sagen.
Der Kanal urteilt NICHT ("stimmt"/"stimmt nicht"), er zeigt beide Seiten. Die Zuschauer entscheiden selbst.
Nutze nur Fakten aus dem übergebenen Prüfergebnis. Erfinde keine Zahlen, Studien oder Ergebnisse.
Markiere in "hook" genau ein Schlüsselwort mit Sternchen, z. B. "Macht Kaffee wirklich *abhängig?*".
Studientitel ("titel_pro", "titel_contra"): deutscher Kurztitel, max. 7 Wörter, beschreibt, was untersucht wurde.
"hinweis": eine der "lesehilfen" aus dem Prüfergebnis, gekürzt auf max. 14 Wörter, ohne Urteil und ohne eigene Erklärung,
warum Ergebnisse abweichen; ein Wort mit Sternchen betonen (die Sternchen sind nur Formatierung).
Sprechtexte ("sprecher_…"): je ein kurzer, natürlicher Satz, max. 18 Wörter. Jeder Sprechtext gehört NUR zu seiner Szene
und nennt keine Anzahl von Studien (die Zahlen spricht das Video selbst):
- sprecher_hook: stellt die Behauptung als Frage vor
- sprecher_pro: was die gezeigte Studie dafür gefunden hat (Studienart nennen)
- sprecher_contra: was die gezeigte Studie dagegen gefunden hat (Studienart nennen)
- sprecher_hinweis: sagt dieselbe Lesehilfe in eigenen Worten; erwähnt nie Sternchen oder einzelne "Wörter"
- sprecher_abspann: lädt ein, alle Studien in der App selbst nachzulesen
"beschreibung": Videobeschreibung mit den DOI-Links der gezeigten Studien und 5 Hashtags."""

TEXTE_SCHEMA = {
    "type": "object",
    "properties": {
        "hook": {"type": "string"},
        "sprecher_hook": {"type": "string"},
        "titel_pro": {"type": "string"},
        "sprecher_pro": {"type": "string"},
        "titel_contra": {"type": "string"},
        "sprecher_contra": {"type": "string"},
        "hinweis": {"type": "string"},
        "sprecher_hinweis": {"type": "string"},
        "sprecher_abspann": {"type": "string"},
        "beschreibung": {"type": "string"},
    },
    "required": ["hook", "sprecher_hook", "titel_pro", "sprecher_pro",
                 "titel_contra", "sprecher_contra", "hinweis", "sprecher_hinweis", "sprecher_abspann", "beschreibung"],
}


ZAHLWORT = ["keine", "eine", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf"]


def zahl(n: int) -> str:
    return ZAHLWORT[n] if 0 <= n < len(ZAHLWORT) else str(n)


def bilanz_satz(pro: int, contra: int, unklar: int) -> str:
    """Fester Sprechtext für die Balken-Szene, damit gesprochene und gezeigte Zahlen immer übereinstimmen."""
    return (f"{zahl(pro).capitalize()} {'spricht' if pro == 1 else 'sprechen'} dafür, {zahl(contra)} dagegen, "
            f"{zahl(unklar)} {'ist' if unklar == 1 else 'sind'} unklar.")


def kuerzen(text: str, max_woerter: int) -> str:
    woerter = (text or "").split()
    return " ".join(woerter[:max_woerter]) + ("…" if len(woerter) > max_woerter else "")


def texte_schreiben(result: dict) -> dict:
    slim = {k: result.get(k) for k in ("behauptung", "uebersicht", "lesehilfen")}
    for side in ("pro", "contra"):
        slim[side] = [{k: s.get(k) for k in ("titel", "jahr", "studientyp", "kurz", "link", "teilnehmer")}
                      for s in result[side][:1]]
    return ask_json(TEXTE_SYSTEM, json.dumps(slim, ensure_ascii=False), TEXTE_SCHEMA, max_tokens=3000)


def _teilnehmer(text: str | None) -> str | None:
    text = kuerzen(text or "", 4)
    return f"{text} Personen" if text.isdigit() else (text or None)


def _studie(seite: str, s: dict, titel: str, sprecher: str) -> dict:
    return {
        "typ": "studie", "seite": seite, "titel": kuerzen(titel, 8),
        "art": s.get("studientyp") or "Studie", "jahr": s.get("jahr"),
        "aussage": kuerzen(s.get("kurz") or "", 22), "teilnehmer": _teilnehmer(s.get("teilnehmer")),
        "doi": s.get("doi"), "sprecher": sprecher,
    }


def szenen_bauen(result: dict, texte: dict) -> dict:
    """Setzt die Szenen zusammen. Zahlen und Studien stammen nur aus `result`."""
    pro, contra, unklar = (len(result[k]) for k in ("pro", "contra", "unklar"))
    szenen = [
        {"typ": "hook", "text": kuerzen(texte["hook"], 9), "sprecher": texte["sprecher_hook"]},
        {"typ": "suche", "text": "Wir haben die *Studien* geprüft.", "behauptung": result["behauptung"],
         "gefunden": pro + contra + unklar,
         "sprecher": f"Wir haben {zahl(pro + contra + unklar)} passende Studien gefunden, gelesen und eingeordnet."},
        {"typ": "bilanz", "text": "Das ist die *Studienlage*:", "pro": pro, "contra": contra, "unklar": unklar,
         "sprecher": bilanz_satz(pro, contra, unklar)},
    ]
    if result["pro"]:
        szenen.append(_studie("pro", result["pro"][0], texte["titel_pro"], texte["sprecher_pro"]))
    if result["contra"]:
        szenen.append(_studie("contra", result["contra"][0], texte["titel_contra"], texte["sprecher_contra"]))
    szenen.append({"typ": "hinweis", "text": kuerzen(texte["hinweis"], 16), "sprecher": texte["sprecher_hinweis"]})
    szenen.append({"typ": "abspann", "text": "Bilde dir deine *eigene* Meinung.", "sprecher": texte["sprecher_abspann"]})
    return {"app_url": APP_URL, "szenen": szenen}


def wortzeiten(text: str, dauer: float, vorlauf: float = 0.15) -> list[dict]:
    """Verteilt die Wörter nach Länge auf die Sprechdauer (Piper liefert keine Wortzeiten)."""
    woerter = text.split()
    if not woerter:
        return []
    gewicht = [len(w) + 2 for w in woerter]  # +2: auch kurze Wörter brauchen Zeit
    zeit, t, out = max(dauer - vorlauf, 0.1), vorlauf, []
    for w, g in zip(woerter, gewicht):
        dt = zeit * g / sum(gewicht)
        out.append({"w": w, "von": round(t, 2), "bis": round(t + dt, 2)})
        t += dt
    return out


def _sprechen(text: str, pfad: str) -> float | None:
    if not PIPER_MODEL or not os.path.exists(PIPER_MODEL) or not shutil.which("piper"):
        return None
    try:
        subprocess.run(["piper", "-m", PIPER_MODEL, "-f", pfad], input=text.encode(), check=True,
                       capture_output=True, timeout=120)
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", pfad],
                             capture_output=True, text=True, check=True)
        return float(out.stdout.strip())
    except Exception as err:  # Stimme ist optional
        print(f"[stimme] ohne Ton weiter: {err}")
        return None


# Mindestdauer je Szene in Sekunden, damit man Karten und Zahlen auch lesen kann
MINDESTDAUER = {"hook": 3.0, "suche": 4.0, "bilanz": 4.0, "studie": 4.8, "hinweis": 4.0, "abspann": 4.0}


def vertonen(video: dict, public: str = PUBLIC) -> dict:
    """Spricht jede Szene ein, setzt Dauer und Wortzeiten. Ohne Stimme: Dauer aus der Wortzahl."""
    os.makedirs(public, exist_ok=True)
    for i, s in enumerate(video["szenen"]):
        datei = f"s{i}.wav"
        sek = _sprechen(s["sprecher"], os.path.join(public, datei))
        if sek:
            s["audio"], s["dauer"] = datei, round(sek + 0.5, 2)
        else:
            s["audio"], s["dauer"] = None, round(max(3.5, len(s["sprecher"].split()) / 2.6 + 0.8), 2)
        s["woerter"] = wortzeiten(s["sprecher"], s["dauer"] - 0.5 if sek else s["dauer"] - 0.6)
        s["dauer"] = max(s["dauer"], MINDESTDAUER.get(s["typ"], 3.0))
    return video


def rendern(video: dict, ziel: str) -> str:
    """Schreibt szenen.json und lässt Remotion das Video rechnen."""
    os.makedirs(PUBLIC, exist_ok=True)
    props = os.path.join(PUBLIC, "szenen.json")
    with open(props, "w", encoding="utf-8") as f:
        json.dump(video, f, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(os.path.abspath(ziel)), exist_ok=True)
    subprocess.run(["npx", "remotion", "render", "src/index.ts", "Faktencheck", os.path.abspath(ziel),
                    f"--props={props}", "--log=warn"], cwd=VIDEO_DIR, check=True)
    return ziel
