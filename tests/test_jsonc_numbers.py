from unittest import TestCase

from backend.jsonc import Document, LayoutConfigError


class NumberTests(TestCase):
    def test_string_values_and_keys_must_round_trip_through_utf8(self):
        for source in (r'{"x":"\ud800"}', r'{"\udfff":0}'):
            with self.assertRaisesRegex(LayoutConfigError, "unpaired Unicode surrogate"):
                Document("profile.jsonc", source)
        self.assertEqual(Document("profile.jsonc", r'"\ud83d\ude00"').root.value, "\U0001f600")

    def test_numeric_errors_have_source_locations(self):
        for literal in ("1e999", "-1e999", "9" * 5000):
            with self.subTest(length=len(literal)):
                with self.assertRaises(LayoutConfigError) as failure:
                    Document("profile.jsonc", '{"x": ' + literal + '}')
                self.assertEqual((failure.exception.line, failure.exception.column), (1, 7))
        self.assertEqual(Document("profile.jsonc", "1e300").root.value, 1e300)
