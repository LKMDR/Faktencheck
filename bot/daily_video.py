"""Content-Bot: erzeugt jeden Tag automatisch ein Hochkant-Video (9:16) zu einem verbreiteten Mythos.

Ablauf:
  1. Nächste Behauptung aus bot/claims_queue.txt nehmen
  2. Mit dem eigenen Faktenchecker prüfen (gleiche Pipeline wie die App = Produktdemo)
  3. Sprechtext schreiben lassen (neutral, mit Studienangaben)
  4. Video rendern: Text-Folien mit ffmpeg, optional Stimme mit Piper (Open-Source-TTS, lokal, kostenlos)
  5. Ergebnis landet in out/ – die GitHub Action lädt es als Entwurf hoch (DRAFT_MODE),
     später automatisch auf YouTube/Instagram/TikTok (siehe README).

Aufruf:  python -m bot.daily_video
"""
import json
import os
import shutil
import subprocess
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline import check_claim  # noqa: E402
from app.pipeline.schutz import bewerten  # noqa: E402
from bot.sicher import beschreibung_bauen, freigabe, freigabe_datei, zahlen_pruefen  # noqa: E402
from app.pipeline.llm import ask_json  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
QUEUE = os.path.join(HERE, "claims_queue.txt")
DONE = os.path.join(HERE, "claims_done.txt")
OUT = os.path.join(os.path.dirname(HERE), "out")
FONT = os.getenv("VIDEO_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
PIPER_MODEL = os.getenv("PIPER_MODEL")  # z. B. de_DE-thorsten-medium.onnx
APP_URL = os.getenv("APP_URL", "faktencheck.app")

SCRIPT_SYSTEM = f"""Du schreibst Sprechtexte für 30–40-sekündige Kurzvideos eines Faktencheck-Kanals.
Ton: ruhig, neutral, respektvoll. Niemals Personen oder Creator angreifen, nie "Lüge" oder "Fake" sagen.
Nur Fakten aus dem übergebenen Prüfergebnis verwenden – nichts hinzuerfinden.
Der Kanal urteilt NICHT („stimmt“/„stimmt nicht“), er zeigt beide Seiten. Die Zuschauer entscheiden selbst.
Aufbau in genau 5 Folien:
 1. Hook: die Behauptung als Frage (max. 10 Wörter)
 2. Was spricht dafür? Die aussagekräftigste Studie dafür (Studienart + Jahr), oder „kaum Studien dafür“
 3. Was spricht dagegen? Die aussagekräftigste Studie dagegen (Studienart + Jahr), oder „kaum Studien dagegen“
 4. Worauf man achten sollte (z. B. Experiment vs. Beobachtung, kleine Gruppe) – ohne Urteil
 5. "Lies selbst nach: alle Studien in der App – Link in Bio, {APP_URL}"
Jede Folie: "bild" = kurzer Bildschirmtext (max. 12 Wörter), "sprecher" = gesprochener Satz (max. 25 Wörter).
Dazu "beschreibung": Videobeschreibung OHNE Links (die Studien-Links fügt das Programm an), mit 5 Hashtags.
Nenne nur Zahlen und Jahre, die im Prüfergebnis stehen.
"""

SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "folien": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"bild": {"type": "string"}, "sprecher": {"type": "string"}},
                "required": ["bild", "sprecher"],
            },
        },
        "beschreibung": {"type": "string"},
    },
    "required": ["folien", "beschreibung"],
}


def next_claim() -> tuple[str, list[str]] | None:
    """Zeilenformat: Deutsche Behauptung | englische Suchanfrage | weitere Suchanfrage"""
    done = set(open(DONE, encoding="utf-8").read().splitlines()) if os.path.exists(DONE) else set()
    for line in open(QUEUE, encoding="utf-8"):
        parts = [p.strip() for p in line.split("|") if p.strip()]
        if parts and not parts[0].startswith("#") and parts[0] not in done:
            return parts[0], parts[1:] or [parts[0]]
    return None


def make_script(claim: str, result: dict) -> dict:
    slim = {k: result[k] for k in ("behauptung", "uebersicht", "lesehilfen")}
    for side in ("pro", "contra"):
        slim[side] = [{k: s.get(k) for k in ("titel", "jahr", "studientyp", "design_erklaerung", "kurz", "link", "einschraenkung")}
                      for s in result[side][:3]]
    return ask_json(SCRIPT_SYSTEM, json.dumps(slim, ensure_ascii=False), SCRIPT_SCHEMA, max_tokens=6000)


def tts(text: str, path: str) -> float | None:
    """Spricht den Text mit Piper ein. Gibt die Dauer in Sekunden zurück (oder None ohne Stimme)."""
    if not PIPER_MODEL or not os.path.exists(PIPER_MODEL) or not shutil.which("piper"):
        return None
    try:
        # -m/-f funktionieren in alten und neuen Piper-Versionen
        subprocess.run(["piper", "-m", PIPER_MODEL, "-f", path], input=text.encode(), check=True,
                       capture_output=True, timeout=120)
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, check=True)
        return float(out.stdout.strip())
    except Exception as err:  # Stimme ist nice-to-have, kein Grund für einen Absturz
        print(f"[tts] ohne Stimme weiter: {err}")
        if os.path.exists(path):
            os.remove(path)
        return None


def render_slide(i: int, slide: dict, workdir: str) -> str:
    txt = os.path.join(workdir, f"s{i}.txt")
    with open(txt, "w", encoding="utf-8") as f:
        f.write("\n".join(textwrap.wrap(slide["bild"], 18)))
    audio = os.path.join(workdir, f"s{i}.wav")
    dur = tts(slide["sprecher"], audio) or max(3.5, len(slide["sprecher"].split()) / 2.6)
    clip = os.path.join(workdir, f"s{i}.mp4")
    bg = "0x14213d" if i % 2 == 0 else "0x1f2f55"
    draw = (f"drawtext=fontfile={FONT}:textfile={txt}:fontcolor=white:fontsize=78:line_spacing=18:"
            f"x=(w-text_w)/2:y=(h-text_h)/2")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={bg}:s=1080x1920:d={dur:.2f}:r=30"]
    if os.path.exists(audio):
        cmd += ["-i", audio]
    else:
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono:d={dur:.2f}"]
    cmd += ["-vf", draw, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", clip]
    subprocess.run(cmd, check=True)
    return clip


def render_video(script: dict, name: str) -> str:
    work = os.path.join(OUT, "tmp")
    os.makedirs(work, exist_ok=True)
    clips = [render_slide(i, s, work) for i, s in enumerate(script["folien"])]
    lst = os.path.join(work, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{c}'\n" for c in clips)
    final = os.path.join(OUT, f"{name}.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", final],
                   check=True)
    shutil.rmtree(work)
    return final


def main() -> None:
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("::warning::Secret ANTHROPIC_API_KEY fehlt – Bot pausiert. "
              "Anlegen unter Settings → Secrets and variables → Actions.")
        return
    nxt = next_claim()
    if not nxt:
        print("Warteschlange leer – neue Behauptungen in bot/claims_queue.txt eintragen.")
        return
    claim, queries = nxt
    schutz = bewerten([claim])
    if schutz["stufe"] == "krise":
        # Entscheidung 8.12.: Krisenthemen (Suizid, Selbstverletzung, Essstörungen) bleiben im Bot ausgeschlossen
        print(f"::warning::Krisenthema, kein Video: {claim}")
        with open(DONE, "a", encoding="utf-8") as f:
            f.write(claim + "\n")
        return
    os.makedirs(OUT, exist_ok=True)
    result = check_claim(claim, queries)
    if not result.get("vollstaendig", True):
        # Teilergebnis (Datenbank oder KI ausgefallen): kein Video, Mythos morgen erneut versuchen
        print(f"::warning::Teilergebnis, kein Video heute: {'; '.join(result.get('luecken', []))}")
        return
    if not (result["pro"] or result["contra"]):
        print(f"Zu wenig Studien für ein Video: {claim}")
    else:
        script = make_script(claim, result)
        # Links nur aus den Daten, nie von der KI; Vorsicht-Hinweis und KI-Kennzeichnung fest
        gezeigt = [result["pro"][0] if result["pro"] else None, result["contra"][0] if result["contra"] else None]
        script["beschreibung"] = beschreibung_bauen(script["beschreibung"], gezeigt, claim)
        # Zahlen in den Folien müssen im Prüfergebnis stehen (sonst Warnung zum Nachprüfen)
        daten = json.dumps({k: result.get(k) for k in ("behauptung", "uebersicht", "pro", "contra", "unklar")},
                           ensure_ascii=False)
        warnungen = []
        for i, folie in enumerate(script["folien"], 1):
            falsch = zahlen_pruefen(f"{folie['bild']} {folie['sprecher']}", [daten])
            if falsch:
                warnungen.append(f"Folie {i}: Zahl(en) {falsch} stehen nicht im Prüfergebnis – bitte prüfen")
                print(f"::warning::Folie {i}: Zahl(en) {falsch} nicht im Prüfergebnis")
        name = f"video_{len(open(DONE).read().splitlines()) + 1 if os.path.exists(DONE) else 1:03d}"
        path = render_video(script, name)
        info = freigabe(claim)
        freigabe_datei(OUT, name, info)
        with open(os.path.join(OUT, f"{name}.txt"), "w", encoding="utf-8") as f:
            f.write(script["beschreibung"])
        with open(os.path.join(OUT, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump({"claim": claim, "result": result, "script": script, "warnungen": warnungen,
                       "freigabe": info, "schutzstufe": schutz["stufe"]}, f, ensure_ascii=False, indent=2)
        print(f"Fertig: {path}")
    with open(DONE, "a", encoding="utf-8") as f:
        f.write(claim + "\n")


if __name__ == "__main__":
    main()
