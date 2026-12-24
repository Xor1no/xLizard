import re
import unittest
from html.parser import HTMLParser

from xlizard.analyzer import analyze_source
from xlizard.reporting.html import build_dashboard_data, render_html
from xlizard.thresholds import build_thresholds, check_thresholds


class _DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.scripts = []
        self.styles = []
        self._in_script = False
        self._script_attrs = {}
        self._script_buffer = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if tag == "script":
            self._in_script = True
            self._script_attrs = attrs
            self._script_buffer = []

    def handle_data(self, data):
        if self._in_script:
            self._script_buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._in_script:
            self.scripts.append((self._script_attrs, "".join(self._script_buffer)))
            self._in_script = False


def parse_document(text):
    parser = _DocumentParser()
    parser.feed(text)
    return parser


class HtmlSecurityTests(unittest.TestCase):
    def setUp(self):
        source = (
            "// XLIZARD_DISABLE\n"
            "int ignored(void) { if (1) return 2; return 0; }\n"
            "// XLIZARD_ENABLE\n"
            "int foo<svg/onload=document.body.dataset.xss=1>(int a) {\n"
            "    return a;\n"
            "}\n"
            "int normal(int x) { if (x) return 1; return 0; }\n"
        )
        self.info = analyze_source(source, "evil.c")
        self.thresholds = build_thresholds(ccn=1)
        self.html = render_html([self.info], self.thresholds, generated="2026-01-02 03:04")

    def test_function_name_with_svg_onload_is_escaped_and_never_executes(self):
        self.assertNotIn("<svg/onload", self.html)
        self.assertIn("&lt;svg/onload=document.body.dataset.xss=1&gt;", self.html)
        self.assertNotIn("data-xss=\"1\"", self.html)

    def test_csp_has_one_nonce_for_all_own_scripts_and_blocks_everything_else(self):
        metas = [attrs for tag, attrs in parse_document(self.html).tags
                 if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy"]
        self.assertEqual(len(metas), 1)
        csp = metas[0]["content"]
        self.assertIn("default-src 'none'", csp)
        self.assertIn("connect-src 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertNotIn("script-src 'unsafe-inline'", csp)
        nonce = re.search(r"script-src 'nonce-([^']+)'", csp).group(1)
        scripts = parse_document(self.html).scripts
        self.assertEqual(len(scripts), 2)
        self.assertTrue(all(attrs.get("nonce") == nonce for attrs, _ in scripts))
        self.assertIn(nonce, self.html)
        self.assertEqual(len(nonce), 24)

    def test_no_external_resources_or_inline_event_handlers(self):
        doc = parse_document(self.html)
        for tag, attrs in doc.tags:
            if tag in ("script", "img", "iframe", "object", "embed", "audio", "video", "source"):
                self.assertNotIn("src", attrs)
            if tag == "link":
                self.fail("report must not contain <link> resources")
            for name in attrs:
                self.assertFalse(name.lower().startswith("on"), f"inline handler {name}")
        self.assertNotIn("@import", self.html)
        self.assertNotRegex(self.html, r"url\(\s*['\"]?https?:")
        for forbidden in ("cdn.jsdelivr.net", "fonts.googleapis.com", "fonts.gstatic.com",
                          "chart.js", "chart.min.js"):
            self.assertNotIn(forbidden, self.html.lower())

    def test_hostile_filename_and_signature_cannot_break_json_or_markup(self):
        hostile = '</script><img src=x onerror=alert(1)>&\u2028"\''
        self.info.filename = hostile + ".c"
        self.info.functions[0].name = hostile
        self.info.functions[0].long_name = hostile + "(int a)"
        html = render_html([self.info], self.thresholds, generated=hostile)
        doc = parse_document(html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;/script&gt;", html)
        script_text = "\n".join(text for _, text in doc.scripts)
        self.assertNotIn("</script>", script_text)
        self.assertIn("\\u003c/script\\u003e", script_text)
        self.assertNotIn("\u2028", script_text)
        self.assertTrue(all(attrs.get("nonce") for attrs, _ in doc.scripts))

    def test_control_characters_in_names_do_not_break_document(self):
        self.info.filename = "bad\x00\x01\x1b[31m.c"
        html = render_html([self.info], self.thresholds)
        self.assertIn("<!DOCTYPE html>", html)
        self.assertNotIn("\x1b[31m", html)


class HtmlContentTests(unittest.TestCase):
    def setUp(self):
        self.files = [
            analyze_source(
                "namespace demo { int f(int x) { if (x && x > 1) { return 1; } return 0; } }\n",
                "src/demo.cpp"),
            analyze_source(
                "int simple(void) { int *p = 0; return p != 0; }\n",
                "lib/simple.c"),
        ]
        self.thresholds = build_thresholds(ccn=20)
        self.html = render_html(self.files, self.thresholds, generated="2026-01-02 03:04")

    def test_report_keeps_all_interactive_sections(self):
        for marker in (
            'id="dashboardTab"', 'id="filesTab"', 'id="advancedTab"',
            'id="complexityChart"', 'id="metricsChart"', 'id="commentsChart"',
            'id="depthPointersChart"', 'id="compositionChart"', 'id="searchInput"',
            'id="themeToggle"', 'id="scrollToTop"',
            'id="reportSearch"',
            "Top Complex Functions", "Directory Metrics", "Least Commented Files",
            "Most Commented Files", "src/demo.cpp", "lib/simple.c",
            "demo::f", "simple", "data-search=", "data-tooltip=",
        ):
            self.assertIn(marker, self.html)

    def test_no_old_template_dependencies_or_jinja_syntax(self):
        self.assertNotIn("{{", self.html)
        self.assertNotIn("{%", self.html)
        self.assertNotIn("jinja", self.html.lower())
        self.assertNotIn("@@" + "TITLE" + "@@", self.html)

    def test_game_is_not_embedded(self):
        self.assertNotIn("DuckGame", self.html)
        self.assertNotIn("duckGame", self.html)
        self.assertNotIn("duckGameContainer", self.html)

    def test_search_panel_is_hidden_on_dashboard_initially(self):
        self.assertIn('id="reportSearch" style="display:none"', self.html)
        self.assertIn("syncSearchVisibility", self.html)

    def test_dashboard_data_uses_given_thresholds_and_accurate_counts(self):
        data = build_dashboard_data(self.files, self.thresholds,
                                    check_thresholds(self.files, self.thresholds))
        self.assertEqual(data["total_files"], 2)
        self.assertEqual(data["total_functions"], 2)
        self.assertEqual(data["dashboard"]["thresholds"]["cyclomatic_complexity"], 20)
        self.assertEqual(data["dashboard"]["avg_metrics"]["complexity"], 2.0)
        code = data["dashboard"]["code_ratio"]
        self.assertEqual(code["code"] + code["comments"] + code["empty"], 2)
        self.assertIn("const XLIZARD_DATA = ", self.html)

    def test_custom_threshold_changes_dashboard(self):
        tight = build_thresholds(ccn=1)
        html = render_html(self.files, tight, generated="x")
        data_js = re.search(r"const XLIZARD_DATA = (\{.*?\});", html, re.S).group(1)
        import json
        data = json.loads(data_js)
        self.assertEqual(data["dashboard"]["thresholds"]["cyclomatic_complexity"], 1)
        self.assertEqual(data["dashboard"]["complexity_distribution"]["high"], 1)
        self.assertGreater(data["problem_files"], 0)

    def test_empty_project_still_renders(self):
        html = render_html([], self.thresholds, generated="x")
        self.assertIn("No C or C++ files were analyzed.", html)
        self.assertIn("const XLIZARD_DATA = ", html)
        doc = parse_document(html)
        self.assertTrue(all(attrs.get("nonce") for attrs, _ in doc.scripts))


if __name__ == "__main__":
    unittest.main()
