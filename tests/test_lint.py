import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from lint_slop import DEFAULT_RULES_PATH, lint_text, load_rules, main

TESTS_DIR = Path(__file__).parent


class TestAntiSlopLinter(unittest.TestCase):
    def setUp(self):
        self.rules = load_rules(DEFAULT_RULES_PATH)

    def test_detects_ai_slop(self):
        text = (TESTS_DIR / "sample_ai.md").read_text(encoding="utf-8")
        issues = lint_text(text, self.rules)
        rule_ids = {item["rule"] for item in issues}
        matches = {item["match"] for item in issues}
        self.assertGreaterEqual(len(issues), 10)
        self.assertIn("CLICHE_WORD", rule_ids)
        self.assertIn("闭环", matches)
        self.assertIn("AI_CONTRAST", rule_ids)
        self.assertIn("AI_PROGRESSIVE", rule_ids)
        self.assertIn("BOLD_LIST", rule_ids)
        self.assertIn("EM_DASH", rule_ids)

    def test_passes_human_writing(self):
        text = (TESTS_DIR / "sample_human.md").read_text(encoding="utf-8")
        issues = lint_text(text, self.rules)
        self.assertEqual(issues, [])

    def test_em_dash_ignores_single_chinese_dash(self):
        single_dash = "这次发布只做了一件事——修复登录超时。"
        self.assertEqual(lint_text(single_dash, self.rules), [])

        double_dash = "这次发布——虽然准备了三周——还是延期了两天。"
        issues = lint_text(double_dash, self.rules)
        self.assertEqual([item["rule"] for item in issues], ["EM_DASH"])

        triple_dash = "这里有异常破折号———需要删掉。"
        issues = lint_text(triple_dash, self.rules)
        self.assertEqual([item["rule"] for item in issues], ["EM_DASH"])

    def test_bold_list_streak_and_colon_variants(self):
        two_items = "- **响应更快**：平均延迟降低 20ms。\n- **内存更省**：峰值减少 120MB。\n"
        self.assertEqual(lint_text(two_items, self.rules), [])

        three_outside_colon = (
            "- **第一项**：说明一\n"
            "- **第二项**：说明二\n"
            "- **第三项**：说明三\n"
        )
        issues = lint_text(three_outside_colon, self.rules)
        self.assertEqual([item["rule"] for item in issues], ["BOLD_LIST"])

        reset_by_paragraph = (
            "- **第一项**：说明一\n"
            "- **第二项**：说明二\n"
            "\n"
            "这里插入一段普通正文用于打断连续列表。\n"
            "\n"
            "- **第三项**：说明三\n"
        )
        self.assertEqual(lint_text(reset_by_paragraph, self.rules), [])

    def test_invisible_char_and_bom_detection(self):
        zwsp_text = "正文里混入了一个零宽空格\u200b需要清理。"
        issues = lint_text(zwsp_text, self.rules)
        self.assertEqual([item["rule"] for item in issues], ["INVISIBLE_CHAR"])

        with tempfile.TemporaryDirectory() as tmpdir:
            bom_file = Path(tmpdir) / "bom.md"
            bom_file.write_bytes("\ufeff# 正常标题\n\n这里没有套话。\n".encode("utf-8"))
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = main(["--json", str(bom_file)])
            self.assertEqual(code, 1)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(payload["count"], 1)
            self.assertEqual(payload["issues"][0]["rule"], "INVISIBLE_CHAR")

    def test_skips_fenced_code_blocks_by_default(self):
        md = (
            "# 规则说明\n\n"
            "```markdown\n"
            "总而言之，这是一个赋能业务的示例。\n"
            "```\n\n"
            "正文部分保持自然表达。\n"
        )
        self.assertEqual(lint_text(md, self.rules), [])
        included = lint_text(md, self.rules, skip_code_blocks=False)
        self.assertGreaterEqual(len(included), 2)

    def test_cli_exit_codes_json_and_multi_file(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(main([str(TESTS_DIR / "sample_human.md")]), 0)
            self.assertEqual(main([str(TESTS_DIR / "sample_ai.md")]), 1)
            self.assertEqual(main(["--max-issues", "99", str(TESTS_DIR / "sample_ai.md")]), 0)
            self.assertEqual(main([str(TESTS_DIR / "not_exists.md")]), 2)

        json_out = io.StringIO()
        with contextlib.redirect_stdout(json_out):
            code = main(["--json", str(TESTS_DIR / "sample_human.md"), str(TESTS_DIR / "sample_ai.md")])
        self.assertEqual(code, 1)
        payload = json.loads(json_out.getvalue())
        self.assertEqual(len(payload["files"]), 2)
        self.assertEqual(payload["files"][0]["count"], 0)
        self.assertGreaterEqual(payload["total_count"], 10)


if __name__ == "__main__":
    unittest.main()
