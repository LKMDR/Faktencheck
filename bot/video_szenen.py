"""Neues Videoformat (Remotion): aus einem Prüfergebnis eine Szenenliste machen, vertonen und rendern.

Zahlen und Studien kommen direkt aus dem Prüfergebnis der App. Claude schreibt nur kurze Texte.
So kann das Video keine Studien oder Zahlen erfinden.

Aufbau nach der Recherche „Wie die Besten kommunizieren“ (siehe Gedächtnis-Repository):
  Frage + Versprechen (0–3 s) → offene Frage (3–6 s) → Balken → zwei Studien als Mini-Geschichte
  → Merksatz gegen einen typischen Denkfehler → Studienlage noch einmal + Hinweis auf die App.
"""
import json
import os
import shutil
import subprocess

from app.pipeline.llm import ask_json
from bot.sicher import zahlen_pruefen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEO_DIR = os.path.join(ROOT, "video")
PUBLIC = os.path.join(VIDEO_DIR, "public")
PIPER_MODEL = os.getenv("PIPER_MODEL")
STIMME = os.getenv("STIMME", "piper")  # piper | chatterbox
STIMME_PROBE = os.getenv("STIMME_PROBE")  # optional: kurze Sprachprobe (wav) für Chatterbox
APP_URL = os.getenv("APP_URL") or "faktencheck.app"

TEXTE_SYSTEM = """Du schreibst die Texte für ein ca. 30-sekündiges Hochkant-Video eines Faktencheck-Kanals.
Ton: ruhig, neugierig, freundlich, per "du". Keine Angst- oder Wutsprache, keine Übertreibung.
Niemals Personen oder Creator angreifen, nie "Lüge" oder "Fake" sagen.
Der Kanal urteilt NICHT ("stimmt"/"stimmt nicht"), er zeigt beide Seiten. Die Zuschauer entscheiden selbst.
Nutze nur Fakten aus dem übergebenen Prüfergebnis. Erfinde keine Zahlen, Studien oder Ergebnisse.

Schreibe sprechbar: kurze Sätze, Alltagssprache, keine Klammern, keine Abkürzungen, keine Fachwörter
(statt "systematisches Review" z. B. "eine Auswertung vieler Studien", statt "RCT" "ein Experiment mit Zufallsgruppen").

Felder:
- "hook": die Behauptung als kurze Frage für den Bildschirm, max. 8 Wörter, in den Worten, wie Leute sie sagen,
  ohne sie zu übertreiben. Genau ein Schlüsselwort mit Sternchen markieren, z. B. "Macht Kaffee wirklich *abhängig?*".
- "sprecher_hook": dieselbe Frage gesprochen, max. 10 Wörter. Nur die Frage, keine Zahlen.
- "titel_pro", "titel_contra": deutscher Kurztitel der gezeigten Studie, max. 6 Wörter, was untersucht wurde.
- "sprecher_pro", "sprecher_contra": die gezeigte Studie als Mini-Geschichte in max. 2 kurzen Sätzen (zusammen max. 22 Wörter):
  wer wurde untersucht (wenn bekannt, wie viele), wie, und was kam heraus. Keine Anzahl anderer Studien.
- "hinweis": ein Merksatz über einen typischen Denkfehler, passend zu einer der "lesehilfen", max. 12 Wörter,
  als allgemeine Regel (z. B. "Ein Zusammenhang ist noch kein *Beweis* für Ursache und Wirkung."). Ein Wort mit Sternchen.
- "sprecher_hinweis": den Merksatz in eigenen Worten sprechen, max. 16 Wörter; nie Sternchen oder "das Wort" erwähnen.
- "beschreibung": Videobeschreibung, max. 50 Wörter, OHNE Links (die Studien-Links fügt das Programm aus den Daten an),
  mit 5 Hashtags.
Nenne in den Mini-Geschichten nur Zahlen, Länder und Details, die im Prüfergebnis stehen."""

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
        "beschreibung": {"type": "string"},
    },
    "required": ["hook", "sprecher_hook", "titel_pro", "sprecher_pro",
                 "titel_contra", "sprecher_contra", "hinweis", "sprecher_hinweis", "beschreibung"],
}

ZAHLWORT = ["keine", "eine", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf"]

# Studienarten in Alltagssprache (Fachwort bleibt in Klammern auf der Karte sichtbar)
ART_EINFACH = {
    "Meta-Analyse": "Auswertung vieler Studien",
    "Systematisches Review": "Übersicht aus vielen Studien",
    "RCT": "Experiment mit Zufallsgruppen",
    "Kohortenstudie": "Beobachtung über Zeit",
    "Fall-Kontroll-/Querschnittsstudie": "Vergleich zu einem Zeitpunkt",
    "Tier-/Laborstudie": "Studie an Tieren oder Zellen",
    "Narratives Review": "Überblicksartikel",
}


def zahl(n: int) -> str:
    return ZAHLWORT[n] if 0 <= n < len(ZAHLWORT) else str(n)


def bilanz_satz(pro: int, contra: int, unklar: int) -> str:
    """Fester Sprechtext für die Balken: kurze Sätze = natürliche Pausen, Zahlen stimmen immer mit dem Bild überein."""
    return (f"{zahl(pro).capitalize()} {'spricht' if pro == 1 else 'sprechen'} dafür. {zahl(contra).capitalize()} dagegen. "
            f"{zahl(unklar).capitalize()} {'ist' if unklar == 1 else 'sind'} unklar.")


def abspann_satz(pro: int, contra: int) -> str:
    """Studienlage am Schluss wiederholen (Debunking Handbook: Fakten zuletzt), dann der Hinweis auf die App."""
    return (f"Also: {zahl(pro)} dafür, {zahl(contra)} dagegen. Alle Quellen findest du in der App. "
            "Bilde dir deine eigene Meinung.")


def kuerzen(text: str, max_woerter: int) -> str:
    woerter = (text or "").split()
    return " ".join(woerter[:max_woerter]) + ("…" if len(woerter) > max_woerter else "")


def texte_schreiben(result: dict) -> dict:
    slim = {k: result.get(k) for k in ("behauptung", "uebersicht", "lesehilfen")}
    for side in ("pro", "contra"):
        slim[side] = [{k: s.get(k) for k in ("titel", "jahr", "studientyp", "kurz", "link", "teilnehmer")}
                      for s in result[side][:1]]
    return ask_json(TEXTE_SYSTEM, json.dumps(slim, ensure_ascii=False), TEXTE_SCHEMA, max_tokens=6000)


def _teilnehmer(text: str | None, studientyp: str | None = None) -> str | None:
    """Teilnehmerzahl für die Studienkarte. Bei Übersichtsarbeiten ist eine nackte Zahl oft die Zahl
    der Studien, nicht der Personen – dann lieber weglassen als falsch beschriften."""
    text = kuerzen(text or "", 4)
    if text.isdigit():
        if studientyp in ("Meta-Analyse", "Systematisches Review"):
            return None
        return f"{text} Personen"
    return text or None


def _art(studientyp: str | None) -> str:
    art = studientyp or "Studie"
    einfach = ART_EINFACH.get(art)
    return f"{einfach} ({art})" if einfach else art


def _studie(seite: str, s: dict, titel: str, sprecher: str, warnungen: list | None = None) -> dict:
    # Zahlen in KI-Texten müssen in den Daten der Studie stehen, sonst feste Texte aus den Daten
    quellen = [s.get("kurz"), s.get("teilnehmer"), s.get("jahr"), s.get("titel")]
    falsch = zahlen_pruefen(f"{titel} {sprecher}", quellen)
    if falsch:
        if warnungen is not None:
            warnungen.append(f"Studie {seite}: Zahl(en) {falsch} nicht in den Daten, KI-Text ersetzt")
        einfach = ART_EINFACH.get(s.get("studientyp") or "", "Eine Studie")
        titel = f"{einfach} aus {s.get('jahr') or 'unbekanntem Jahr'}"
        sprecher = kuerzen(f"{einfach} aus dem Jahr {s.get('jahr')}. {s.get('kurz') or ''}", 24)
    return {
        "typ": "studie", "seite": seite, "titel": kuerzen(titel, 7),
        "art": _art(s.get("studientyp")), "jahr": s.get("jahr"),
        "aussage": kuerzen(s.get("kurz") or "", 22),
        "teilnehmer": _teilnehmer(s.get("teilnehmer"), s.get("studientyp")),
        "doi": s.get("doi"), "sprecher": sprecher,
    }


def szenen_bauen(result: dict, texte: dict) -> dict:
    """Setzt die Szenen zusammen. Zahlen und Studien stammen nur aus `result`."""
    pro, contra, unklar = (len(result[k]) for k in ("pro", "contra", "unklar"))
    gesamt = pro + contra + unklar
    warnungen: list[str] = []
    # Hook und Merksatz dürfen gar keine Zahlen enthalten (die stehen nur in den festen Sätzen)
    for feld in ("hook", "sprecher_hook", "hinweis", "sprecher_hinweis"):
        if zahlen_pruefen(texte.get(feld, ""), []):
            warnungen.append(f"{feld}: enthält eine Zahl, durch festen Text ersetzt")
            texte = {**texte, feld: {"hook": "Was sagen die *Studien?*",
                                     "sprecher_hook": "Was sagen die Studien dazu?",
                                     "hinweis": "Ein Zusammenhang ist noch kein *Beweis* für Ursache und Wirkung.",
                                     "sprecher_hinweis": "Ein Zusammenhang allein beweist noch nicht, "
                                                         "was die Ursache ist."}[feld]}
    szenen = [
        # 0–3 s: Frage + Versprechen. „angesehen“ statt „gelesen“: meist wurde nur die Zusammenfassung gelesen.
        {"typ": "hook", "text": kuerzen(texte["hook"], 9), "untertitel": f"{gesamt} Studien angesehen",
         "sprecher": f"{texte['sprecher_hook'].strip()} Ich habe mir {zahl(gesamt)} Studien dazu angesehen."},
        # 3–6 s: offene Frage, die der Merksatz am Ende einlöst
        {"typ": "suche", "text": "Was sagen die *Studien?*", "behauptung": result["behauptung"], "gefunden": gesamt,
         "sprecher": "Und am Ende zeige ich dir, worauf du bei solchen Studien achten solltest."},
        {"typ": "bilanz", "text": "Das ist die *Studienlage*:", "pro": pro, "contra": contra, "unklar": unklar,
         "sprecher": bilanz_satz(pro, contra, unklar)},
    ]
    if result["pro"]:
        szenen.append(_studie("pro", result["pro"][0], texte["titel_pro"], texte["sprecher_pro"], warnungen))
    if result["contra"]:
        szenen.append(_studie("contra", result["contra"][0], texte["titel_contra"], texte["sprecher_contra"],
                              warnungen))
    szenen.append({"typ": "hinweis", "text": kuerzen(texte["hinweis"], 14), "sprecher": texte["sprecher_hinweis"]})
    szenen.append({"typ": "abspann", "text": "Bilde dir deine *eigene* Meinung.", "pro": pro, "contra": contra,
                   "sprecher": abspann_satz(pro, contra)})
    for w in warnungen:
        print(f"::warning::{w}")
    return {"app_url": APP_URL, "szenen": szenen, "warnungen": warnungen}


def wortzeiten(text: str, dauer: float, vorlauf: float = 0.15) -> list[dict]:
    """Verteilt die Wörter nach Länge auf die Sprechdauer (die Stimmen liefern keine Wortzeiten)."""
    woerter = text.split()
    if not woerter:
        return []
    gewicht = [len(w) + 2 + (4 if w[-1] in ".:?!" else 0) for w in woerter]  # Satzende = kurze Pause
    zeit, t, out = max(dauer - vorlauf, 0.1), vorlauf, []
    for w, g in zip(woerter, gewicht):
        dt = zeit * g / sum(gewicht)
        out.append({"w": w, "von": round(t, 2), "bis": round(t + dt, 2)})
        t += dt
    return out


def _dauer(pfad: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", pfad],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def _piper(text: str, pfad: str) -> float | None:
    if not PIPER_MODEL or not os.path.exists(PIPER_MODEL) or not shutil.which("piper"):
        return None
    subprocess.run(["piper", "-m", PIPER_MODEL, "-f", pfad], input=text.encode(), check=True,
                   capture_output=True, timeout=120)
    return _dauer(pfad)


_CHATTERBOX = None


def _chatterbox(text: str, pfad: str) -> float | None:
    """Chatterbox Multilingual (MIT-Lizenz): deutlich natürlicher als Piper, läuft auch ohne Grafikkarte."""
    global _CHATTERBOX
    import perth
    import torchaudio
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    if getattr(perth, "PerthImplicitWatermarker", None) is None:
        # Bekannter Fehler: das Wasserzeichen-Modul lädt nicht. Dann ohne unsichtbares Wasserzeichen weiter;
        # die Videos werden ohnehin als KI-Stimme gekennzeichnet.
        print("[stimme] Perth-Wasserzeichen nicht verfügbar – Chatterbox ohne Wasserzeichen")
        perth.PerthImplicitWatermarker = perth.DummyWatermarker
    if _CHATTERBOX is None:
        _CHATTERBOX = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    extra = {"audio_prompt_path": STIMME_PROBE} if STIMME_PROBE and os.path.exists(STIMME_PROBE) else {}
    # etwas mehr Ausdruck, etwas ruhigeres Tempo (Empfehlung der Entwickler für erzählende Stimmen)
    wav = _CHATTERBOX.generate(text, language_id="de", exaggeration=0.6, cfg_weight=0.4, **extra)
    torchaudio.save(pfad, wav, _CHATTERBOX.sr)
    return _dauer(pfad)


def _sprechen(text: str, pfad: str) -> float | None:
    for motor in ([_chatterbox, _piper] if STIMME == "chatterbox" else [_piper]):
        try:
            sek = motor(text, pfad)
            if sek:
                return sek
        except Exception as err:  # Stimme ist optional; nächste versuchen
            import traceback
            print(f"[stimme] {motor.__name__} fehlgeschlagen: {err}")
            traceback.print_exc()
    return None


def geraeusche(public: str = PUBLIC) -> dict:
    """Erzeugt leise Übergangsgeräusche mit ffmpeg (keine fremden Dateien, keine Lizenzfragen)."""
    ziele = {
        # weiches „Wusch“: gefiltertes Rauschen, das an- und abschwillt
        "whoosh.wav": "anoisesrc=d=0.45:c=pink:a=0.5,highpass=f=300,lowpass=f=3000,"
                      "afade=t=in:d=0.2,afade=t=out:st=0.2:d=0.25",
        # kurzes „Plopp“ für Karten
        "pop.wav": "sine=f=660:d=0.12,afade=t=out:st=0.02:d=0.1",
    }
    fertig = {}
    for name, filt in ziele.items():
        pfad = os.path.join(public, name)
        try:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", filt, pfad], check=True, timeout=30)
            fertig[name.split(".")[0]] = name
        except Exception as err:
            print(f"[geräusch] {name} übersprungen: {err}")
    return fertig


# Mindestdauer je Szene in Sekunden, damit man Karten und Zahlen lesen kann
MINDESTDAUER = {"hook": 2.5, "suche": 3.0, "bilanz": 3.5, "studie": 4.5, "hinweis": 3.5, "abspann": 4.0}


def vertonen(video: dict, public: str = PUBLIC) -> dict:
    """Spricht jede Szene ein, setzt Dauer, Wortzeiten und Geräusche. Ohne Stimme: Dauer aus der Wortzahl."""
    os.makedirs(public, exist_ok=True)
    sfx = geraeusche(public) if shutil.which("ffmpeg") else {}
    for i, s in enumerate(video["szenen"]):
        datei = f"s{i}.wav"
        sek = _sprechen(s["sprecher"], os.path.join(public, datei))
        if sek:
            s["audio"], s["dauer"] = datei, round(sek + 0.35, 2)
        else:
            s["audio"], s["dauer"] = None, round(max(3.5, len(s["sprecher"].split()) / 2.6 + 0.8), 2)
        s["woerter"] = wortzeiten(s["sprecher"], s["dauer"] - 0.35 if sek else s["dauer"] - 0.6)
        s["dauer"] = max(s["dauer"], MINDESTDAUER.get(s["typ"], 3.0))
        if i > 0 and "whoosh" in sfx:
            s["sfx"] = sfx["pop"] if s["typ"] == "studie" and "pop" in sfx else sfx["whoosh"]
    video["stimme"] = STIMME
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
