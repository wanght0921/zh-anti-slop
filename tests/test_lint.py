import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lint_slop import (
    DEFAULT_RULES_PATH,
    __version__,
    collect_target_files,
    compute_density,
    find_config_path,
    fix_text,
    format_github_annotation,
    format_markdown_report,
    lint_text,
    load_rules,
    main,
    mask_inline_code,
    parse_git_diff_added_lines,
    summarize_by_rule,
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
            self.assertIn(phrase, matches, f"未检测到 v0.2.0 词条: {phrase}")

    def test_detects_v030_patterns_and_cliches(self):
        cliches = [
            "深入探讨",
            "众所周知",
            "一言以蔽之",
            "提质增效",
            "组合拳",
            "底层逻辑",
            "深远影响",
            "扎实推进",
            "大放异彩",
        ]
        for phrase in cliches:
            issues = lint_text(f"测试句子包含{phrase}表达。", self.rules)
            matches = {item["match"] for item in issues}
            self.assertIn(phrase, matches, f"未检测到 v0.3.0 词条: {phrase}")

        contrast = lint_text("架构调整并非成本支出，而是长期投入。", self.rules)
        self.assertEqual([i["rule"] for i in contrast], ["AI_CONTRAST"])

        triple = lint_text("这套改造从数据库到中间件，再到前端缓存都做了梳理。", self.rules)
        self.assertEqual([i["rule"] for i in triple], ["AI_TRIPLE_PARALLEL"])

        normal_two_step = lint_text("上周把超时阈值从 5 秒调到了 2 秒。", self.rules)
        self.assertEqual(normal_two_step, [])

        rather_than = lint_text("与其说是一次改版，不如说是一次推倒重来。", self.rules)
        self.assertEqual([i["rule"] for i in rather_than], ["AI_RATHER_THAN"])

        filler = lint_text("这是一个非常好的问题！希望以上内容对你有所帮助。", self.rules)
        self.assertEqual([i["rule"] for i in filler], ["AI_CHATBOT_FILLER"])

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

    def test_skips_yaml_frontmatter(self):
        md_with_frontmatter = (
            "---\n"
            "title: 总而言之这是一个前端配置\n"
            "tags: [赋能, 闭环]\n"
            "---\n\n"
            "正文只交代具体迁移耗时和接口延迟。\n"
        )
        self.assertEqual(lint_text(md_with_frontmatter, self.rules), [])

        unclosed_hr = "---\n\n总而言之，这里没有闭合标记，不应吞掉正文。\n"
        issues = lint_text(unclosed_hr, self.rules)
        self.assertEqual([i["match"] for i in issues], ["总而言之"])

        bom_frontmatter = "\ufeff---\ntitle: test\n---\n\n正常正文。\n"
        bom_issues = lint_text(bom_frontmatter, self.rules)
        self.assertEqual([i["rule"] for i in bom_issues], ["INVISIBLE_CHAR"])

    def test_inline_suppression_directives(self):
        md = (
            "总而言之，这一行被整行忽略。 <!-- anti-slop:ignore -->\n"
            "总而言之，但只忽略套话不忽略双破折号——前段——后段。 <!-- anti-slop:ignore CLICHE_WORD -->\n"
            "<!-- anti-slop:ignore-next-line -->\n"
            "毫无疑问，这一行由上一行指令跳过。\n"
            "<!-- anti-slop:disable -->\n"
            "总而言之，这里处于 disable 区块内。\n"
            "<!-- anti-slop:enable -->\n"
            "由此可见，恢复检查后应该命中。\n"
        )
        issues = lint_text(md, self.rules)
        self.assertEqual([(i["line"], i["rule"]) for i in issues], [(2, "EM_DASH"), (8, "CLICHE_WORD")])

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

    def test_github_annotation_format_and_flag_conflict(self):
        annotation = format_github_annotation(
            r"docs\guide.md",
            {"line": 5, "rule": "CLICHE_WORD", "message": "包含常见 AI 套话「赋能」"},
        )
        self.assertEqual(
            annotation,
            "::warning file=docs/guide.md,line=5,title=CLICHE_WORD::包含常见 AI 套话「赋能」",
        )

        gh_out = io.StringIO()
        with contextlib.redirect_stdout(gh_out):
            code = main(["--format", "github", str(TESTS_DIR / "sample_ai.md")])
        self.assertEqual(code, 1)
        lines = gh_out.getvalue().strip().splitlines()
        self.assertGreaterEqual(len(lines), 10)
        self.assertTrue(all(line.startswith("::warning file=") for line in lines))

        err_out = io.StringIO()
        with contextlib.redirect_stderr(err_out):
            conflict_code = main(["--json", "--format", "github", str(TESTS_DIR / "sample_human.md")])
        self.assertEqual(conflict_code, 2)

    def test_v050_rules_and_in_today_era(self):
        cliches = [
            "总的来说",
            "简而言之",
            "毋庸讳言",
            "降本增效",
            "保驾护航",
            "行稳致远",
            "顶层设计",
            "举足轻重",
        ]
        for phrase in cliches:
            issues = lint_text(f"这段文字包含{phrase}作为测试。", self.rules)
            matches = {item["match"] for item in issues}
            self.assertIn(phrase, matches, f"未检测到 v0.5.0 词条: {phrase}")

        opener = lint_text("在当今大模型高速发展的时代下，研发效率被重新定义。", self.rules)
        self.assertEqual([i["rule"] for i in opener], ["AI_IN_TODAY_ERA"])

    def test_skips_inline_code_spans_and_keeps_invisible_check(self):
        line = "参数传入 `闭环` 或 ``总而言之`` 时跳过，但正文 毫无疑问 会被检出。"
        self.assertEqual(len(mask_inline_code(line)), len(line))
        issues = lint_text(line, self.rules)
        self.assertEqual([i["match"] for i in issues], ["毫无疑问"])

        included = lint_text(line, self.rules, skip_code_blocks=False)
        self.assertEqual({i["match"] for i in included}, {"闭环", "总而言之", "毫无疑问"})

        unmatched = "这里有一个孤立反引号 ` 总而言之 仍应检出。"
        self.assertEqual([i["match"] for i in lint_text(unmatched, self.rules)], ["总而言之"])

        invisible_in_code = "示例 `正常词\u200b` 里仍应检测游离零宽字符。"
        self.assertEqual([i["rule"] for i in lint_text(invisible_in_code, self.rules)], ["INVISIBLE_CHAR"])

    def test_preserves_emoji_zwj_and_cleans_word_joiner_soft_hyphen(self):
        emoji_text = "值班工程师 👨‍💻 与团队 🏳️‍🌈 昨天完成了回滚。\n"
        self.assertEqual(lint_text(emoji_text, self.rules), [])
        cleaned, stats = fix_text(emoji_text)
        self.assertEqual(cleaned, emoji_text)
        self.assertEqual(stats["invisible_removed"], 0)

        dirty_text = "工程师 👨‍💻\u200b 正文\u2060软连\u00ad字符\u200d测试。\n"
        self.assertEqual([i["rule"] for i in lint_text(dirty_text, self.rules)], ["INVISIBLE_CHAR"])
        cleaned_dirty, dirty_stats = fix_text(dirty_text)
        self.assertEqual(cleaned_dirty, "工程师 👨‍💻 正文软连字符测试。\n")
        self.assertEqual(dirty_stats["invisible_removed"], 4)

    def test_markdown_format_output_and_pipe_escape(self):
        clean_md = format_markdown_report([{"file": "a.md", "density_per_1k": 0.0, "issues": []}], 0)
        self.assertIn("未检测到明显的 AI 写作痕迹", clean_md)

        dirty_md = format_markdown_report(
            [{
                "file": r"docs\a.md",
                "density_per_1k": 12.5,
                "issues": [{"line": 3, "rule": "CLICHE_WORD", "message": "命中 A|B"}],
            }],
            1,
        )
        self.assertIn("| `docs/a.md` | 3 | `CLICHE_WORD` | 12.5 | 命中 A\\|B |", dirty_md)

        md_out = io.StringIO()
        with contextlib.redirect_stdout(md_out):
            code = main(["--format", "markdown", str(TESTS_DIR / "sample_ai.md")])
        self.assertEqual(code, 1)
        self.assertIn("| 文件 | 行号 | 规则 | 密度 (/千字) | 说明 |", md_out.getvalue())

    def test_git_diff_parser_and_incremental_cli(self):
        sample_diff = (
            "diff --git a/docs/复盘.md b/docs/复盘.md\n"
            "+++ b/docs/复盘.md\n"
            "@@ -1,2 +1,0 @@\n"
            "@@ -5 +4,2 @@\n"
            "@@ -10,0 +12 @@\n"
            "+++ /dev/null\n"
            "@@ -1 +1,3 @@\n"
        )
        parsed = parse_git_diff_added_lines(sample_diff)
        self.assertEqual(parsed, {"docs/复盘.md": {4, 5, 12}})

        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            doc = repo / "复盘.md"
            doc.write_text(
                "总而言之，这是历史遗留的第一行。\n"
                "- **旧条一**：内容一\n"
                "- **旧条二**：内容二\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True, env=env)

            # 只新增第 4 行加粗列表项，应触发连续第 3 行的 BOLD_LIST，而不重复报第 1 行历史套话
            doc.write_text(
                "总而言之，这是历史遗留的第一行。\n"
                "- **旧条一**：内容一\n"
                "- **旧条二**：内容二\n"
                "- **新增三**：内容三\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "复盘.md"], cwd=repo, check=True, capture_output=True)

            old_cwd = Path.cwd()
            try:
                os.chdir(repo)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = main(["--staged", "--format", "json"])
                self.assertEqual(code, 1)
                payload = json.loads(out.getvalue())
                self.assertEqual(payload["total_count"], 1)
                self.assertEqual(payload["files"][0]["file"], "复盘.md")
                self.assertEqual(payload["files"][0]["issues"][0]["line"], 4)
                self.assertEqual(payload["files"][0]["issues"][0]["rule"], "BOLD_LIST")

                subprocess.run(["git", "commit", "-m", "add third"], cwd=repo, check=True, capture_output=True, env=env)
                out_base = io.StringIO()
                with contextlib.redirect_stdout(out_base):
                    code_base = main(["--diff-base", "HEAD~1", "--format", "json"])
                self.assertEqual(code_base, 1)
                payload_base = json.loads(out_base.getvalue())
                self.assertEqual(payload_base["total_count"], 1)
                self.assertEqual(payload_base["files"][0]["issues"][0]["line"], 4)

                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(main(["--staged", "--diff-base", "HEAD~1"]), 2)
                    self.assertEqual(main(["--staged", "--fix"]), 2)
                    self.assertEqual(main(["--staged", "-"]), 2)
            finally:
                os.chdir(old_cwd)

    def test_stdin_input_and_fix_rejection(self):
        fake_stdin = io.StringIO("总而言之，这是一段来自管道的文本。\n")
        json_out = io.StringIO()
        with mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(json_out):
            code = main(["--format", "json", "-"])
        self.assertEqual(code, 1)
        payload = json.loads(json_out.getvalue())
        self.assertEqual(payload["file"], "<stdin>")
        self.assertEqual(payload["count"], 1)

        err_out = io.StringIO()
        with contextlib.redirect_stderr(err_out):
            code = main(["--fix", "-"])
        self.assertEqual(code, 2)

    def test_allow_word_exclude_config_and_density(self):
        text = "这里讲反馈闭环和具体数字，没有套话。"
        self.assertEqual(len(lint_text(text, self.rules)), 1)
        self.assertEqual(lint_text(text, self.rules, allow_words={"闭环"}), [])
        self.assertEqual(compute_density("一二三四五", 1), 200.0)
        self.assertEqual(compute_density("   \n\t", 0), 0.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "legacy").mkdir()
            kept = root / "guide.md"
            skipped = root / "legacy" / "old.md"
            cfg = root / ".zh-anti-slop.json"
            kept.write_text("这里讨论业务闭环。\n", encoding="utf-8")
            skipped.write_text("总而言之，旧文档跳过检查。\n", encoding="utf-8")
            cfg.write_text(
                json.dumps({"allowlist": ["闭环"], "exclude": ["legacy/*"], "max_issues": 0}, ensure_ascii=False),
                encoding="utf-8",
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--config", str(cfg), "--format", "json", str(root)])
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(len(payload["files"]), 1)
            self.assertEqual(payload["files"][0]["count"], 0)
            self.assertIn("density_per_1k", payload["files"][0])

            out2 = io.StringIO()
            with contextlib.redirect_stdout(out2):
                code2 = main(["--allow-word", "闭环", str(kept)])
            self.assertEqual(code2, 0)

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
        self.assertIn("CLICHE_WORD", payload["by_rule"])

    def test_v060_cliches_version_init_upward_config_and_summary(self):
        for phrase in ("重中之重", "如前所述", "久久为功", "脱颖而出", "焕然一新", "有目共睹"):
            issues = lint_text(f"这段测试包含{phrase}表达。", self.rules)
            self.assertIn(phrase, {i["match"] for i in issues}, f"未检测到 v0.6.0 词条: {phrase}")

        ver_out = io.StringIO()
        with contextlib.redirect_stdout(ver_out), self.assertRaises(SystemExit) as ctx:
            main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn(__version__, ver_out.getvalue())

        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir)
            (repo / ".git").mkdir()
            sub = repo / "docs" / "guides"
            sub.mkdir(parents=True)
            cfg = repo / ".zh-anti-slop.json"

            old_cwd = Path.cwd()
            try:
                os.chdir(repo)
                init_out = io.StringIO()
                with contextlib.redirect_stdout(init_out):
                    self.assertEqual(main(["--init"]), 0)
                self.assertTrue(cfg.is_file())
                err_out = io.StringIO()
                with contextlib.redirect_stderr(err_out):
                    self.assertEqual(main(["--init"]), 2)

                cfg.write_text(json.dumps({"allowlist": ["闭环"]}, ensure_ascii=False), encoding="utf-8")
                self.assertEqual(find_config_path(sub), cfg.resolve())
                note = sub / "note.md"
                note.write_text("这里保留业务闭环。\n", encoding="utf-8")
                os.chdir(sub)
                sub_out = io.StringIO()
                with contextlib.redirect_stdout(sub_out):
                    self.assertEqual(main([str(note)]), 0)
            finally:
                os.chdir(old_cwd)

        with tempfile.TemporaryDirectory() as outside_dir:
            outer = Path(outside_dir)
            (outer / ".zh-anti-slop.json").write_text("{}", encoding="utf-8")
            nested_repo = outer / "proj"
            (nested_repo / ".git").mkdir(parents=True)
            nested_sub = nested_repo / "sub"
            nested_sub.mkdir()
            self.assertIsNone(find_config_path(nested_sub))

        sum_out = io.StringIO()
        with contextlib.redirect_stdout(sum_out):
            code = main(["--summary", str(TESTS_DIR / "sample_ai.md")])
        self.assertEqual(code, 1)
        self.assertIn("[STATS] 命中分布：", sum_out.getvalue())

        counts = summarize_by_rule([{"issues": [{"rule": "EM_DASH"}, {"rule": "CLICHE_WORD"}, {"rule": "CLICHE_WORD"}]}])
        self.assertEqual(list(counts.items()), [("CLICHE_WORD", 2), ("EM_DASH", 1)])

    def test_v070_extra_rules_quiet_and_cliches(self):
        for phrase in ("简言之", "换言之", "不可小觑", "前所未有", "如火如荼"):
            issues = lint_text(f"这段测试包含{phrase}表达。", self.rules)
            self.assertIn(phrase, {i["match"] for i in issues}, f"未检测到 v0.7.0 词条: {phrase}")

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            extra = root / "team.json"
            extra.write_text(
                json.dumps({
                    "cliches": ["打造极速体验", "总而言之"],
                    "allowlist": ["闭环"],
                    "patterns": [{"id": "TEAM_TAG", "description": "禁止占位词", "regex": "TODO_PROSE"}],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            merged = load_rules(DEFAULT_RULES_PATH, extra_rules_paths=[extra])
            self.assertEqual(merged["cliches"].count("总而言之"), 1)
            self.assertIn("打造极速体验", merged["cliches"])
            self.assertIn("闭环", merged["allowlist"])

            doc_clean = root / "clean.md"
            doc_dirty = root / "dirty.md"
            doc_clean.write_text("这里保留业务闭环。\n", encoding="utf-8")
            doc_dirty.write_text("我们需要打造极速体验，还要清掉 TODO_PROSE。\n", encoding="utf-8")

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--extra-rules", str(extra), "--quiet", str(root)])
            self.assertEqual(code, 1)
            rendered = out.getvalue()
            self.assertNotIn("[PASS]", rendered)
            self.assertIn("打造极速体验", rendered)
            self.assertIn("[TEAM_TAG]", rendered)

            err_out = io.StringIO()
            with contextlib.redirect_stderr(err_out):
                self.assertEqual(main(["--extra-rules", str(root / "missing.json"), str(doc_clean)]), 2)


if __name__ == "__main__":
    unittest.main()
