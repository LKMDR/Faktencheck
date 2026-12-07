"""Tests für das neue Videoformat (ohne KI und ohne Rendern)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot import video_szenen as vs  # noqa: E402

TEXTE = {k: f"Text {k}" for k in vs.TEXTE_SCHEMA["required"]}
TEXTE["hook"] = "Macht Kaffee *wach?*"


def studie(titel, jahr=2020):
    return {"titel": titel, "jahr": jahr, "studientyp": "RCT", "kurz": "Ein Satz zum Ergebnis.",
            "teilnehmer": "120", "doi": "10.1/x"}


class SzenenTest(unittest.TestCase):
    def test_zahlen_kommen_aus_dem_ergebnis(self):
        result = {"behauptung": "Kaffee macht wach", "pro": [studie("A"), studie("B")],
                  "contra": [studie("C")], "unklar": [studie("D")] * 3}
        video = vs.szenen_bauen(result, TEXTE)
        bilanz = next(s for s in video["szenen"] if s["typ"] == "bilanz")
        self.assertEqual((bilanz["pro"], bilanz["contra"], bilanz["unklar"]), (2, 1, 3))
        suche = next(s for s in video["szenen"] if s["typ"] == "suche")
        self.assertEqual(suche["gefunden"], 6)
        studien = [s for s in video["szenen"] if s["typ"] == "studie"]
        self.assertEqual([s["seite"] for s in studien], ["pro", "contra"])
        self.assertEqual(studien[0]["doi"], "10.1/x")
        self.assertEqual(video["szenen"][-1]["typ"], "abspann")

    def test_fehlende_seite_wird_ausgelassen(self):
        result = {"behauptung": "X", "pro": [studie("A")], "contra": [], "unklar": []}
        video = vs.szenen_bauen(result, TEXTE)
        self.assertEqual([s.get("seite") for s in video["szenen"] if s["typ"] == "studie"], ["pro"])

    def test_wortzeiten_steigen_und_passen_in_die_dauer(self):
        zeiten = vs.wortzeiten("Das ist ein kurzer Satz", 3.0)
        self.assertEqual(len(zeiten), 5)
        self.assertTrue(all(a["bis"] <= b["von"] + 0.01 for a, b in zip(zeiten, zeiten[1:])))
        self.assertLessEqual(zeiten[-1]["bis"], 3.0)

    def test_vertonen_ohne_stimme(self):
        import tempfile
        video = {"app_url": "x", "szenen": [{"typ": "hook", "text": "t", "sprecher": "Eins zwei drei vier"}]}
        with tempfile.TemporaryDirectory() as d:
            alt, vs.PIPER_MODEL = vs.PIPER_MODEL, None
            try:
                vs.vertonen(video, d)
            finally:
                vs.PIPER_MODEL = alt
        s = video["szenen"][0]
        self.assertIsNone(s["audio"])
        self.assertGreaterEqual(s["dauer"], 3.5)
        self.assertEqual(len(s["woerter"]), 4)
        self.assertGreaterEqual(s["dauer"], vs.MINDESTDAUER["hook"])

    def test_gesprochene_zahlen_passen_zum_bild(self):
        result = {"behauptung": "X", "pro": [studie("A")] * 4, "contra": [studie("C")] * 2, "unklar": [studie("D")]}
        video = vs.szenen_bauen(result, TEXTE)
        bilanz = next(s for s in video["szenen"] if s["typ"] == "bilanz")
        self.assertEqual(bilanz["sprecher"], "Vier sprechen dafür. Zwei dagegen. Eine ist unklar.")
        self.assertIn("sieben Studien", video["szenen"][0]["sprecher"])
        self.assertIn("vier dafür, zwei dagegen", video["szenen"][-1]["sprecher"])

    def test_studienart_in_alltagssprache(self):
        result = {"behauptung": "X", "pro": [dict(studie("A"), studientyp="Meta-Analyse")], "contra": [], "unklar": []}
        karte = next(s for s in vs.szenen_bauen(result, TEXTE)["szenen"] if s["typ"] == "studie")
        self.assertEqual(karte["art"], "Auswertung vieler Studien (Meta-Analyse)")

    def test_kuerzen(self):
        self.assertEqual(vs.kuerzen("a b c d", 2), "a b…")
        self.assertEqual(vs.kuerzen("", 3), "")


if __name__ == "__main__":
    unittest.main()
