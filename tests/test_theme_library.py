import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.theme_packs import theme_router


class ThemeLibrary(TestCase):
    def test_shared_library(self):
        with TemporaryDirectory() as temp:
            suite = Path(temp)
            data = suite / "TermGrid/data"
            data.mkdir(parents=True)
            (suite / "aiChat").mkdir()
            builtins = suite / "themes/pre-installed"
            builtins.mkdir(parents=True)
            (builtins / "Day.css").write_text("original")
            app = FastAPI()
            app.include_router(theme_router(lambda: data))
            client = TestClient(app)
            base = "/api/theme-packs"
            day = base + "/file?name=Day.css"
            self.assertEqual(client.get(base).json(), ["Day.css"])
            self.assertEqual(client.get(day).json(), "original")
            client.put(day, content="edited")
            self.assertEqual(client.get(day).json(), "edited")
            client.delete(day)
            self.assertEqual(client.get(day).json(), "original")
            client.put(base + "/file?name=Other.css", content="other")
            (data / "theme-names.json").write_text(json.dumps({
                "Day.css": "Other.css", "Other.css": "Day.css"
            }))
            self.assertEqual(client.get(day).json(), "other")
            self.assertEqual(client.get(base).json(), ["Day.css", "Other.css"])
            self.assertEqual(client.get(base + "/file?name=../Day.css").status_code, 400)
