"""Audio/Video -> Text.

Zwei Wege:
  TRANSCRIBE_BACKEND=local   -> faster-whisper auf dem eigenen Server (kostenlos, braucht CPU)
  TRANSCRIBE_BACKEND=openai  -> Whisper-API (kostet pro Minute, kein eigener Rechenaufwand)
"""
import json
import os
import subprocess
import tempfile
import threading
import uuid
import urllib.request

BACKEND = os.getenv("TRANSCRIBE_BACKEND", "local")
LOCAL_MODEL = os.getenv("WHISPER_MODEL", "small")
MAX_SEKUNDEN = int(os.getenv("MAX_VIDEO_SEKUNDEN", "180"))  # längere Videos kosten zu viel Zeit und Geld
MAX_GLEICHZEITIG = int(os.getenv("MAX_TRANSKRIPTIONEN", "2"))  # Whisper braucht viel Speicher

# Nur gewöhnliche Video- und Audiodateien. Wiedergabelisten (HLS, concat) können fremde Adressen
# oder Dateien nachladen und werden deshalb abgelehnt.
ERLAUBTE_FORMATE = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2", "matroska", "webm", "mp3", "wav", "ogg", "aac", "flac"}

_MODEL = None
_MODEL_LOCK = threading.Lock()
_SLOTS = threading.BoundedSemaphore(MAX_GLEICHZEITIG)


class UngueltigeDatei(ValueError):
    """Datei ist kein unterstütztes Video/Audio oder zu lang."""


def pruefen(path: str) -> float:
    """Prüft Format und Länge, bevor irgendetwas Teures passiert. Gibt die Dauer in Sekunden zurück."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format=format_name,duration",
             "-of", "json", path],
            check=True, capture_output=True, text=True, timeout=30,
        ).stdout
        info = json.loads(out).get("format", {})
    except Exception:
        raise UngueltigeDatei("Die Datei ließ sich nicht lesen. Bitte ein normales Video oder eine Audiodatei hochladen.")
    formate = set((info.get("format_name") or "").split(","))
    if not formate or not formate <= ERLAUBTE_FORMATE:
        raise UngueltigeDatei("Dieses Dateiformat wird nicht unterstützt. Bitte ein normales Video (z. B. MP4) hochladen.")
    try:
        dauer = float(info.get("duration") or 0)
    except ValueError:
        dauer = 0.0
    if dauer > MAX_SEKUNDEN:
        raise UngueltigeDatei(f"Das Video ist zu lang (höchstens {MAX_SEKUNDEN // 60} Minuten). "
                              "Bitte nur den Teil mit der Behauptung aufnehmen.")
    return dauer


def to_wav(path: str) -> str:
    """Extrahiert die Tonspur als 16-kHz-Mono-WAV (funktioniert auch für Bildschirmaufnahmen)."""
    out = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-protocol_whitelist", "file", "-i", path,
         "-t", str(MAX_SEKUNDEN), "-vn", "-ac", "1", "-ar", "16000", out],
        check=True, timeout=300,
    )
    return out


def transcribe(path: str) -> str:
    pruefen(path)
    with _SLOTS:  # höchstens MAX_GLEICHZEITIG Transkriptionen auf einmal
        wav = to_wav(path)
        try:
            if BACKEND == "openai":
                return _openai(wav)
            return _local(wav)
        finally:
            os.remove(wav)


def _whisper():
    """Lädt das Whisper-Modell nur einmal (vorher bei jedem Upload neu: langsam und speicherhungrig)."""
    global _MODEL
    with _MODEL_LOCK:
        if _MODEL is None:
            from faster_whisper import WhisperModel  # erst hier importieren: optional

            _MODEL = WhisperModel(LOCAL_MODEL, device="cpu", compute_type="int8")
        return _MODEL


def _local(wav: str) -> str:
    segments, _ = _whisper().transcribe(wav, language=None)
    return " ".join(s.text.strip() for s in segments)


def _openai(wav: str) -> str:
    key = os.environ["OPENAI_API_KEY"]
    boundary = uuid.uuid4().hex
    with open(wav, "rb") as f:
        audio = f.read()
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-1\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\ntext\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
        f"Content-Type: audio/wav\r\n\r\n"
    ).encode() + audio + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/transcriptions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read().decode()
