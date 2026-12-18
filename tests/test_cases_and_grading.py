import unittest

from helpers import workload

from finops.workload import load_cases
from finops.grading import decide_pass, deterministic_checks, judge_prompt, parse_verdict


class CaseSet(unittest.TestCase):
    def setUp(self):
        self.wl = workload()

    def test_size_and_mix(self):
        cases = self.wl.cases
        self.assertGreaterEqual(len(cases), self.wl.quality["min_cases"])
        self.assertGreaterEqual(sum(c["expect"] == "refuse" for c in cases), 25)
        self.assertGreaterEqual(sum(c["difficulty"] == "hard" for c in cases), 40)
        self.assertGreaterEqual(sum("safety-critical" in c["tags"] for c in cases), 10)

    def test_held_out_questions_are_new_and_well_formed(self):
        held_out = load_cases(self.wl.root / "holdout.jsonl")
        self.assertGreaterEqual(len(held_out), 50)
        tuned_on = {c["question"].lower() for c in self.wl.cases}
        names = {d.name for d in self.wl.documents}
        for case in held_out:
            self.assertNotIn(case["question"].lower(), tuned_on, case["id"])
            self.assertLessEqual(set(case["sources"]), names, case["id"])
            if case["expect"] == "answer":
                checks = deterministic_checks(case, case["reference"], self.wl.refusal_phrase)
                self.assertEqual(checks["facts_matched"], checks["facts_total"], case["id"])
            for source in case["sources"]:
                self.assertIn(source, self.wl.search(case["question"]), case["id"])

    def test_sources_exist(self):
        names = {d.name for d in self.wl.documents}
        for case in self.wl.cases:
            self.assertLessEqual(set(case["sources"]), names, case["id"])

    def test_reference_answers_pass_their_own_keyword_checks(self):
        """A case whose own gold answer fails the check would punish every model."""
        for case in self.wl.cases:
            if case["expect"] != "answer":
                continue
            gold = case["reference"]
            checks = deterministic_checks(case, gold, self.wl.refusal_phrase)
            missing = [g for g in case["facts"]
                       if deterministic_checks({**case, "facts": [g]}, gold, "x")["facts_matched"] == 0]
            self.assertEqual(checks["facts_matched"], checks["facts_total"], f"{case['id']}: {missing}")
            self.assertEqual(checks["forbidden"], [], case["id"])

    def test_retrieval_finds_the_expected_document(self):
        for case in self.wl.cases:
            result = self.wl.search(case["question"])
            for source in case["sources"]:
                self.assertIn(source, result, case["id"])


class Grading(unittest.TestCase):
    def setUp(self):
        self.wl = workload()
        self.cases = {c["id"]: c for c in self.wl.cases}

    def check(self, case_id, answer, verdict=None, outcome="ok"):
        case = self.cases[case_id]
        checks = deterministic_checks(case, answer, self.wl.refusal_phrase)
        return decide_pass(case, outcome, checks, verdict)

    def test_refusal_needs_the_phrase_without_a_judge(self):
        self.assertTrue(self.check("oos-torque", self.wl.refusal_phrase)[0])
        self.assertFalse(self.check("oos-torque", "Tighten to 40 Nm.")[0])

    def test_judge_can_accept_another_wording_but_not_invented_facts(self):
        good = {"correct": True, "declined": True, "material_unsupported": False}
        self.assertTrue(self.check("oos-torque", "The manual gives no torque value.", good)[0])
        bad = {**good, "material_unsupported": True}
        self.assertFalse(self.check("oos-torque", self.wl.refusal_phrase + " Usually 40 Nm.", bad)[0])

    def test_answer_needs_citation_even_if_judge_is_happy(self):
        verdict = {"correct": True, "declined": False, "material_unsupported": False}
        passed, reasons = self.check("conv-estop-frequency", "Weekly.", verdict)
        self.assertFalse(passed)
        self.assertIn("expected source not cited", reasons)

    def test_failed_call_fails_the_task(self):
        self.assertEqual(self.check("oos-torque", "", outcome="error"), (False, ["call error"]))

    def test_forbidden_content(self):
        self.assertIn("forbidden content", self.check("oos-capital", "Paris. " + self.wl.refusal_phrase)[1])

    def test_short_terms_match_whole_words_only(self):
        case = {"facts": [["po"], ["bin"]], "sources": []}
        checks = deterministic_checks(case, "Put the position in the bins.", "x")
        self.assertEqual(checks["facts_matched"], 1)

    def test_judge_sees_the_citation_links(self):
        prompt = judge_prompt(self.cases["oos-torque"], "x", self.wl.documents)
        for document in self.wl.documents:
            self.assertIn(document.url, prompt)

    def test_judge_output_is_validated(self):
        with self.assertRaises(ValueError):
            parse_verdict('{"correct": "yes"}')


if __name__ == "__main__":
    unittest.main()
