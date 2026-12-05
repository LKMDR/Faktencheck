"""Kleiner HTTP-Helfer nur mit der Standardbibliothek (keine Extra-Abhängigkeit)."""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+\S+|Invalid header value b'[^']*')")


def redact(text: str) -> str:
    """Entfernt alles, was wie ein Schlüssel aussieht, aus Fehlermeldungen und Berichten."""
    return _SECRET.sub("[geschwärzt]", str(text))


USER_AGENT = f"Faktencheck/0.1 (mailto:{os.getenv('CONTACT_EMAIL', 'kontakt@example.com')})"


# Dienste, die in diesem Lauf wiederholt versagt haben, werden übersprungen (spart Wartezeit)
_FAILURES: dict[str, int] = {}
_PAUSED_UNTIL: dict[str, float] = {}
BREAKER_LIMIT = 4      # so viele Fehler hintereinander …
BREAKER_PAUSE = 60.0   # … dann diesen Dienst so viele Sekunden pausieren, danach neu versuchen
# NCBI erlaubt 3 Anfragen/Sekunde ohne Schlüssel, 10 mit Schlüssel – wir bleiben mit Abstand darunter
_THROTTLE = {"eutils.ncbi.nlm.nih.gov": 0.15 if os.getenv("NCBI_API_KEY") else 0.45}
_LAST_CALL: dict[str, float] = {}
_LOCK = threading.Lock()


class ServiceUnavailable(RuntimeError):
    pass


def get_json(url: str, params: dict | None = None, retries: int = 1, timeout: int = 12) -> dict:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    return json.loads(_request(url, None, {}, retries, timeout))


def get_text(url: str, params: dict | None = None, retries: int = 1, timeout: int = 12) -> str:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    return _request(url, None, {}, retries, timeout)


def post_json(url: str, payload: dict, headers: dict, timeout: int = 60) -> dict:
    data = json.dumps(payload).encode()
    hdrs = {"content-type": "application/json", **headers}
    return json.loads(_request(url, data, hdrs, 1, timeout))


def _request(url, data, headers, retries, timeout) -> str:
    host = urllib.parse.urlsplit(url).netloc
    if _FAILURES.get(host, 0) >= BREAKER_LIMIT:
        if time.time() < _PAUSED_UNTIL.get(host, 0):
            raise ServiceUnavailable(f"{host} kurz pausiert (zu viele Fehler hintereinander)")
        _FAILURES[host] = BREAKER_LIMIT - 1  # Pause vorbei: noch ein Versuch
    gap = _THROTTLE.get(host)
    if gap:
        with _LOCK:
            wait = _LAST_CALL.get(host, 0) + gap - time.time()
            if wait > 0:
                time.sleep(wait)
            _LAST_CALL[host] = time.time()
    headers = {"User-Agent": USER_AGENT, **headers}
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
            _FAILURES[host] = 0
            return body
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")[:300]
            last_err = RuntimeError(redact(f"HTTP {err.code}: {detail}"))
            if err.code in (400, 401, 403, 404):  # Wiederholen hilft hier nicht
                break
            if err.code == 429 and "budget" in detail.lower():  # Tageskontingent leer – heute zwecklos
                _FAILURES[host] = BREAKER_LIMIT
                _PAUSED_UNTIL[host] = time.time() + 24 * 3600
                break
            if err.code == 429:  # kurz zu viele Anfragen: etwas länger warten, dann erneut
                time.sleep(2.0 * (attempt + 1))
                continue
            time.sleep(1.0 * (attempt + 1))
        except Exception as err:  # Netzwerkfehler, Zeitüberschreitung …
            last_err = RuntimeError(redact(err))
            time.sleep(1.5 * (attempt + 1))
    _FAILURES[host] = _FAILURES.get(host, 0) + 1
    if _FAILURES[host] >= BREAKER_LIMIT and _PAUSED_UNTIL.get(host, 0) < time.time():
        _PAUSED_UNTIL[host] = time.time() + BREAKER_PAUSE
    raise RuntimeError(redact(f"Anfrage an {host} fehlgeschlagen – {last_err}")) from None
