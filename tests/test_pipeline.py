"""Tests ohne Internet und ohne API-Schlüssel: python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["CACHE_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

from app.pipeline import cache  # noqa: E402
from app.pipeline.judge import quote_is_verbatim, sort_judgements, verdict  # noqa: E402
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

    def test_causal_claim_prefers_experiments(self):
        # Zucker-Fall: 2 Meta-Analysen von Beobachtungsstudien (indirekt: ADHS) vs. 1 Meta-Analyse von Experimenten
        obs = {"evidenzstufe": 6, "design": "beobachtend", "bezug": "indirekt"}
        exp = {"evidenzstufe": 6, "design": "experimentell", "bezug": "direkt"}
        v = verdict({"pro": [obs, obs], "contra": [exp], "unklar": [], "kausal": True})
        self.assertTrue(v.startswith("Studienlage spricht"), v)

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
        self.assertEqual(len(q), 4)

    def test_verdict(self):
        item = {"evidenzstufe": 4}
        self.assertTrue(verdict({"pro": [item, item], "contra": [], "unklar": []}).startswith("Studienlage stützt"))
        self.assertIn("dünne", verdict({"pro": [{"evidenzstufe": 1}], "contra": [], "unklar": []}))
        self.assertEqual(verdict({"pro": [item], "contra": [item], "unklar": []}), "Studienlage ist gemischt")
        self.assertEqual(verdict({"pro": [], "contra": [], "unklar": []}), "Keine belastbaren Studien gefunden")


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
        fake = {"content": [{"type": "tool_use", "name": "antwort",
                             "input": {"bewertungen": [{"nr": 1, "haltung": "pro", "beleg": 'Sie sagten "nein".', "kurz": "x"}]}}]}
        os.environ["ANTHROPIC_API_KEY"] = "sk-test"
        try:
            with mock.patch.object(llm, "post_json", return_value=fake) as call:
                out = llm.ask_json("s", "u", {"type": "object"})
            self.assertEqual(out["bewertungen"][0]["beleg"], 'Sie sagten "nein".')
            sent = call.call_args[0][1]
            self.assertEqual(sent["tool_choice"], {"type": "tool", "name": "antwort"})
        finally:
            del os.environ["ANTHROPIC_API_KEY"]


class Cache(unittest.TestCase):
    def test_roundtrip_and_word_order(self):
        cache.put("Kaffee stört den Schlaf", {"ok": 1})
        self.assertEqual(cache.get("den Schlaf stört Kaffee"), {"ok": 1})

    def test_daily_limit_counter(self):
        self.assertEqual(cache.count_and_increment("geraet-1"), 1)
        self.assertEqual(cache.count_and_increment("geraet-1"), 2)


if __name__ == "__main__":
    unittest.main()
