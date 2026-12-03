# Faktencheck – Was sagen die Studien?

Ein Reel wirkt suspekt? Bildschirmaufnahme teilen → die App findet die **Originalstudien**, die
die Aussage stützen, und die, die ihr widersprechen. Nur Primärquellen mit DOI, nach Evidenzstärke sortiert.

---

## So funktioniert es

```
Video/Audio ──► Transkript ──► prüfbare Behauptungen ──► Studiensuche ──► Qualitätsfilter ──► Pro / Contra
              (Whisper)       (Sprachmodell)           (PubMed,          (Urquellen-       (Zitat muss
                                                         OpenAlex)        Prinzip)          wörtlich im
                                                                                            Abstract stehen)
```

| Datei | Aufgabe |
|---|---|
| `app/pipeline/transcribe.py` | Tonspur extrahieren und in Text umwandeln |
| `app/pipeline/claims.py` | Prüfbare Behauptungen + englische Suchbegriffe herausziehen |
| `app/pipeline/search.py` | PubMed und OpenAlex durchsuchen, Dubletten über DOI zusammenführen |
| `app/pipeline/quality.py` | **Urquellen-Regeln:** ohne DOI raus, zurückgezogen raus, Preprint raus, unseriöse Zeitschrift raus; Evidenz-Rangfolge |
| `app/pipeline/__init__.py` | Narrative Reviews (Sekundärquellen) werden durch die Originalstudien aus ihrer Literaturliste ersetzt |
| `app/pipeline/judge.py` | Studie → pro / contra / unklar. **Schutz gegen KI-Erfindungen:** Jede Einordnung braucht einen Satz, der wörtlich im Abstract steht, sonst zählt sie nicht |
| `app/pipeline/cache.py` | Gleiche Behauptung = nur einmal bezahlen; Gratis-Limit pro Gerät |
| `app/main.py` + `app/static/` | Web-App (PWA), auf dem Handy installierbar, Android-„Teilen“-Ziel |
| `bot/daily_video.py` | Content-Bot: erzeugt täglich ein Hochkant-Video zu einem Mythos |
| `.github/workflows/` | Tests bei jeder Änderung + täglicher Bot-Lauf |

Evidenz-Rangfolge: Meta-Analyse > Systematisches Review > RCT > Kohortenstudie > Fall-Kontroll/Querschnitt > Review/Sonstige > Tier-/Laborstudie.

---

## Schritt 1 – Lokal starten (am eigenen PC)

Voraussetzungen: Python 3.11+, ffmpeg.

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # Schlüssel eintragen
set -a && source .env && set +a                         # Windows: Variablen manuell setzen
uvicorn app.main:app --reload
```

Dann <http://localhost:8000> öffnen. Zum ersten Testen einfach eine Aussage ins Textfeld tippen.

Tests (ohne Internet, ohne Schlüssel): `python -m unittest discover tests`

## Schritt 2 – Auf GitHub bringen

1. Auf github.com ein neues Repository anlegen (z. B. `faktencheck`).
2. Diesen Ordner hochladen:
   ```bash
   git add . && git commit -m "Start" && git branch -M main
   git remote add origin https://github.com/DEIN-NAME/faktencheck.git
   git push -u origin main
   ```
3. **Settings → Secrets and variables → Actions → New repository secret:**
   - `ANTHROPIC_API_KEY` (Pflicht)
   - `CONTACT_EMAIL` (Pflicht, wird an PubMed/OpenAlex als Kontakt übermittelt)
   - optional `NCBI_API_KEY`, `OPENALEX_API_KEY`
4. Unter **Variables**: `APP_URL` = Adresse deiner App.
5. Tab **Actions** → „Täglicher Content-Bot“ → **Run workflow**, um es sofort zu testen.

Tipp: Öffentliche Repositories bekommen GitHub Actions kostenlos. Die `.env` mit Schlüsseln
nie hochladen – Schlüssel gehören nur in die Secrets.

## Schritt 3 – App ins Internet stellen

Der `Dockerfile` läuft auf jedem Anbieter, der Docker-Container hostet. Günstige Einstiege:
Hugging Face Spaces (Docker-Space, Port 7860), Render, oder ein kleiner VPS (ab ca. 4–5 €/Monat).
Gratis-Angebote ändern sich oft und schlafen bei Inaktivität ein – vorher aktuelle Bedingungen prüfen.

Lokale Transkription braucht Rechenleistung. Auf sehr kleinen Servern `TRANSCRIBE_BACKEND=openai` nutzen.

## Schritt 4 – Autopilot für Werbevideos

**Stufe 1 (jetzt):** Der Bot erzeugt täglich ein Video als *Entwurf* (Tab Actions → Lauf → Artifacts).
Du prüfst es und postest selbst. Neue Mythen einfach in `bot/claims_queue.txt` eintragen
(Format: `Deutsche Behauptung | englische Suchanfrage | weitere Suchanfrage`).

**Stufe 2 (wenn 20–30 Entwürfe ohne Korrektur durchgingen):** automatisch veröffentlichen.
Es gibt dafür nur offizielle Schnittstellen – keine inoffiziellen Upload-Tools verwenden, sonst droht die Kontosperre:
- **YouTube Shorts:** YouTube Data API v3 (Google-Cloud-Projekt, OAuth-Refresh-Token als Secret).
- **Instagram Reels:** Instagram Graph API, braucht Business- oder Creator-Konto mit verknüpfter Facebook-Seite. Das Video muss dafür öffentlich per URL erreichbar sein.
- **TikTok:** Content Posting API, braucht eine Freigabe (Audit) durch TikTok.

Dafür einen Schritt `python -m bot.publish` in `daily-content.yml` ergänzen (noch nicht enthalten – bewusst, damit nichts ungeprüft rausgeht).

## Geld verdienen

- Gratis: `FREE_CHECKS_PER_DAY` (Standard 3) pro Gerät und Tag.
- Premium: Header `x-premium-token`. Übergangsweise Tokens in `PREMIUM_TOKENS` eintragen;
  später Bezahlung über Stripe (Web) bzw. RevenueCat (App-Stores) anbinden.
- Der Cache sorgt dafür, dass häufige Mythen fast nichts kosten.

## Roadmap

- [ ] Android-App mit schwebendem Button über Instagram (Bildschirm-/Audioaufnahme)
- [ ] iOS: „Teilen“-Erweiterung für Bildschirmaufnahmen
- [ ] Bezahlung (Stripe / RevenueCat)
- [ ] `bot/publish.py` für YouTube, Instagram, TikTok
- [ ] Sperrliste `data/blocklist_journals.txt` mit Raubverlagen füllen
- [ ] Einordnung von Studien stichprobenartig von Menschen prüfen lassen (Qualitätskontrolle)

## Rechtliches (vor dem Start)

- Gewerbe anmelden, Impressum und Datenschutzerklärung (es werden Audiodaten verarbeitet).
- Nie Personen oder Creator als „Lügner“ oder „Fake“ bezeichnen – nur „Studienlage zu dieser Aussage“.
- Hinweis „keine medizinische Beratung“ bleibt sichtbar.
- Videos nicht über Instagram-Links herunterladen (Verstoß gegen Nutzungsbedingungen) – Nutzer teilen ihre eigene Bildschirmaufnahme.
