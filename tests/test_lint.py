import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from lint_slop import (
    DEFAULT_RULES_PATH,
    collect_target_files,
    fix_text,
    lint_text,
    load_rules,
    main,
)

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

    def test_detects_expanded_v020_cliches(self):
        samples = [
            "不难发现",
            "由此可见",
            "值得一提的是",
            "深度赋能",
            "重塑格局",
            "开启新篇章",
            "不可或缺",
            "相辅相成",
            "质的飞跃",
            "协同增效",
        ]
        for phrase in samples:
            issues = lint_text(f"这段话包含{phrase}作为测试。", self.rules)
            matches = {item["match"] for item in issues}
            self.assertIn(phrase, matches, f"未检测到新增词条: {phrase}")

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

    def test_skips_fenced_code_blocks_and_handles_inline_triple_backticks(self):
        md = (
            "# 规则说明\n\n"
            "```python\n"
            "# 总而言之，这是一条赋能注释\n"
            "print('由此可见')\n"
            "```\n\n"
            "~~~markdown\n"
            "毫无疑问，这里也应该跳过。\n"
            "~~~\n\n"
            "正文提到 ```inline``` 后不会误开启代码块。\n"
            "总而言之，这一行正文应该被检出。\n"
        )
        issues = lint_text(md, self.rules)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["match"], "总而言之")

        included = lint_text(md, self.rules, skip_code_blocks=False)
        self.assertGreaterEqual(len(included), 4)

    def test_recursive_directory_scanning_and_skipped_dirs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "docs" / "sub").mkdir(parents=True)
            (root / ".git").mkdir()
            (root / "node_modules" / "pkg").mkdir(parents=True)
            (root / "__pycache__").mkdir()

            clean_md = root / "docs" / "clean.md"
            dirty_txt = root / "docs" / "sub" / "notes.txt"
            ignored_py = root / "docs" / "script.py"
            git_md = root / ".git" / "COMMIT.md"
            nm_md = root / "node_modules" / "pkg" / "README.md"
            cache_txt = root / "__pycache__" / "cache.txt"

            clean_md.write_text("上周三完成了服务迁移。\n", encoding="utf-8")
            dirty_txt.write_text("不难发现，这里有套话。\n", encoding="utf-8")
            ignored_py.write_text("# 总而言之，Python 源码不应被目录扫描检查\n", encoding="utf-8")
            git_md.write_text("总而言之，.git 目录应被跳过。\n", encoding="utf-8")
            nm_md.write_text("总而言之，node_modules 目录应被跳过。\n", encoding="utf-8")
            cache_txt.write_text("总而言之，__pycache__ 目录应被跳过。\n", encoding="utf-8")

            targets, missing = collect_target_files([root])
            self.assertEqual(missing, [])
            self.assertEqual(targets, [clean_md, dirty_txt])

            json_out = io.StringIO()
            with contextlib.redirect_stdout(json_out):
                code = main(["--json", str(root)])
            self.assertEqual(code, 1)
            payload = json.loads(json_out.getvalue())
            self.assertEqual(len(payload["files"]), 2)
            self.assertEqual(payload["total_count"], 1)
            self.assertEqual(payload["files"][1]["issues"][0]["match"], "不难发现")

        with tempfile.TemporaryDirectory() as empty_dir:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([empty_dir])
            self.assertEqual(code, 0)

    def test_fix_cleans_invisible_chars_and_trailing_whitespace(self):
        raw = "\ufeff第一行带零宽\u200b和空格   \r\n第二行带制表符\u200d\t \r\n第三行正常\r\n"
        cleaned, stats = fix_text(raw)
        self.assertEqual(cleaned, "第一行带零宽和空格\r\n第二行带制表符\r\n第三行正常\r\n")
        self.assertEqual(stats["invisible_removed"], 3)
        self.assertEqual(stats["trailing_whitespace_lines"], 2)
        self.assertEqual(stats["trailing_whitespace_chars"], 5)

        with tempfile.TemporaryDirectory() as tmpdir:
            dirty = Path(tmpdir) / "dirty.md"
            clean = Path(tmpdir) / "clean.md"
            dirty.write_bytes("\ufeff# 复盘   \n正文含零宽\u200b\u200c字符 \t\n".encode("utf-8"))
            clean.write_bytes("# 干净文档\n没有多余空格。\n".encode("utf-8"))

            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = main(["--fix", "--json", tmpdir])
            self.assertEqual(code, 0)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(payload["total_count"], 0)
            self.assertEqual(payload["fix_summary"]["files_checked"], 2)
            self.assertEqual(payload["fix_summary"]["files_modified"], 1)
            self.assertEqual(payload["fix_summary"]["invisible_removed"], 3)
            self.assertEqual(payload["fix_summary"]["trailing_whitespace_lines"], 2)
            self.assertEqual(dirty.read_bytes(), "# 复盘\n正文含零宽字符\n".encode("utf-8"))
            self.assertEqual(clean.read_bytes(), "# 干净文档\n没有多余空格。\n".encode("utf-8"))

    def test_ignore_rule_option(self):
        text = "总而言之，这套方案——从底层到前台——改动很大。"
        all_rules = {item["rule"] for item in lint_text(text, self.rules)}
        self.assertEqual(all_rules, {"CLICHE_WORD", "EM_DASH"})

        only_em_dash = lint_text(text, self.rules, ignore_rules={"CLICHE_WORD"})
        self.assertEqual([item["rule"] for item in only_em_dash], ["EM_DASH"])

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = main([
                "--ignore-rule",
                "cliche_word,ai_contrast",
                "--ignore-rule",
                "AI_PROGRESSIVE",
                "--ignore-rule",
                "BOLD_LIST,EM_DASH",
                str(TESTS_DIR / "sample_ai.md"),
            ])
        self.assertEqual(code, 0)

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
