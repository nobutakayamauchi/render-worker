"""Synthetic HIKARI events only. No GitHub client or renderer required."""
import io
import json
import unittest

from intake import LIMIT, classify

GOAL = "/goal ultimate loop"
URL = "https://api.github.com/repos/nobutakayamauchi/render-worker/issues/42"
INVALID = "INVALID_OR_UNSUPPORTED"


def fixture(comment=False):
    author = {"login": "demo", "type": "User", "id": 1}
    issue = {"number": 42, "state": "open", "url": URL, "user": author.copy(),
             "body": GOAL + "\nHIKARI preview"}
    data = {"repository": {"id": 1351060343, "full_name": "nobutakayamauchi/render-worker"},
            "action": "opened", "sender": author.copy(), "issue": issue}
    if comment:
        data["action"] = "created"
        data["comment"] = {"user": author.copy(), "id": 8, "issue_url": URL,
                           "body": GOAL + "\r\nHIKARI preview"}
    return data


def check(data, event="issues", number="42"):
    return classify(io.BytesIO(json.dumps(data).encode()), [event, number])


class HikariIntake(unittest.TestCase):
    def test_only_the_relevant_body_counts(self):
        self.assertEqual(check(fixture()), "REVIEW_ONLY")
        data = fixture(True)
        data["comment"]["body"] = "HIKARI"
        self.assertEqual(check(data, "issue_comment"), "NO_MATCH")
        data["issue"]["body"] = "HIKARI"
        data["comment"]["body"] = GOAL + "\r\nPrivate text must stay local."
        self.assertEqual(check(data, "issue_comment"), "REVIEW_ONLY")

    def test_marker_is_exact_and_requests_do_not_accumulate(self):
        data = fixture()
        for body in (" " + GOAL, GOAL + " ", "HIKARI\n" + GOAL, GOAL.upper(),
                     GOAL + " now", GOAL + "\rHIKARI", GOAL + "\u2028HIKARI"):
            data["issue"]["body"] = body
            self.assertEqual(check(data), "NO_MATCH")
        data["issue"]["body"] = GOAL
        self.assertEqual([check(data), check(data)], ["REVIEW_ONLY"] * 2)

    def test_repository_target_state_and_sender(self):
        for key, change in [
            ("repository", {"full_name": "demo/render-worker"}),
            ("repository", {"id": 99}), ("issue", {"state": "closed"}),
            ("issue", {"number": True}), ("issue", {"number": 42.0}),
            ("issue", {"number": 43}), ("issue", {"url": URL + "0"}),
            ("issue", {"pull_request": {}}), ("sender", {"id": 2}),
            ("sender", {"type": "Bot"}), ("sender", {"login": "other"}),
        ]:
            data = fixture()
            data[key].update(change)
            self.assertEqual(check(data), INVALID, (key, change))
        for number in ("", "0", "042", "43", "42\n", "+42"):
            self.assertEqual(check(fixture(), number=number), INVALID)
        self.assertEqual(check(fixture()), "REVIEW_ONLY")

    def test_unsupported_actions_and_mixed_sources(self):
        for action in ("edited", "reopened", "created", "closed"):
            self.assertEqual(check(dict(fixture(), action=action)), INVALID)
        self.assertEqual(check(fixture(), "workflow_dispatch"), INVALID)
        self.assertEqual(check(fixture(), "issue_comment"), INVALID)
        self.assertEqual(check(dict(fixture(True), action="opened")), INVALID)
        data = fixture(True)
        data["comment"]["issue_url"] = URL + "0"
        self.assertEqual(check(data, "issue_comment"), INVALID)
        self.assertEqual(check(fixture(True), "issue_comment"), "REVIEW_ONLY")

    def test_bounded_read_and_ambiguous_or_malformed_input(self):
        raw = json.dumps(fixture()).encode()
        for value in (b"", b"\xff", b"null", b"[" * 2000, raw + raw,
                      b'{"x": NaN,' + raw[1:], b'{"action":"closed",' + raw[1:],
                      raw.replace(b'"number":', b'"number":0,"number":')):
            self.assertEqual(classify(io.BytesIO(value), ["issues", "42"]), INVALID)
        exact = raw.ljust(LIMIT)
        stream = io.BytesIO(exact + b" " * 256)
        self.assertEqual(classify(stream, ["issues", "42"]), INVALID)
        self.assertEqual(stream.tell(), LIMIT + 1)
        self.assertEqual(classify(io.BytesIO(exact), ["issues", "42"]), "REVIEW_ONLY")

    def test_pause_remains_in_force(self):
        from hashlib import sha256
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / ".github/workflows/ultimate-loop-intake.yml"
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                         "d14ea8ee17cd03c72fda8687f2d35f298b5f10e97d44dc930bdcb4cf0123edfb")
