"""DocGuard tests (unittest, stdlib only).

Run:  python -m unittest discover -s tests -v
"""
import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from docguard.cli import main
from docguard.engine import (
    DocGuardError,
    check_file,
    check_text,
    extract_text,
    load_packs,
    render_json,
    render_markdown,
)

ROOT = Path(__file__).resolve().parent.parent


def rule_ids(text, packs=("general", "industry-example")):
    _, rules = load_packs(list(packs))
    return {f.rule_id for f in check_text(text, rules).findings}


class TestRulePacks(unittest.TestCase):
    def test_builtin_packs_load_and_ids_unique(self):
        names, rules = load_packs(["general", "industry-example"])
        self.assertEqual(names, ["general", "industry-example"])
        self.assertGreaterEqual(len(rules), 40)
        self.assertEqual(len({r.id for r in rules}), len(rules))

    def test_each_pack_alone(self):
        self.assertTrue(all(r.id.startswith("GEN-") for r in load_packs(["general"])[1]))
        self.assertTrue(all(r.id.startswith("EX-") for r in load_packs(["industry-example"])[1]))

    def test_unknown_pack_raises(self):
        with self.assertRaises(DocGuardError):
            load_packs(["nope"])

    def test_custom_pack_by_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "mine.json"
            pack.write_text(json.dumps({
                "pack": "mine", "version": "0.1",
                "rules": [{"id": "MY-001", "title": "禁用词", "severity": "low",
                           "category": "自定义", "pattern": "随便",
                           "message": "m", "suggestion": "s"}],
            }, ensure_ascii=False), encoding="utf-8")
            names, rules = load_packs([str(pack)])
            self.assertEqual(names, ["mine"])
            self.assertEqual(rule_ids("这事随便吧", packs=(str(pack),)), {"MY-001"})
            self.assertEqual(len(rules), 1)

    def test_bad_regex_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "bad.json"
            pack.write_text(json.dumps({
                "pack": "bad",
                "rules": [{"id": "B-1", "title": "t", "severity": "low",
                           "pattern": "([", "message": "m", "suggestion": "s"}],
            }), encoding="utf-8")
            with self.assertRaises(DocGuardError):
                load_packs([str(pack)])


class TestIndustryRedLines(unittest.TestCase):
    def test_model_a_manual_value_12_is_critical(self):
        self.assertIn("EX-001", rule_ids("型号A 抗折强度达 12 MPa。"))
        self.assertIn("EX-001", rule_ids("抗折 12.0 MPa（型号A）。"))

    def test_model_a_measured_measured_clean(self):
        ids = rule_ids("型号A 抗折强度以检测报告实测为准：9.9 MPa，报告编号见附件。")
        self.assertNotIn("EX-001", ids)
        self.assertNotIn("EX-002", ids)

    def test_model_a_without_measured_value_warns(self):
        self.assertIn("EX-002", rule_ids("型号A 板材性能优良。"))

    def test_model_b_stopped(self):
        self.assertIn("EX-003", rule_ids("推荐使用 型号B 型号。"))
        self.assertNotIn("EX-003", rule_ids("型号B 无报告，已停用，不得宣称。"))

    def test_xx_cert_expired(self):
        self.assertIn("EX-004", rule_ids("产品已通过XX认证。"))
        self.assertNotIn("EX-004", rule_ids("XX认证已过期，不再宣称。"))

    def test_model_c_no_dedicated_report(self):
        self.assertIn("EX-005", rule_ids("型号C 型号检测报告齐全。"))
        self.assertNotIn("EX-005", rule_ids("型号C 无专属报告，不得冒充其他型号报告。"))

    def test_price_and_delivery_promises(self):
        ids = rule_ids("保证价格不涨价，保证3天内到货，可以先发货后付款。")
        self.assertTrue({"EX-009", "EX-010", "EX-011"} <= ids)

    def test_wechat_is_not_performance(self):
        self.assertIn("EX-012", rule_ids("微信群公告显示本月业绩 500 万。"))

    def test_competitor_named_and_desensitize(self):
        self.assertIn("EX-014", rule_ids("与竞品甲相比我司更优。"))

    def test_decorative_panel_maker_not_demand_customer(self):
        self.assertIn("EX-016", rule_ids("冰火板生产企业列为高优先级需求客户。"))
        self.assertNotIn("EX-016", rule_ids("冰火板经销商为需求客户，优先级最高。"))


class TestGeneralRules(unittest.TestCase):
    def test_absolute_and_guarantee(self):
        ids = rule_ids("行业第一，质量100%零缺陷，保证通过验收。")
        self.assertTrue({"GEN-001", "GEN-002", "GEN-003"} <= ids)

    def test_sensitive_info(self):
        ids = rule_ids("电话13800000000，身份证11010119900101001X，密码：abc123")
        self.assertTrue({"GEN-011", "GEN-012", "GEN-015"} <= ids)

    def test_absence_quote_validity(self):
        self.assertIn("GEN-010", rule_ids("本报价单价 88 元。"))
        self.assertNotIn("GEN-010", rule_ids("本报价有效期至2027年1月31日，单价88元。"))

    def test_placeholder(self):
        self.assertIn("GEN-016", rule_ids("交期 TODO 待补充。"))


class TestExamplesAndFormats(unittest.TestCase):
    def test_bad_sample_hits_many_good_sample_clean(self):
        _, rules = load_packs(["general", "industry-example"])
        bad = check_file(ROOT / "examples" / "bad_sample.md", rules)
        good = check_file(ROOT / "examples" / "good_sample.md", rules)
        self.assertGreaterEqual(len(bad.findings), 25)
        self.assertEqual(bad.max_severity, "critical")
        self.assertEqual(good.findings, [])

    def test_json_and_markdown_render(self):
        _, rules = load_packs(["general"])
        report = check_text("行业第一", rules, source="x.md", packs=["general"])
        data = json.loads(render_json(report))
        self.assertEqual(data["total"], len(report.findings))
        self.assertIn("GEN-001", render_markdown(report))

    def test_docx_extraction(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/'
            'wordprocessingml/2006/main"><w:body>'
            "<w:p><w:r><w:t>型号A 抗折 12 MPa</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>第二段</w:t></w:r></w:p>"
            "</w:body></w:document>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.docx"
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("word/document.xml", xml)
            self.assertIn("型号A 抗折 12 MPa", extract_text(path))
            _, rules = load_packs(["industry-example"])
            ids = {f.rule_id for f in check_file(path, rules).findings}
            self.assertIn("EX-001", ids)

    def test_unsupported_and_missing_file(self):
        with self.assertRaises(DocGuardError):
            extract_text(ROOT / "nope.md")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.pdf"
            path.write_bytes(b"%PDF")
            with self.assertRaises(DocGuardError):
                extract_text(path)


class TestCLI(unittest.TestCase):
    def run_cli(self, argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = main(argv)
        finally:
            sys.stdin = old_stdin
        return code, out.getvalue(), err.getvalue()

    def test_check_bad_exit_1_good_exit_0(self):
        code, out, _ = self.run_cli(["check", str(ROOT / "examples" / "bad_sample.md")])
        self.assertEqual(code, 1)
        self.assertIn("EX-001", out)
        code, out, _ = self.run_cli(["check", str(ROOT / "examples" / "good_sample.md")])
        self.assertEqual(code, 0)
        self.assertIn("未命中", out)

    def test_fail_on_never_and_critical(self):
        bad = str(ROOT / "examples" / "bad_sample.md")
        self.assertEqual(self.run_cli(["check", bad, "--fail-on", "never"])[0], 0)
        self.assertEqual(self.run_cli(["check", bad, "--fail-on", "critical"])[0], 1)

    def test_stdin_and_json_format(self):
        code, out, _ = self.run_cli(
            ["check", "-", "--rules", "industry-example", "--format", "json"],
            stdin="推荐 型号B 型号。")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["findings"][0]["rule_id"], "EX-003")

    def test_list_rules_and_missing_file_exit_2(self):
        code, out, _ = self.run_cli(["list-rules"])
        self.assertEqual(code, 0)
        self.assertIn("EX-001", out)
        code, _, err = self.run_cli(["check", "/nonexistent/x.md"])
        self.assertEqual(code, 2)
        self.assertIn("错误", err)

    def test_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "report.md"
            code, _, _ = self.run_cli([
                "check", str(ROOT / "examples" / "bad_sample.md"),
                "--format", "md", "-o", str(out_path)])
            self.assertEqual(code, 1)
            self.assertIn("EX-001", out_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
