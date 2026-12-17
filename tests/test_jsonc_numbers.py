from unittest import TestCase

from backend.jsonc import Document, LayoutConfigError


class NumberTests(TestCase):
    def test_numeric_errors_have_source_locations(self):
        for literal in ("1e999", "-1e999", "9" * 5000):
            with self.subTest(length=len(literal)):
                with self.assertRaises(LayoutConfigError) as failure:
                    Document("profile.jsonc", '{"x": ' + literal + '}')
                self.assertEqual((failure.exception.line, failure.exception.column), (1, 7))
        self.assertEqual(Document("profile.jsonc", "1e300").root.value, 1e300)
