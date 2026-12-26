import unittest
from types import SimpleNamespace as Record

from backend.inspector_handoff import connected_counts


class PresenceTests(unittest.TestCase):
    def setUp(self):
        spaces = [
            dict(id="one", layout={"a": {}, "b": {}}),
            dict(id="two", layout={"c": {}}),
            dict(id="web", url="about:blank"),
        ]
        self.state = Record(layout=Record(config=Record(workspaces=spaces)),
                            panes={k: Record(session_generation=2) for k in "abc"})
        self.snapshot = {("a", 2): frozenset({"x"}), ("b", 2): frozenset({"x", "y"}),
                         ("c", 2): frozenset()}

    def test_distinct_per_workspace_and_verified_zero(self):
        self.assertEqual(connected_counts(self.state, self.snapshot),
                         {"one": 2, "two": 0, "web": None})

    def test_no_source(self):
        self.assertEqual(connected_counts(self.state), dict(one=None, two=None, web=None))
        self.state.layout = None
        self.assertEqual(connected_counts(self.state), {})

    def test_partial_stale_or_invalid_is_unknown(self):
        for value in (None, False, frozenset({""}), "agent"):
            self.snapshot["b", 2] = value
            self.assertIsNone(connected_counts(self.state, self.snapshot)["one"])
        self.state.panes["c"].session_generation += 1
        self.assertIsNone(connected_counts(self.state, self.snapshot)["two"])
        del self.state.panes["c"]
        self.assertIsNone(connected_counts(self.state, self.snapshot)["two"])
