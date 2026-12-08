"""Prüfungen im Hintergrund, damit die App den Fortschritt anzeigen kann.

Ablauf: Die App startet eine Prüfung und bekommt sofort eine Auftrags-Nummer zurück.
Dann fragt sie alle 1–2 Sekunden nach dem Stand („Suche Studien …“, „Lese Volltexte …“)
und zeigt ihn an, bis das Ergebnis da ist.
"""
import os
import threading
import time
import uuid

MAX_AGE = 3600  # fertige Aufträge nach 1 Stunde vergessen
MAX_JOBS = 500  # Schutz vor zu vielen gleichzeitigen Aufträgen im Speicher
MAX_LAUFEND = int(os.getenv("MAX_LAUFENDE_PRUEFUNGEN", "8"))  # so viele Prüfungen gleichzeitig (Speicher, Kosten)


class Ausgelastet(RuntimeError):
    """Gerade laufen zu viele Prüfungen – später erneut versuchen."""


class JobStore:
    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, work, *args, on_error=None) -> str:
        """Startet work(progress, *args) im Hintergrund. progress(text) meldet einen neuen Schritt.

        on_error: wird aufgerufen, wenn die Prüfung scheitert (z. B. um das Gratis-Kontingent zurückzugeben).
        """
        self._cleanup()
        job_id = uuid.uuid4().hex
        job = {"status": "laeuft", "schritte": [], "ergebnis": None, "fehler": None, "gestartet": time.time()}
        with self._lock:
            laufend = sum(1 for v in self._jobs.values() if v["status"] == "laeuft")
            if len(self._jobs) >= MAX_JOBS or laufend >= MAX_LAUFEND:
                raise Ausgelastet("Gerade sind zu viele Prüfungen gleichzeitig unterwegs. Bitte gleich nochmal versuchen.")
            self._jobs[job_id] = job

        def progress(text: str) -> None:
            with self._lock:
                job["schritte"].append({"text": text, "zeit": round(time.time() - job["gestartet"], 1)})

        def run():
            try:
                result = work(progress, *args)
                with self._lock:
                    job["ergebnis"], job["status"] = result, "fertig"
            except Exception as err:  # Fehler verständlich an die App weitergeben
                with self._lock:
                    job["fehler"], job["status"] = str(err), "fehler"
                if on_error:
                    try:
                        on_error()
                    except Exception as cb_err:
                        print(f"[jobs] Aufräumen nach Fehler fehlgeschlagen: {cb_err}")

        threading.Thread(target=run, daemon=True).start()
        return job_id

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {**job, "schritte": list(job["schritte"]), "dauer": round(time.time() - job["gestartet"], 1)}

    def _cleanup(self) -> None:
        now = time.time()
        with self._lock:
            for job_id in [j for j, v in self._jobs.items() if now - v["gestartet"] > MAX_AGE]:
                del self._jobs[job_id]


JOBS = JobStore()
