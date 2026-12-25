"""The public site is built from code only; nothing personal may reach it."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))

import build
import i18n
import report_html
from strings import GUIDE, PRIVACY, SITE


class SiteTests(unittest.TestCase):
    def test_every_language_has_every_string(self):
        self.assertEqual(set(SITE), {code for code, _ in i18n.LANGS})
        for lang, table in SITE.items():
            self.assertEqual(set(table), set(SITE["en"]), lang)
            for key, text in table.items():
                self.assertEqual("{n}" in text, "{n}" in SITE["en"][key], (lang, key))
        self.assertEqual(len(PRIVACY["en"][1]), len(PRIVACY["tr"][1]))

    def test_guide_versions_match_and_use_the_buttons_real_names(self):
        en, tr = GUIDE["en"], GUIDE["tr"]
        self.assertEqual([len(steps) for _, steps in en[2]], [len(steps) for _, steps in tr[2]])
        for lang in GUIDE:
            page, ui = build.guide(lang, "", "/a.css"), i18n.table()[lang]
            self.assertNotIn("**", page)
            for label in (SITE[lang]["up"], ui["recent"], ui["reciprocity"]):
                self.assertIn(f">{label}</b>", page)

    def test_dashboards_never_read_local_data(self):
        with mock.patch.object(report_html, "collect_data", side_effect=AssertionError("read local data")):
            app, demo = (build.dashboard(m, "", "/a.css", ["/a.js"]) for m in ("app", "demo"))
        self.assertIn('"targets": {}', app)
        self.assertIn("sample.account", demo)

    def test_pages_cannot_reach_the_network(self):
        pages = [build.landing("tr", "", "/a.css"), build.privacy("en", "", "/a.css"), build.dashboard("app", "", "/a.css", [])]
        for page in pages:
            self.assertIn("connect-src 'none'", page)
            for host in ("cdn.tailwindcss.com", "googleapis.com", "gstatic.com"):
                self.assertNotIn(host, page)

    def test_build_without_an_address_is_not_indexed(self):
        self.assertIn('content="noindex"', build.landing("en", "", "/a.css"))
        live = build.landing("en", "https://example.com", "/a.css")
        self.assertNotIn("noindex", live)
        self.assertIn('hreflang="tr" href="https://example.com/tr/"', live)
        self.assertNotIn("{{", live)


if __name__ == "__main__":
    unittest.main()
