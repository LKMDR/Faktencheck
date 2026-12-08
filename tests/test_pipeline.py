"""Tests ohne Internet und ohne API-Schlüssel: python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["CACHE_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

from app.pipeline import cache  # noqa: E402
from app.pipeline.judge import overview, quote_is_verbatim, reading_hints, sort_judgements  # noqa: E402
from app.pipeline.llm import extract_json  # noqa: E402
from app.pipeline.quality import filter_and_rank, is_acceptable, study_type  # noqa: E402
from app.pipeline.search import merge_by_doi, parse_pubmed_xml, rebuild_abstract  # noqa: E402

ABSTRACT = ("Background: Caffeine is widely consumed. Methods: We randomized 40 adults. "
            "Results: Caffeine taken six hours before bedtime reduced total sleep time by more than one hour. "
            "Conclusion: Late caffeine intake impairs sleep. " * 2)


def study(**kw):
    base = dict(doi="10.1/x", title="A randomized controlled trial of caffeine", year=2020, journal="J Sleep",
                abstract=ABSTRACT, pub_types=["Randomized Controlled Trial"], retracted=False, preprint=False,
                cited_by=10, indexed=True, openalex_id=None, referenced_works=[], source_db="pubmed", pmid="1")
    base.update(kw)
    return base


class Quality(unittest.TestCase):
    def test_study_types(self):
        self.assertEqual(study_type(study(pub_types=["Meta-Analysis"])), "Meta-Analyse")
        self.assertEqual(study_type(study()), "RCT")
        self.assertEqual(study_type(study(pub_types=["article"], title="Caffeine in mice")), "Tier-/Laborstudie")
        self.assertEqual(study_type(study(pub_types=["Review"], title="Caffeine and sleep")), "Narratives Review")

    def test_cochrane_is_systematic_review(self):
        old_cochrane = study(pub_types=["Journal Article", "Review"], title="Melatonin for the prevention and treatment of jet lag",
                             journal="The Cochrane database of systematic reviews", doi="10.1002/14651858.cd001520")
        self.assertEqual(study_type(old_cochrane), "Systematisches Review")

    def test_rejections(self):
        self.assertFalse(is_acceptable(study(doi=None))[0])
        self.assertFalse(is_acceptable(study(retracted=True))[0])
        self.assertFalse(is_acceptable(study(preprint=True))[0])
        self.assertFalse(is_acceptable(study(indexed=False))[0])
        self.assertFalse(is_acceptable(study(abstract="zu kurz"))[0])
        self.assertTrue(is_acceptable(study())[0])

    def test_ranking_prefers_meta_analysis(self):
        keep, dropped = filter_and_rank([
            study(doi="a", pub_types=["Randomized Controlled Trial"], cited_by=5000),
            study(doi="b", pub_types=["Meta-Analysis"], cited_by=1),
            study(doi="c", retracted=True),
        ])
        self.assertEqual([s["doi"] for s in keep], ["b", "a"])
        self.assertEqual(len(dropped), 1)


class Relevance(unittest.TestCase):
    def test_relevance_and_spelling_variants(self):
        from app.pipeline.quality import relevance
        q = ["homeopathy versus placebo meta-analysis"]
        shang = study(title="Are the clinical effects of homoeopathy placebo effects?", abstract="homoeopathy trials")
        other = study(title="Acupuncture for back pain", abstract="Acupuncture versus sham.")
        self.assertGreater(relevance(shang, q), 0.9)
        self.assertLess(relevance(other, q), 0.25)

    def test_relevant_cohort_beats_offtopic_meta_analysis(self):
        q = ["MMR vaccine autism risk"]
        cohort = study(doi="a", title="Measles, Mumps, Rubella Vaccination and Autism: A Nationwide Cohort Study",
                       abstract="MMR vaccination does not increase the risk for autism. " * 5,
                       pub_types=["Journal Article"], cited_by=600)
        meta = study(doi="b", title="Prenatal factors and neurodevelopment: a meta-analysis",
                     abstract="Maternal infection and child outcomes including autism were pooled. " * 5,
                     pub_types=["Meta-Analysis"], cited_by=50)
        keep, dropped = filter_and_rank([meta, cohort], queries=q)
        self.assertEqual(keep[0]["doi"], "a")


class Judge(unittest.TestCase):
    def test_verbatim_quote_check(self):
        good = "Caffeine taken six hours before bedtime reduced total sleep time by more than one hour."
        self.assertTrue(quote_is_verbatim(good, ABSTRACT))
        self.assertFalse(quote_is_verbatim("Caffeine destroys sleep completely in every single person.", ABSTRACT))

    def test_invented_quote_is_downgraded(self):
        s = study()
        s["study_type"], s["evidence_level"] = "RCT", 4
        out = sort_judgements([s], [{"nr": 1, "haltung": "pro", "beleg": "Erfundener Satz, der nicht im Abstract steht."}])
        self.assertEqual(len(out["pro"]), 0)
        self.assertEqual(len(out["unklar"]), 1)

    def test_no_verdict_only_counts(self):
        b = {"pro": [{}, {}], "contra": [{}], "unklar": [], "kausal": False}
        self.assertEqual(overview(b), "2 Studien sprechen dafür, 1 dagegen, 0 sind unklar oder passen nicht genau.")

    def test_second_opinion_disagreement_goes_to_unklar(self):
        s = study()
        s["study_type"], s["evidence_level"] = "RCT", 4
        good = "Caffeine taken six hours before bedtime reduced total sleep time by more than one hour."
        first = [{"nr": 1, "haltung": "stuetzt", "beleg": good, "kurz": "k"}]
        second = [{"nr": 1, "haltung": "widerspricht", "beleg": good, "kurz": "k"}]
        out = sort_judgements([s], first, True, second)
        self.assertEqual(len(out["unklar"]), 1)
        self.assertIn("unterschiedlichen", out["unklar"][0]["einschraenkung"])
        agree = sort_judgements([s], first, True, first)
        self.assertEqual(len(agree["pro"]), 1)

    def test_quote_from_fulltext_counts(self):
        s = study()
        s["study_type"], s["evidence_level"] = "RCT", 4
        s["kontext"] = "Diskussion: The rise in serum creatinine reflects creatine metabolism rather than kidney damage."
        q = "The rise in serum creatinine reflects creatine metabolism rather than kidney damage."
        out = sort_judgements([s], [{"nr": 1, "haltung": "widerspricht", "beleg": q, "kurz": "k"}])
        self.assertEqual(len(out["contra"]), 1)

    def test_hint_for_observational_only(self):
        item = {"design": "beobachtend", "bezug": "direkt", "gelesen": "nur Zusammenfassung (Abstract)"}
        hints = reading_hints({"pro": [item], "contra": [], "unklar": [], "kausal": True})
        self.assertTrue(any("Beobachtungsstudien" in h for h in hints))

    def test_design_from_metadata(self):
        from app.pipeline.judge import design_of
        meta_rct = study(pub_types=["Meta-Analysis"], abstract="We pooled 12 randomized controlled trials of fish oil.")
        meta_obs = study(pub_types=["Meta-Analysis"], title="Sunscreen and melanoma", abstract="We pooled 9 prospective cohort studies.")
        meta_obs["study_type"], meta_rct["study_type"] = "Meta-Analyse", "Meta-Analyse"
        self.assertEqual(design_of(meta_rct), "experimentell")
        self.assertEqual(design_of(meta_obs), "beobachtend")

    def test_new_stance_words_are_mapped(self):
        s = study()
        s["study_type"], s["evidence_level"] = "RCT", 4
        good = "Caffeine taken six hours before bedtime reduced total sleep time by more than one hour."
        out = sort_judgements([s], [{"nr": 1, "haltung": "widerspricht", "beleg": good, "kurz": "k"}])
        self.assertEqual(len(out["contra"]), 1)

    def test_broken_model_items_do_not_crash(self):
        s = study()
        s["study_type"], s["evidence_level"] = "RCT", 4
        out = sort_judgements([s], ["kaputt", {"nr": "x"}, {"nr": 1, "haltung": "unklar", "beleg": "", "kurz": "k"}])
        self.assertEqual(len(out["unklar"]), 1)

    def test_query_expansion(self):
        from app.pipeline.search import expand_queries
        q = expand_queries(["sunscreen melanoma", "sunscreen skin cancer"])
        self.assertIn("sunscreen melanoma randomized controlled trial", q)
        self.assertIn("sunscreen melanoma no effect", q)
        self.assertEqual(len(q), 6)



class Fulltext(unittest.TestCase):
    def test_sections_from_jats(self):
        from app.pipeline.fulltext import extract_sections
        xml = """<article><front><abstract><p>Kurz.</p></abstract></front><body>
        <sec sec-type="results"><title>Results</title><p>Serum creatinine rose by 10%.</p></sec>
        <sec><title>Discussion</title><p>This reflects creatine metabolism.</p>
        <p>A limitation of this study is the short duration.</p></sec>
        <sec><title>Conclusions</title><p>No kidney damage.</p></sec></body>
        <back><ref-list><ref><p>Literatur soll nicht gelesen werden.</p></ref></ref-list></back></article>"""
        sec = extract_sections(xml)
        self.assertIn("Serum creatinine", sec["Ergebnisse"])
        self.assertIn("creatine metabolism", sec["Diskussion"])
        self.assertIn("short duration", sec["Limitationen"])
        self.assertIn("No kidney damage", sec["Schlussfolgerung"])
        self.assertNotIn("Literatur", " ".join(sec.values()))

    def test_no_open_access_keeps_abstract_only(self):
        from unittest import mock
        from app.pipeline import fulltext
        with mock.patch.object(fulltext, "find_pmcid", return_value=None):
            s = fulltext.load_context(study())
        self.assertEqual(s["kontext"], "")
        self.assertIn("nur Zusammenfassung", s["gelesen"])


class Parsing(unittest.TestCase):
    def test_openalex_abstract(self):
        self.assertEqual(rebuild_abstract({"Kaffee": [0], "stört": [1], "Schlaf": [2]}), "Kaffee stört Schlaf")

    def test_pubmed_xml(self):
        xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article>
        <Journal><JournalIssue><PubDate><Year>2019</Year></PubDate></JournalIssue><Title>Sleep</Title></Journal>
        <ArticleTitle>Caffeine and sleep</ArticleTitle><Abstract><AbstractText>Text.</AbstractText></Abstract>
        <PublicationTypeList><PublicationType>Meta-Analysis</PublicationType></PublicationTypeList></Article>
        </MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1/ABC</ArticleId></ArticleIdList>
        </PubmedData></PubmedArticle></PubmedArticleSet>"""
        s = parse_pubmed_xml(xml)[0]
        self.assertEqual((s["doi"], s["year"], s["journal"]), ("10.1/abc", 2019, "Sleep"))
        self.assertIn("Meta-Analysis", s["pub_types"])

    def test_pubmed_ignores_reference_dois(self):
        xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>
        <Journal><JournalIssue><PubDate><MedlineDate>1995 Nov 22-29</MedlineDate></PubDate></JournalIssue><Title>JAMA</Title></Journal>
        <ArticleTitle>Sugar and behavior</ArticleTitle><Abstract><AbstractText>Text.</AbstractText></Abstract></Article>
        </MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1/eigene</ArticleId></ArticleIdList>
        <ReferenceList><Reference><ArticleIdList><ArticleId IdType="doi">10.9/zitiert</ArticleId></ArticleIdList></Reference></ReferenceList>
        </PubmedData></PubmedArticle></PubmedArticleSet>"""
        s = parse_pubmed_xml(xml)[0]
        self.assertEqual(s["doi"], "10.1/eigene")
        self.assertEqual(s["year"], 1995)

    def test_merge_same_title_different_source(self):
        merged = merge_by_doi([study(doi="10.1/a", title="Coffee and Sleep."), study(doi=None, title="Coffee and sleep")])
        self.assertEqual(len(merged), 1)

    def test_merge_keeps_longer_abstract(self):
        merged = merge_by_doi([study(abstract="kurz"), study(abstract=ABSTRACT, cited_by=99, source_db="openalex")])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["abstract"], ABSTRACT)

    def test_extract_json(self):
        self.assertEqual(extract_json('Hier: {"claims": []} fertig'), {"claims": []})


class Secrets(unittest.TestCase):
    def test_redact(self):
        from app.pipeline.http import redact
        txt = redact("Invalid header value b'sk-ant-abc123456789\\nxyz' und sk-ant-api03-ABCDEFGHIJK und Bearer geheim123")
        self.assertNotIn("sk-ant", txt)
        self.assertNotIn("geheim123", txt)

    def test_key_with_linebreak_is_rejected_without_echo(self):
        from app.pipeline import llm
        os.environ["ANTHROPIC_API_KEY"] = "sk-ant-api03-TEIL1\nTEIL2"
        try:
            with self.assertRaises(RuntimeError) as ctx:
                llm.ask("s", "u")
            self.assertNotIn("TEIL1", str(ctx.exception))
        finally:
            del os.environ["ANTHROPIC_API_KEY"]


class StructuredAnswer(unittest.TestCase):
    def test_tool_answer_with_quotes_is_read(self):
        from unittest import mock
        from app.pipeline import llm
        import json as _json
        payload = {"bewertungen": [{"nr": 1, "haltung": "pro", "beleg": 'Sie sagten "nein".', "kurz": "x"}]}
        fake = {"stop_reason": "end_turn", "content": [{"type": "text", "text": _json.dumps(payload)}]}
        os.environ["ANTHROPIC_API_KEY"] = "sk-test"
        try:
            with mock.patch.object(llm, "post_json", return_value=fake) as call:
                out = llm.ask_json("s", "u", {"type": "object"})
            self.assertEqual(out["bewertungen"][0]["beleg"], 'Sie sagten "nein".')
            sent = call.call_args[0][1]
            self.assertEqual(sent["output_config"]["format"]["type"], "json_schema")
            self.assertFalse(sent["output_config"]["format"]["schema"]["additionalProperties"])
        finally:
            del os.environ["ANTHROPIC_API_KEY"]


class Breaker(unittest.TestCase):
    def test_failing_service_is_skipped(self):
        from app.pipeline import http
        import time as _t
        http._FAILURES["kaputt.example"] = http.BREAKER_LIMIT
        http._PAUSED_UNTIL["kaputt.example"] = _t.time() + 60
        with self.assertRaises(http.ServiceUnavailable):
            http.get_text("https://kaputt.example/x")
        http._FAILURES.clear()
        http._PAUSED_UNTIL.clear()


class PmcId(unittest.TestCase):
    def test_pmcid_is_read(self):
        xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>
        <Journal><JournalIssue><PubDate><Year>2020</Year></PubDate></JournalIssue><Title>J</Title></Journal>
        <ArticleTitle>T</ArticleTitle><Abstract><AbstractText>A.</AbstractText></Abstract></Article></MedlineCitation>
        <PubmedData><ArticleIdList><ArticleId IdType="doi">10.1/x</ArticleId><ArticleId IdType="pmc">PMC123</ArticleId>
        </ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>"""
        self.assertEqual(parse_pubmed_xml(xml)[0]["pmcid"], "PMC123")


class Jobs(unittest.TestCase):
    def wait(self, store, job_id):
        import time as _t
        for _ in range(100):
            job = store.get(job_id)
            if job["status"] != "laeuft":
                return job
            _t.sleep(0.02)
        self.fail("Auftrag wurde nicht fertig")

    def test_job_reports_steps_and_result(self):
        from app.jobs import JobStore
        store = JobStore()

        def work(progress, x):
            progress("Schritt 1")
            progress("Schritt 2")
            return {"x": x}

        job = self.wait(store, store.start(work, 5))
        self.assertEqual(job["status"], "fertig")
        self.assertEqual([s["text"] for s in job["schritte"]], ["Schritt 1", "Schritt 2"])
        self.assertEqual(job["ergebnis"], {"x": 5})

    def test_job_error_is_reported(self):
        from app.jobs import JobStore
        store = JobStore()

        def work(progress):
            raise RuntimeError("Im Video wurde kaum Sprache erkannt.")

        job = self.wait(store, store.start(work))
        self.assertEqual(job["status"], "fehler")
        self.assertIn("kaum Sprache", job["fehler"])

    def test_transcript_progress_with_several_claims(self):
        from unittest import mock
        import app.pipeline as P
        seen = []
        fake_claims = [{"claim": "A", "queries": ["a"], "art": "wissenschaftlich"},
                       {"claim": "B", "queries": ["b"], "art": "wissenschaftlich"}]

        def fake_check(claim, queries, progress):
            progress("Suche Studien")
            return {"behauptung": claim}

        with mock.patch.object(P, "extract_claims", return_value=fake_claims), \
             mock.patch.object(P, "check_claim", side_effect=fake_check):
            out = P.check_transcript("Ein Transkript mit zwei Aussagen.", seen.append)
        self.assertEqual(len(out["behauptungen"]), 2)
        self.assertIn("Aussage 2 von 2: Suche Studien", seen)
        self.assertEqual(seen[-1], "Fertig")


class Cache(unittest.TestCase):
    def test_roundtrip(self):
        cache.put("Kaffee stört den Schlaf", {"ok": 1, "vollstaendig": True})
        self.assertEqual(cache.get("Kaffee stört den Schlaf")["ok"], 1)

    def test_daily_limit_counter(self):
        self.assertEqual(cache.count_and_increment("geraet-1"), 1)
        self.assertEqual(cache.count_and_increment("geraet-1"), 2)


if __name__ == "__main__":
    unittest.main()
