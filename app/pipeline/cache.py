"""Zwischenspeicher und Tageszähler.

Zwischenspeicher: dieselbe Behauptung wird nur einmal teuer geprüft. Gespeichert werden nur
vollständige Ergebnisse, und jeder Eintrag gehört zu einer Version der Prüfung und einem Modell.
Ändert sich eines davon, gelten alte Einträge nicht mehr (alte Fehler bleiben nicht 90 Tage stehen).

Tageszähler: Gratis-Limit pro Gerät und pro IP-Adresse sowie eine Obergrenze für den ganzen Dienst.
Gespeichert werden nur Prüfsummen, keine Geräte-Kennungen oder IP-Adressen im Klartext.
"""
import contextlib
import hashlib
import json
import os
import re
import sqlite3
import threading
import time

DB = os.getenv("CACHE_DB", "faktencheck.db")
MAX_AGE_DAYS = int(os.getenv("CACHE_MAX_AGE_DAYS", "90"))  # Studienlage ändert sich langsam

# Bei jeder Änderung, die Ergebnisse beeinflusst (Suche, Filter, Einordnung), hochzählen.
PIPELINE_VERSION = "3"  # 3: strengere Regeln für sensible Themen, Konsens-Hinweis

_LOCK = threading.Lock()


@contextlib.contextmanager
def _conn():
    """Verbindung öffnen, am Ende speichern (bei Fehler verwerfen) und wieder schließen."""
    c = sqlite3.connect(DB, timeout=10)
    try:
        c.execute("CREATE TABLE IF NOT EXISTS checks (key TEXT PRIMARY KEY, created REAL, data TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS usage (device TEXT, day TEXT, n INTEGER, PRIMARY KEY(device, day))")
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def _model() -> str:
    return os.getenv("LLM_MODEL", "claude-haiku-5-5")


def key_for(claim: str) -> str:
    """Schlüssel aus Behauptung, Version und Modell.

    Die Wortreihenfolge bleibt erhalten: „Kinder brauchen mehr Schlaf als Erwachsene“ und
    „Erwachsene brauchen mehr Schlaf als Kinder“ sind verschiedene Aussagen.
    Groß-/Kleinschreibung, Satzzeichen und doppelte Leerzeichen spielen keine Rolle.
    """
    norm = " ".join(re.sub(r"[^a-zäöüß0-9 ]", " ", claim.lower()).split())
    return hashlib.sha256(f"v{PIPELINE_VERSION}|{_model()}|{norm}".encode()).hexdigest()


def get(claim: str):
    with _conn() as c:
        row = c.execute("SELECT created, data FROM checks WHERE key=?", (key_for(claim),)).fetchone()
    if row and time.time() - row[0] < MAX_AGE_DAYS * 86400:
        return json.loads(row[1])
    return None


def put(claim: str, result: dict) -> None:
    """Speichert nur vollständige Ergebnisse. Teilergebnisse (z. B. Datenbank ausgefallen) nie."""
    if not result.get("vollstaendig", False):
        return
    with _conn() as c:
        c.execute("REPLACE INTO checks VALUES (?,?,?)", (key_for(claim), time.time(), json.dumps(result)))


def forget(claim: str) -> bool:
    """Löscht einen gespeicherten Eintrag, z. B. nach einer Fehlermeldung. True, wenn es ihn gab."""
    with _conn() as c:
        return c.execute("DELETE FROM checks WHERE key=?", (key_for(claim),)).rowcount > 0


# ---------------------------------------------------------------- Tageszähler

def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _anon(name: str, day: str) -> str:
    """Prüfsumme statt Klartext; durch das Datum lassen sich Tage nicht miteinander verknüpfen."""
    salt = os.getenv("LIMIT_SALT", "faktencheck")
    return hashlib.sha256(f"{salt}|{day}|{name}".encode()).hexdigest()[:24]


def reserve(limits: list[tuple[str, str, int]]) -> tuple[str | None, list[str]]:
    """Prüft mehrere Tageslimits auf einmal und zählt nur hoch, wenn keines überschritten ist.

    limits: Liste aus (Bezeichnung, Kennung, Höchstzahl), z. B. ("geraet", "abc", 3).
    Rückgabe: (Bezeichnung des überschrittenen Limits oder None, reservierte Schlüssel).
    Die Schlüssel gibt man release() zurück, wenn die Prüfung scheitert.
    """
    day = _today()
    keys = [(label, _anon(name, day), limit) for label, name, limit in limits]
    with _LOCK, _conn() as c:
        c.execute("DELETE FROM usage WHERE day < ?", (day,))  # Datensparsamkeit: nur heute behalten
        for label, key, limit in keys:
            row = c.execute("SELECT n FROM usage WHERE device=? AND day=?", (key, day)).fetchone()
            if (row[0] if row else 0) >= limit:
                return label, []
        for _, key, _ in keys:
            c.execute("INSERT OR IGNORE INTO usage VALUES (?,?,0)", (key, day))
            c.execute("UPDATE usage SET n=n+1 WHERE device=? AND day=?", (key, day))
    return None, [key for _, key, _ in keys]


def release(keys: list[str]) -> None:
    """Gibt reservierte Plätze zurück (gescheiterte Prüfungen zählen nicht aufs Kontingent)."""
    if not keys:
        return
    day = _today()
    with _LOCK, _conn() as c:
        for key in keys:
            c.execute("UPDATE usage SET n=MAX(n-1,0) WHERE device=? AND day=?", (key, day))


def count_and_increment(device: str) -> int:
    """Alter Einzelzähler (nur noch für Werkzeuge). Gibt den neuen Stand zurück."""
    day = _today()
    key = _anon(device, day)
    with _LOCK, _conn() as c:
        c.execute("DELETE FROM usage WHERE day < ?", (day,))
        c.execute("INSERT OR IGNORE INTO usage VALUES (?,?,0)", (key, day))
        c.execute("UPDATE usage SET n=n+1 WHERE device=? AND day=?", (key, day))
        return c.execute("SELECT n FROM usage WHERE device=? AND day=?", (key, day)).fetchone()[0]
