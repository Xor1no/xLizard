import csv
import io
import unittest
import xml.etree.ElementTree as ET

from xlizard.analyzer import analyze_source
from xlizard.reporting.checkstyle import render_checkstyle
from xlizard.reporting.csv_report import csv_cell, render_csv
from xlizard.reporting.xml_report import render_xml
from xlizard.thresholds import build_thresholds, check_thresholds


class XmlReportTests(unittest.TestCase):
    def test_xml_is_well_formed_even_for_hostile_names(self):
        info = analyze_source("int foo<svg/onload=1>(int a) { return a; }\n", 'dir/<x>&"\'.cpp')
        text = render_xml([info], generated="2026-01-02T03:04:05")
        root = ET.fromstring(text.split("\n", 1)[1])
        self.assertEqual(root.tag, "xlizard_metrics")
        file_node = root.find("./files/file")
        self.assertEqual(file_node.get("path"), 'dir/<x>&"\'.cpp')
        self.assertNotIn("<!DOCTYPE", text)
        self.assertNotIn("<!ENTITY", text)
        self.assertEqual(file_node.findtext("./functions/function/nloc"), "1")
        self.assertEqual(file_node.findtext("./max_nloc"), "1")
        self.assertEqual(root.find("summary").get("functions"), "1")

    def test_xml_strips_invalid_control_characters(self):
        info = analyze_source("int f(void) { return 0; }\n", "bad\x00\x01name.c")
        root = ET.fromstring(render_xml([info]).split("\n", 1)[1])
        self.assertEqual(root.find("./files/file").get("path"), "badname.c")

    def test_empty_xml_has_summary_and_files(self):
        root = ET.fromstring(render_xml([]).split("\n", 1)[1])
        self.assertEqual(root.find("summary").get("files"), "0")
        self.assertEqual(len(root.findall("./files/file")), 0)


class CsvReportTests(unittest.TestCase):
    def test_csv_roundtrip_quotes_newlines_and_formulas(self):
        info = analyze_source("int f(void) { return 0; }\n", "=cmd|' /C calc'!A0.c")
        info.functions[0].long_name = 'name,with "quotes"\nand newline'
        text = render_csv([info])
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0][0], "file")
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1][0].startswith("'="))
        self.assertEqual(rows[1][2], 'name,with "quotes"\nand newline')
        self.assertEqual(csv_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(csv_cell(-1), -1)


class CheckstyleReportTests(unittest.TestCase):
    def test_only_real_violations_are_reported(self):
        info = analyze_source("int busy(int a, int b) { if (a) return 1; return 0; }\n", "src/x.c")
        clean = check_thresholds([info], build_thresholds(ccn=100, arguments=100))
        root = ET.fromstring(render_checkstyle(clean).split("\n", 1)[1])
        self.assertEqual(root.findall("./file/error"), [])
        violations = check_thresholds([info], build_thresholds(ccn=1, arguments=1))
        root = ET.fromstring(render_checkstyle(violations).split("\n", 1)[1])
        errors = root.findall("./file/error")
        self.assertEqual(len(errors), 2)
        self.assertTrue(all(e.get("severity") == "warning" for e in errors))
        self.assertEqual({e.get("source") for e in errors},
                         {"xlizard.cyclomatic_complexity", "xlizard.parameter_count"})
        self.assertEqual(errors[0].get("line"), "1")


if __name__ == "__main__":
    unittest.main()
