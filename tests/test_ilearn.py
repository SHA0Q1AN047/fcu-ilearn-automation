import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ilearn.py"
spec = importlib.util.spec_from_file_location("ilearn", SCRIPT)
ilearn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ilearn)


class FakeBrowser:
    def __init__(self):
        self.new_topic = False
        self.grade = ""
        self.fail = False
        self.roster_page = 0

    def roster(self):
        cid = self.roster_page + 100
        return {"url": ilearn.ROSTER_URL, "title": "My courses",
                "links": [[f"Example {cid}", ilearn.course_url(cid)]], "previous": self.roster_page > 0,
                "next": self.roster_page == 0, "paginationKnown": True,
                "filter": "inprogress", "searched": False}

    def roster_step(self, selector, old):
        self.roster_page += 1 if selector == ilearn.NEXT else -1
        return self.roster()

    def page(self, url, expression, ready):
        if url == ilearn.ROSTER_URL:
            # Simulate a browser which initially opens the last page.
            self.roster_page = 1
            return self.roster()
        if url == ilearn.course_url(101):
            if self.fail:
                raise ilearn.BrowserError("test unavailable")
            return {"title": "Example 101", "activities": [], "materials": [], "restrictions": []}
        if url == ilearn.course_url(100):
            return {"title": "Example 100", "activities": [
                {"title": "Announcements", "url": ilearn.forum_url(10)},
                {"title": "Quiz", "url": ilearn.BASE + "/mod/quiz/view.php?id=20"},
            ], "materials": [{"title": "Lecture", "url": ilearn.BASE + "/mod/resource/view.php?id=30"}], "restrictions": []}
        if url == ilearn.forum_url(10):
            return {"title": "Announcements", "notes": "Showing 1 of 2 discussions",
                    "links": [self.topic(40)], "pagination": [url + "&page=1"]}
        if url == ilearn.forum_url(10) + "&page=1":
            links = [self.topic(41)]
            if self.new_topic:
                links.append(self.topic(42))
            return {"title": "Announcements", "notes": "Showing 1 of 2 discussions",
                    "links": links, "pagination": [ilearn.forum_url(10)]}
        if url == ilearn.index_url(100, "quiz"):
            return {"tables": [[{"cells": ["Section", "Name", "Deadline", "Grade"], "links": []},
                                {"cells": ["", "Quiz", "Tomorrow", self.grade], "links": []}]]}
        raise AssertionError(url)

    @staticmethod
    def topic(number):
        return {"title": f"Topic {number}", "url": f"{ilearn.BASE}/mod/forum/discuss.php?d={number}", "row": ""}


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.browser = FakeBrowser()
        self.addCleanup(self.temp.cleanup)

    def test_first_run_can_commit_and_next_run_is_quiet(self):
        first = ilearn.audit(self.browser, self.root)
        self.assertTrue(first["initial_baseline"])
        self.assertEqual(first["errors"], [])
        self.assertEqual(len(first["courses"]), 2)
        self.assertEqual(len(first["changes"][0]["topics"]), 2)
        ilearn.commit_audit(self.root, Path(first["snapshot"]))
        second = ilearn.audit(self.browser, self.root)
        self.assertFalse(second["initial_baseline"])
        self.assertEqual(second["changes"], [])
        self.assertEqual(second["errors"], [])

    def test_new_forum_topic_and_changed_grade(self):
        first = ilearn.audit(self.browser, self.root)
        ilearn.commit_audit(self.root, Path(first["snapshot"]))
        self.browser.new_topic = True
        self.browser.grade = "100/100"
        second = ilearn.audit(self.browser, self.root)
        changes = second["changes"][0]
        self.assertEqual([row["title"] for row in changes["topics"]], ["Topic 42"])
        self.assertEqual(changes["indexes"][0]["cells"][-1], "100/100")
        ilearn.commit_audit(self.root, Path(second["snapshot"]))
        with self.assertRaises(ValueError):
            ilearn.commit_audit(self.root, Path(first["snapshot"]))

    def test_incomplete_scan_cannot_replace_baseline(self):
        first = ilearn.audit(self.browser, self.root)
        ilearn.commit_audit(self.root, Path(first["snapshot"]))
        self.browser.fail = True
        second = ilearn.audit(self.browser, self.root)
        self.assertTrue(second["errors"])
        with self.assertRaises(ValueError):
            ilearn.commit_audit(self.root, Path(second["snapshot"]))
        state = ilearn.read_json(self.root / "state.json")
        self.assertEqual(state["last_snapshot"], Path(first["snapshot"]).name)

    def test_reading_ledger_is_course_specific_and_deduplicated(self):
        ilearn.reading_record(self.root, 100, 30, "Chapter 1", [1, 5])
        ilearn.reading_record(self.root, 100, 30, "Chapter 1", [1, 5])
        ilearn.reading_record(self.root, 101, 31, "Chapter 2", [2, 6])
        ledger = ilearn.read_json(self.root / "reading.json")
        self.assertEqual(len(ledger["100"]), 1)
        self.assertEqual(len(ledger["101"]), 1)
        with self.assertRaises(ValueError):
            ilearn.reading_record(self.root, 101, 31, "Bad", [6, 2])

    def test_disallows_non_read_urls(self):
        for url in ("https://example.org/course/view.php?id=100",
                    ilearn.BASE + "/mod/quiz/startattempt.php?id=20",
                    ilearn.BASE + "/mod/quiz/view.php?id=20&sesskey=example"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                ilearn.require_read_url(url)


if __name__ == "__main__":
    unittest.main()
