"""Testlauf für das neue Videoformat. Verändert die Warteschlange NICHT.

  python -m bot.video_test beispiel          → Beispieldaten aus video/src/beispiel.json, ohne KI-Kosten
  python -m bot.video_test mythos [Zeilennr] → echte Prüfung eines Mythos aus bot/claims_queue.txt (Standard: 1)

Ergebnis in out/: video_test.mp4, szenen.json und beschreibung.txt
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot import video_szenen as vs  # noqa: E402
from bot.sicher import beschreibung_bauen, freigabe, freigabe_datei  # noqa: E402

OUT = os.path.join(vs.ROOT, "out")


def mythos(nr: int) -> tuple[str, list[str]]:
    zeilen = [z for z in open(os.path.join(vs.ROOT, "bot", "claims_queue.txt"), encoding="utf-8")
              if z.strip() and not z.startswith("#")]
    teile = [t.strip() for t in zeilen[nr - 1].split("|") if t.strip()]
    return teile[0], teile[1:] or [teile[0]]


def main() -> None:
    modus = sys.argv[1] if len(sys.argv) > 1 else "beispiel"
    os.makedirs(OUT, exist_ok=True)
    if modus == "beispiel":
        video = json.load(open(os.path.join(vs.VIDEO_DIR, "src", "beispiel.json"), encoding="utf-8"))
        beschreibung = "Testvideo mit Beispieldaten – nicht veröffentlichen."
    else:
        from app.pipeline import check_claim
        claim, queries = mythos(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
        print(f"Prüfe: {claim}")
        result = check_claim(claim, queries)
        if not (result["pro"] or result["contra"]):
            sys.exit(f"Zu wenig Studien für ein Video: {claim}")
        if not result.get("vollstaendig", True):
            sys.exit(f"Teilergebnis, kein Video: {'; '.join(result.get('luecken', []))}")
        texte = vs.texte_schreiben(result)
        video = vs.szenen_bauen(result, texte)
        gezeigt = [result["pro"][0] if result["pro"] else None, result["contra"][0] if result["contra"] else None]
        beschreibung = beschreibung_bauen(texte["beschreibung"], gezeigt, claim)
        freigabe_datei(OUT, "video_test", freigabe(claim))
    video = vs.vertonen(video)
    ziel = vs.rendern(video, os.path.join(OUT, "video_test.mp4"))
    with open(os.path.join(OUT, "szenen.json"), "w", encoding="utf-8") as f:
        json.dump(video, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT, "beschreibung.txt"), "w", encoding="utf-8") as f:
        f.write(beschreibung)
    print(f"Fertig: {ziel}")


if __name__ == "__main__":
    main()
