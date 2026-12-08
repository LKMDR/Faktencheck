"""Tests für sensible Themen (Lösungsplan C1): strengere Regeln, Konsens-Hinweis, zurückgezogene Studien.

Ohne Internet und ohne API-Schlüssel: python -m unittest discover tests
"""
import importlib
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CACHE_DB", os.path.join(tempfile.mkdtemp(), "test.db"))

import app.pipeline as P  # noqa: E402
from app.pipeline.quality import is_acceptable  # noqa: E402
from app.pipeline.schutz import sensibel  # noqa: E402

J = importlib.import_module("app.pipeline.judge")

SATZ = "Vaccination with MMR was not associated with an increased risk of autism in this nationwide cohort of children."


def studie(nr, typ="Kohortenstudie", level=3):
    return {"title": f"Studie {nr}", "year": 2019, "journal": "J", "study_type": typ, "evidence_level": level,
            "doi": f"10.1/{nr}", "abstract": SATZ + " Short note."}


def urteil(nr, haltung="widerspricht", beleg=SATZ):
    return {"nr": nr, "haltung": haltung, "beleg": beleg, "kurz": "x", "bezug": "direkt"}


class Erkennung(unittest.TestCase):
    def test_sensible_themen(self):
        self.assertIn("impfung", sensibel(["Impfungen verursachen Autismus"]))
        self.assertIn("corona", sensibel(["Masken schützen nicht vor Atemwegsinfekten"]))
        self.assertIn("alternativmedizin", sensibel(["Globuli wirken besser als Placebo"]))
        self.assertIn("strahlung", sensibel(["5G macht krank"]))
        self.assertEqual(sensibel(["Kaffee stört den Schlaf"]), [])


class StrengeRegeln(unittest.TestCase):
    def test_schwache_studienart_landet_bei_unklar(self):
        studien = [studie(1, "Sonstige Studie", 1), studie(2)]
        res = J.sort_judgements(studien, [urteil(1), urteil(2)], streng=True)
        self.assertEqual([i["titel"] for i in res["contra"]], ["Studie 2"])
        self.assertIn("aussagekräftige Studienarten", res["unklar"][0]["einschraenkung"])

    def test_satzfetzen_als_zitat_reicht_nicht(self):
        fetzen = "not associated with an increased risk"
        res = J.sort_judgements([studie(1)], [urteil(1, beleg=fetzen)], streng=True)
        self.assertEqual(res["contra"], [])
        self.assertIn("ganzer, eindeutiger Satz", res["unklar"][0]["einschraenkung"])
        # ohne strenge Regeln ist derselbe Fall erlaubt
        self.assertEqual(len(J.sort_judgements([studie(1)], [urteil(1, beleg=fetzen)])["contra"]), 1)

    def test_zweite_pruefung_bei_sensiblen_themen_immer_an(self):
        gesehen = []

        def fake(args):
            gesehen.append(args[0])
            return {"kausal": True, "bewertungen": [urteil(1)]}

        with mock.patch.object(J, "_rate_chunk", fake), mock.patch.object(J, "USE_SECOND_OPINION", False):
            J.judge("Impfungen verursachen Autismus", [studie(1)], streng=True)
        self.assertIn(J.SECOND_OPINION, gesehen)

    def test_pipeline_schaltet_streng_bei_sensiblem_thema(self):
        aufrufe = {}

        def fake_judge(claim, studien, streng=False):
            aufrufe["streng"] = streng
            return {"pro": [], "contra": [], "unklar": [], "kausal": False, "luecken": []}

        with mock.patch.object(P, "search_all", lambda q, fehler=None: []), \
                mock.patch.object(P, "filter_and_rank", lambda raw, queries: ([], [])), \
                mock.patch.object(P, "judge", fake_judge):
            res = P.check_claim("Impfungen verursachen Autismus bei Kindern", ["mmr autism"])
        self.assertTrue(aufrufe["streng"])
        self.assertEqual(res["sensibel"], ["impfung"])
        self.assertIn("hitzig diskutiert", res["lesehilfen"][-1])


class Konsens(unittest.TestCase):
    def eintrag(self, typ, bezug="direkt"):
        return {"studientyp": typ, "bezug": bezug}

    def test_zwei_uebersichten_auf_einer_seite_keine_auf_der_anderen(self):
        b = {"pro": [self.eintrag("Fall-Kontroll-/Querschnittsstudie")],
             "contra": [self.eintrag("Meta-Analyse"), self.eintrag("Systematisches Review")]}
        self.assertEqual(J.konsens(b), "contra")
        satz = J.konsens_satz("contra", b)
        self.assertIn("2 Auswertungen", satz)
        self.assertIn("sprechen dagegen, keine dafür", satz)

    def test_kein_konsens_bei_uebersicht_auf_beiden_seiten(self):
        b = {"pro": [self.eintrag("Meta-Analyse")], "contra": [self.eintrag("Meta-Analyse"), self.eintrag("Meta-Analyse")]}
        self.assertIsNone(J.konsens(b))

    def test_indirekte_uebersichten_zaehlen_nicht(self):
        b = {"pro": [], "contra": [self.eintrag("Meta-Analyse", "indirekt"), self.eintrag("Meta-Analyse")]}
        self.assertIsNone(J.konsens(b))


class Zurueckgezogen(unittest.TestCase):
    def test_zurueckgezogene_studie_wird_aussortiert(self):
        s = {"doi": "10.1016/s0140-6736(97)11096-0", "retracted": True, "abstract": "x" * 300,
             "journal": "The Lancet", "indexed": True}
        self.assertEqual(is_acceptable(s), (False, "zurückgezogen"))


if __name__ == "__main__":
    unittest.main()
