"""Run with: python3 -m unittest discover tests"""

import copy
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "dataflow-xray"
sys.path.insert(0, str(SKILL / "scripts"))
import xray  # noqa: E402

EXAMPLES = sorted(ROOT.glob("examples/*/*.xray.json"))
E = {"kind": "assumed", "why": "test"}


def documented():
    text = (SKILL / "references" / "format.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.*?)```", text, re.S)[1])


def outbox(*steps, result="none-found", breaks=None, **extra):
    """A small file with an app, an outbox, a relay and a table."""
    hops = [("app", "service"), ("outbox", "store"), ("relay", "service"), ("table", "sink")]
    view = {
        "headline": "h", "summary": "s", "result": result,
        "hops": {h: {"does": "d", "evidence": E, **({"flag": "breaks"} if h == breaks else {})} for h, _ in hops},
        "steps": [{"say": "x", "evidence": E, "do": do} for do in steps],
    }
    return {
        "title": "t", "hops": [{"id": h, "name": h, "kind": k} for h, k in hops],
        "events": [{"id": "1", "label": "one"}, {"id": "2", "label": "two"}],
        "assumptions": [{"text": "a"}], "lenses": {"loss": {"before": view}}, **extra,
    }


def write(event, **more):
    return {"do": "write", "event": event, "from": "app", "to": "outbox", **more}


def read(*events):
    return {"do": "read", "by": "relay", "at": "outbox", "gets": list(events)}


class Examples(unittest.TestCase):
    def test_every_example_is_valid(self):
        self.assertTrue(EXAMPLES)
        for path in EXAMPLES:
            with self.subTest(path.name):
                _, problems = xray.compile_file(json.loads(path.read_text(encoding="utf-8")), path.parent)
                self.assertEqual(problems, [])

    def test_published_pages_are_up_to_date(self):
        for path in EXAMPLES:
            with self.subTest(path.name), tempfile.TemporaryDirectory() as folder:
                page = Path(folder) / "page.html"
                self.assertEqual(xray.main(["build", str(path), "-o", str(page)]), 0)
                published = ROOT / "docs" / f"{path.parent.name}.html"
                self.assertTrue(page.read_bytes() == published.read_bytes(),
                                f"rebuild it: python3 skills/dataflow-xray/scripts/xray.py build {path.relative_to(ROOT)} -o {published.relative_to(ROOT)}")

    def test_the_documented_file_is_valid(self):
        self.assertEqual(xray.compile_file(documented(), ROOT)[1], [])

    def test_every_action_is_documented(self):
        table = (SKILL / "references" / "format.md").read_text(encoding="utf-8").split("## Actions")[1].split("## Recipes")[0]
        for verb in xray.VERBS:
            self.assertIn(f"`{verb}`", table)


class Refusals(unittest.TestCase):
    """Things that could not happen, or that a page must not say."""

    def refused(self, data, words, root=ROOT):
        _, problems = xray.compile_file(data, root)
        self.assertTrue(any(words in p for p in problems), f"expected {words!r} in {problems}")

    def test_reading_an_uncommitted_row(self):
        self.refused(outbox([write("1", open=True)], [read("1")]), "transaction is still open")

    def test_reading_behind_the_position(self):
        self.refused(outbox([write("1"), write("2")], [read("1", "2")],
                            [{"do": "position", "at": "outbox", "by": "relay", "after": "2"}], [read("1")]), "already past it")

    def test_working_while_down(self):
        self.refused(outbox([write("1")], [{"do": "crash", "at": "relay"}], [read("1")]), "is down")

    def test_moving_an_event_from_where_it_is_not(self):
        self.refused(outbox([write("1")], [{"do": "land", "event": "1", "from": "relay", "to": "table", "value": "v"}]), "no copy of event 1")

    def test_what_a_crash_loses_stays_lost(self):
        self.refused(outbox([write("1")], [read("1")], [{"do": "crash", "at": "relay"}], [{"do": "restart", "at": "relay"}],
                            [{"do": "land", "event": "1", "from": "relay", "to": "table", "value": "v"}]), "no copy of event 1")

    def test_a_loss_called_none_found(self):
        lost = [write("1")], [{"do": "missing", "event": "1", "at": "table"}]
        self.refused(outbox(*lost), "show a failure")
        self.assertEqual(xray.compile_file(outbox(*lost, result="fails", breaks="relay"), ROOT)[1], [])

    def test_a_position_that_steps_over_a_row_is_a_failure(self):
        steps = [write("1", open=True), write("2")], [read("2")], [{"do": "position", "at": "outbox", "by": "relay", "after": "2"}]
        self.refused(outbox(*steps), "show a failure")

    def test_a_failure_that_is_not_shown(self):
        self.refused(outbox([write("1")], result="fails", breaks="relay"), "show the failure")

    def test_overclaiming(self):
        for word in ("This is safe.", "Bulletproof now", "It cannot fail"):
            data = outbox([write("1")])
            data["lenses"]["loss"]["before"]["summary"] = word
            self.refused(data, "do not say")

    def test_claims_without_evidence(self):
        data = outbox([write("1")])
        del data["lenses"]["loss"]["before"]["steps"][0]["evidence"]
        self.refused(data, "needs evidence")

    def test_evidence_that_points_nowhere(self):
        for at, words in (("nope.py:1", "does not exist"), ("LICENSE:9999", "has no line"), ("LICENSE", "is not file:line")):
            data = outbox([write("1")])
            data["lenses"]["loss"]["before"]["steps"][0]["evidence"] = {"kind": "code", "at": at}
            self.refused(data, words)

    def test_tested_must_say_what_was_real(self):
        data = outbox([write("1")])
        data["lenses"]["loss"]["before"]["steps"][0]["evidence"] = {"kind": "tested", "command": "make test"}
        self.refused(data, '"scope"')

    def test_unknown_actions_and_fields(self):
        self.refused(outbox([{"do": "teleport"}]), "no action called")
        self.refused(outbox([write("1", speed=3)]), "unknown speed")

    def test_wrong_on_an_empty_read(self):
        data = outbox([write("1")], [{**read(), "wrong": "skips 1"}])
        self.refused(data, 'use "missing"')

    def test_limits(self):
        self.refused(outbox(*[[{"do": "state", "at": "relay", "text": "x"}]] * 11), "the chart holds 10")


class Pages(unittest.TestCase):
    def build(self, data):
        with tempfile.TemporaryDirectory() as folder:
            source, page = Path(folder) / "p.xray.json", Path(folder) / "p.html"
            source.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(xray.main(["build", str(source)]), 0)
            return page.read_text(encoding="utf-8")

    def test_a_stale_row_says_what_it_says(self):
        data = outbox([write("1")], [{"do": "missing", "event": "1", "at": "table", "text": "still says open"}], result="fails", breaks="relay")
        page, problems = xray.compile_file(data, ROOT)
        self.assertEqual(problems, [])
        self.assertEqual(page["lenses"]["loss"]["before"]["steps"][1]["cells"]["table"], [[{"missing": "1 still says open"}]])

    def test_text_cannot_close_the_script_tag(self):
        data = outbox([write("1")])
        data["title"] = data["lenses"]["loss"]["before"]["headline"] = "</script><script>alert(1)</script>"
        html = self.build(data)
        self.assertNotIn("<script>alert", html)

    def test_pages_load_nothing_from_the_network(self):
        html = self.build(documented())
        self.assertNotRegex(html, r"""(src=|url\(|@import\s*)["']?https?:""")

    def test_a_crash_that_loses_an_event_is_marked_where_it_happens(self):
        data = outbox([write("1")], [read("1")], [{"do": "crash", "at": "relay"}],
                      [{"do": "missing", "event": "1", "at": "table"}], result="fails", breaks="relay")
        page, problems = xray.compile_file(copy.deepcopy(data), ROOT)
        self.assertEqual(problems, [])
        copies = page["lenses"]["loss"]["before"]["copies"]
        self.assertEqual(copies[0]["end"], "crash")
        self.assertTrue(2 < copies[0]["wrong"] < 3)


if __name__ == "__main__":
    unittest.main()
