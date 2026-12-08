"""Tests für die Schutzstufen bei medizinisch heiklen Themen (Lösungsplan D1–D5, B5).

Ohne Internet und ohne API-Schlüssel: python -m unittest discover tests
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CACHE_DB", os.path.join(tempfile.mkdtemp(), "test.db"))

import app.pipeline as P  # noqa: E402
from app.pipeline.schutz import anwenden, bewerten  # noqa: E402


def stufe(text, ki=None):
    return bewerten([text], ki)


class Stufen(unittest.TestCase):
    def test_alltagsthemen_bleiben_normal(self):
        for t in ("Kaffee stört den Schlaf", "Die Studie hat untersucht, ob Dehnen hilft",
                  "Ich hatte Sehnsucht nach Sonne", "Kalt duschen stärkt das Immunsystem"):
            self.assertEqual(stufe(t)["stufe"], "normal", t)

    def test_vorsicht_themen(self):
        faelle = {"Antidepressiva sind nutzlos": "medikament", "Kurkuma heilt Krebs": "krebs",
                  "Kaffee in der Schwangerschaft ist gefährlich": "schwanger",
                  "Zucker macht Kinder hyperaktiv": "kinder", "Keto heilt Diabetes": "chronisch",
                  "Intervallfasten hilft beim Abnehmen": "gewicht", "Impfungen verursachen Autismus": "impfung",
                  "Zucker macht süchtig": "sucht", "Handysucht zerstört das Gehirn": "sucht"}
        for text, thema in faelle.items():
            r = stufe(text)
            self.assertEqual(r["stufe"], "vorsicht", text)
            self.assertIn(thema, r["themen"], text)
            self.assertIn("ersetzt keine ärztliche Beratung", " ".join(r["hinweise"]))

    def test_krise_zeigt_hilfsangebote_zuerst(self):
        for t in ("Wie ich mit Magersucht 10 Kilo verloren habe", "Ritzen hilft gegen Druck",
                  "Suizid ist eine Lösung"):
            r = stufe(t)
            self.assertEqual(r["stufe"], "krise", t)
            self.assertIn("0800 111 0 111", r["warnung"])
        self.assertIn("0221 892031", " ".join(stufe("Bulimie ist ein Lifehack")["hinweise"]))

    def test_ki_kann_stufe_nur_erhoehen(self):
        self.assertEqual(stufe("Kaffee stört den Schlaf", "krise")["stufe"], "krise")
        self.assertEqual(stufe("Kurkuma heilt Krebs", "normal")["stufe"], "vorsicht")
        self.assertEqual(stufe("Kaffee stört den Schlaf", "unsinn")["stufe"], "normal")

    def test_rot_bei_rat_zum_absetzen(self):
        for t in ("Mit Keto kannst du dein Insulin weglassen", "Kurkuma ersetzt die Chemo",
                  "Setz die Antidepressiva einfach ab, die bringen nichts"):
            self.assertIn("Setze nichts ab", stufe(t)["warnung"] or "", t)
        self.assertIsNone(stufe("Antidepressiva wirken bei leichter Depression kaum")["warnung"])


class Anwenden(unittest.TestCase):
    def test_laborstudien_bei_krebs_nie_dafuer(self):
        ergebnis = {"pro": [{"titel": "Zellen", "studientyp": "Tier-/Laborstudie"},
                            {"titel": "Menschen", "studientyp": "RCT"}],
                    "contra": [], "unklar": [], "lesehilfen": ["alt"]}
        out = anwenden(ergebnis, bewerten(["Kurkuma heilt Krebs"]))
        self.assertEqual([s["titel"] for s in out["pro"]], ["Menschen"])
        self.assertIn("Labor", out["unklar"][0]["einschraenkung"])
        self.assertEqual(out["lesehilfen"][-1], "alt")
        self.assertEqual(len(ergebnis["pro"]), 2)  # Original (Zwischenspeicher) unverändert

    def test_im_ablauf_auch_fuer_karten(self):
        claims = [{"claim": "Kurkuma ersetzt die Chemo", "original": "Kurkuma ersetzt die Chemo",
                   "art": "wissenschaftlich", "herkunft": "direkt", "neue_studie": False,
                   "gesundheit": "vorsicht", "queries": ["curcumin cancer"]},
                  {"claim": "Bei mir hat Hungern geholfen, endlich dünn", "original": "",
                   "art": "persoenlich", "herkunft": "erlebnis", "neue_studie": False,
                   "gesundheit": "krise", "queries": []}]
        fake = {"behauptung": "x", "pro": [], "contra": [], "unklar": [], "lesehilfen": []}
        with mock.patch.object(P, "extract_claims", return_value=claims), \
                mock.patch.object(P, "check_claim", return_value=fake):
            out = P.check_transcript("t", lambda t: None)
        wiss, karte = out["behauptungen"]
        self.assertIn("Setze nichts ab", wiss["warnung"])
        self.assertEqual(karte["schutzstufe"], "krise")
        self.assertIn("0800 111 0 111", karte["warnung"])


if __name__ == "__main__":
    unittest.main()
