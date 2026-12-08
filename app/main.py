"""Web-Server: liefert die App (PWA) aus und nimmt Checks entgegen.

Start lokal:  uvicorn app.main:app --reload
"""
import html
import os
import tempfile
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .jobs import JOBS, Ausgelastet
from .pipeline import cache, check_transcript
from .pipeline.transcribe import UngueltigeDatei, pruefen as transcribe_check, transcribe

FREE_PER_DAY = int(os.getenv("FREE_CHECKS_PER_DAY", "3"))
# Zweite Grenze pro IP-Adresse: wer bei jeder Anfrage eine neue Geräte-Kennung schickt, kommt nicht weit.
# Großzügiger als pro Gerät, weil sich Familien oder Büros eine Adresse teilen.
FREE_PER_IP = int(os.getenv("FREE_CHECKS_PER_IP", "15"))
# Obergrenze für den ganzen Dienst pro Tag (Kostenschutz, gilt auch für Premium).
MAX_PER_DAY = int(os.getenv("MAX_CHECKS_PER_DAY", "100"))
# Hinter einem Proxy (z. B. Hugging Face) steht die echte Adresse im Header X-Forwarded-For.
TRUST_PROXY = os.getenv("TRUST_PROXY", "1") == "1"
PREMIUM_TOKENS = {t for t in os.getenv("PREMIUM_TOKENS", "").split(",") if t}  # Übergang, bis Stripe/RevenueCat angebunden ist
MAX_UPLOAD_MB = 80
STATIC = os.path.join(os.path.dirname(__file__), "static")

app = FastAPI(title="Faktencheck")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/manifest.json")
def manifest():
    return FileResponse(os.path.join(STATIC, "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(os.path.join(STATIC, "sw.js"), media_type="application/javascript")


def _client_ip(request: Request) -> str:
    """Adresse des Nutzers. Hinter einem Proxy der letzte Eintrag in X-Forwarded-For:
    den hängt der Proxy selbst an, frühere Einträge kann der Nutzer frei erfinden."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if TRUST_PROXY and forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unbekannt"


def _enforce_limit(request: Request) -> list[str]:
    """Prüft alle Tageslimits und reserviert einen Platz. Gibt die Schlüssel zum Zurückgeben zurück."""
    ip = _client_ip(request)
    limits = [("gesamt", "__gesamt__", MAX_PER_DAY)]
    token = request.headers.get("x-premium-token", "")
    if not (token and token in PREMIUM_TOKENS):
        device = (request.headers.get("x-device-id") or "")[:100] or ip
        limits += [("geraet", f"geraet:{device}", FREE_PER_DAY), ("ip", f"ip:{ip}", FREE_PER_IP)]
    exceeded, keys = cache.reserve(limits)
    if exceeded == "gesamt":
        raise HTTPException(503, "Heute sind alle Prüfungen vergeben. Morgen geht es weiter, danke für deine Geduld.")
    if exceeded:
        raise HTTPException(429, f"Gratis-Limit von {FREE_PER_DAY} Checks pro Tag erreicht. Premium: unbegrenzt.")
    return keys


@app.post("/api/check")
def api_check(request: Request, file: UploadFile | None = File(None), text: str | None = Form(None)):
    """Startet eine Prüfung im Hintergrund und gibt sofort die Auftrags-Nummer zurück."""
    return JSONResponse({"job": _start_check(request, file, text)})


@app.get("/api/status/{job_id}")
def api_status(job_id: str, request: Request):
    """Stand einer Prüfung: Schritte bisher, und am Ende das Ergebnis oder der Fehler.
    Das Transkript bekommt nur das Gerät, das die Prüfung gestartet hat."""
    job = JOBS.get(job_id, request.headers.get("x-device-id"))
    if job is None:
        raise HTTPException(404, "Diese Prüfung ist nicht (mehr) bekannt. Bitte neu starten.")
    return JSONResponse(job)


def _start_check(request: Request, file: UploadFile | None, text: str | None) -> str:
    # Erst die Eingabe prüfen, dann das Kontingent: ungültige Eingaben kosten nichts.
    if text and text.strip():
        text = text.strip()[:5000]
        if len(text) < 20:
            raise HTTPException(422, "Bitte die Aussage etwas ausführlicher eingeben.")
        work, arg = _work_text, text
    elif file is not None:
        path = _save_upload(file)  # Datei sofort speichern – die Anfrage ist gleich vorbei
        try:
            transcribe_check(path)
        except UngueltigeDatei as err:
            os.remove(path)
            raise HTTPException(422, str(err))
        work, arg = _work_file, path
    else:
        raise HTTPException(400, "Bitte ein Video/Audio hochladen oder Text eingeben.")
    try:
        keys = _enforce_limit(request)
    except HTTPException:
        if work is _work_file:
            os.remove(arg)
        raise
    try:
        # Scheitert die Prüfung, zählt sie nicht aufs Gratis-Kontingent.
        besitzer = (request.headers.get("x-device-id") or "")[:100] or None
        return JOBS.start(work, arg, keys, on_error=lambda: cache.release(keys), besitzer=besitzer)
    except Ausgelastet as err:
        cache.release(keys)
        if work is _work_file:
            os.remove(arg)
        raise HTTPException(503, str(err))


def _ergebnis(result: dict, keys: list[str]) -> dict:
    # Nichts mit Studien geprüft (nur Nachrichten, Zitate …): kostet kein Gratis-Kontingent.
    if not result.get("anzahl_geprueft"):
        cache.release(keys)
    return result


def _work_text(progress, text: str, keys: list[str]) -> dict:
    return _ergebnis(check_transcript(text, progress), keys)


def _work_file(progress, path: str, keys: list[str]) -> dict:
    try:
        progress("Wandle die Sprache im Video in Text um")
        transcript = transcribe(path)
    finally:
        os.remove(path)
    if len(transcript) < 20:
        raise RuntimeError("Im Video wurde kaum Sprache erkannt. Steht die Behauptung nur als Text im Video? "
                           "Dann tippe sie bitte ein.")
    return _ergebnis(check_transcript(transcript, progress), keys)


def _save_upload(file: UploadFile) -> str:
    """Speichert den Upload und bricht ab, sobald er zu groß wird (nicht erst am Ende)."""
    suffix = os.path.splitext(file.filename or "")[1].lower()
    if not suffix.isascii() or not suffix[1:].isalnum() or len(suffix) > 6:
        suffix = ".mp4"
    path = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}{suffix}")
    limit = MAX_UPLOAD_MB * 1024 * 1024
    written = 0
    with open(path, "wb") as out:
        while chunk := file.file.read(1024 * 1024):
            written += len(chunk)
            if written > limit:
                out.close()
                os.remove(path)
                raise HTTPException(413, f"Datei zu groß (max. {MAX_UPLOAD_MB} MB).")
            out.write(chunk)
    return path


@app.post("/share")
def share_target(request: Request, media: UploadFile | None = File(None),
                       text: str | None = Form(None), url: str | None = Form(None)):
    """Ziel für 'Teilen -> Faktencheck' auf Android (Web Share Target der PWA).

    Startet die Prüfung und leitet zur App weiter, die dann den Fortschritt anzeigt.
    """
    try:
        job_id = _start_check(request, media, text)
    except HTTPException as err:
        return HTMLResponse(f"<p>{html.escape(str(err.detail))}</p><p><a href='/'>Zurück</a></p>",
                            status_code=err.status_code)
    return RedirectResponse(f"/?job={job_id}", status_code=303)
