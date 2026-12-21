#!/usr/bin/env python3
"""
zh-anti-slop: 轻量级中文文本“去 AI 味”本地检测工具
用法: python lint_slop.py <file_or_dir|-> [...] [--fix] [--format text|json|github]
"""

from __future__ import annotations

import argparse
import fnmatch
import io
import json
import os
import re
import sys
from pathlib import Path

DEFAULT_RULES_PATH = Path(__file__).with_name("rules.json")
DEFAULT_CONFIG_NAME = ".zh-anti-slop.json"
SUPPORTED_EXTENSIONS = {".md", ".txt"}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}

BACKTICK_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,})[^`]*$")
TILDE_FENCE_OPEN_RE = re.compile(r"^\s*(~{3,}).*$")
FENCE_CLOSE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*$")
INVISIBLE_CHAR_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
TRAILING_WS_RE = re.compile(r"[ \t]+(?=\r?\n|$)")
DIRECTIVE_RE = re.compile(
    r"<!--\s*anti-slop:(ignore-next-line|ignore|disable|enable)(?:\s+([A-Za-z0-9_,\s-]+))?\s*-->",
    re.IGNORECASE,
)


def load_rules(rules_path: Path) -> dict:
    data = json.loads(rules_path.read_text(encoding="utf-8-sig"))
    compiled_patterns = []
    for item in data.get("patterns", []):
        compiled_patterns.append({
            "id": item["id"],
            "description": item["description"],
            "regex": re.compile(item["regex"]),
            "min_streak": int(item.get("min_streak", 1)),
        })
    return {
        "cliches": data.get("cliches", []),
        "allowlist": data.get("allowlist", []),
        "patterns": compiled_patterns,
    }


def load_config(config_path: Path | None) -> dict:
    target = config_path
    if target is None:
        candidate = Path.cwd() / DEFAULT_CONFIG_NAME
        if not candidate.is_file():
            return {}
        target = candidate
    elif not target.is_file():
        raise FileNotFoundError(f"找不到配置文件 {target}")
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"配置文件应为 JSON 对象：{target}")
    return data


def _is_excluded(path: Path, exclude_patterns: list[str]) -> bool:
    if not exclude_patterns:
        return False
    norm = path.as_posix()
    name = path.name
    return any(fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(name, pat) for pat in exclude_patterns)


def collect_target_files(
    paths: list[Path],
    exclude_patterns: list[str] | None = None,
) -> tuple[list[Path], list[Path]]:
    """收集待检测文件列表（支持目录递归扫描）及不存在的路径列表。"""
    collected: list[Path] = []
    missing: list[Path] = []
    seen: set[Path] = set()
    excludes = exclude_patterns or []

    for path in paths:
        if not path.exists():
            missing.append(path)
            continue

        if path.is_file():
            if _is_excluded(path, excludes):
                continue
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                collected.append(path)
            continue

        if path.is_dir():
            for root, dirnames, filenames in os.walk(path):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for filename in sorted(filenames):
                    candidate = Path(root) / filename
                    if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS:
                        continue
                    rel = candidate.relative_to(path)
                    if _is_excluded(rel, excludes) or _is_excluded(candidate, excludes):
                        continue
                    resolved = candidate.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        collected.append(candidate)

    return collected, missing


def fix_text(text: str) -> tuple[str, dict[str, int]]:
    """清理文本中的零宽隐形字符、UTF-8 BOM 和行尾多余空格，保留原有换行符。"""
    cleaned, invisible_removed = INVISIBLE_CHAR_RE.subn("", text)

    trailing_lines = 0
    trailing_chars = 0

    def _strip_trailing(match: re.Match[str]) -> str:
        nonlocal trailing_lines, trailing_chars
        trailing_lines += 1
        trailing_chars += len(match.group(0))
        return ""

    cleaned = TRAILING_WS_RE.sub(_strip_trailing, cleaned)
    stats = {
        "invisible_removed": invisible_removed,
        "trailing_whitespace_lines": trailing_lines,
        "trailing_whitespace_chars": trailing_chars,
    }
    return cleaned, stats


def parse_ignored_rules(raw_values: list[str] | None) -> set[str]:
    ignored: set[str] = set()
    if not raw_values:
        return ignored
    for entry in raw_values:
        for token in entry.split(","):
            rule_id = token.strip().upper()
            if rule_id:
                ignored.add(rule_id)
    return ignored


def _find_frontmatter_end(lines: list[str]) -> int:
    """若文档以标准 YAML Frontmatter（--- ... ---）开头，返回结束行索引（0-based）；否则返回 -1。"""
    if not lines or lines[0].strip() != "---":
        return -1
    for i in range(1, len(lines)):
        if lines[i].strip() in {"---", "..."}:
            return i
    return -1


def _escape_github_property(value: str) -> str:
    return (
        value.replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
        .replace(":", "%3A")
        .replace(",", "%2C")
    )


def _escape_github_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def format_github_annotation(file_label: str, item: dict) -> str:
    norm_file = _escape_github_property(file_label.replace("\\", "/"))
    title = _escape_github_property(item["rule"])
    message = _escape_github_data(item["message"])
    return f"::warning file={norm_file},line={item['line']},title={title}::{message}"


def parse_allow_words(raw_values: list[str] | None) -> set[str]:
    words: set[str] = set()
    if not raw_values:
        return words
    for entry in raw_values:
        for token in entry.split(","):
            cleaned = token.strip()
            if cleaned:
                words.add(cleaned)
    return words


def compute_density(text: str, issue_count: int) -> float:
    """计算每千非空白字符的问题密度。"""
    non_space = len(re.sub(r"\s+", "", text))
    if non_space == 0:
        return 0.0
    return round((issue_count / non_space) * 1000.0, 2)


def lint_text(
    text: str,
    rules: dict,
    *,
    skip_code_blocks: bool = True,
    skip_frontmatter: bool = True,
    ignore_rules: set[str] | None = None,
    allow_words: set[str] | None = None,
) -> list[dict]:
    issues: list[dict] = []
    lines = text.splitlines()
    streaks: dict[str, int] = {}
    ignored = {rule.strip().upper() for rule in ignore_rules if rule.strip()} if ignore_rules else set()
    allowed = {w.strip() for w in rules.get("allowlist", []) if str(w).strip()}
    if allow_words:
        allowed.update(w.strip() for w in allow_words if w.strip())

    frontmatter_end = _find_frontmatter_end(lines) if skip_frontmatter else -1

    in_fence = False
    fence_char = ""
    fence_len = 0

    block_disable_all = False
    block_disabled_rules: set[str] = set()
    pending_next_all = False
    pending_next_rules: set[str] = set()

    for zero_idx, line in enumerate(lines):
        idx = zero_idx + 1
        if zero_idx <= frontmatter_end:
            continue

        if skip_code_blocks:
            if not in_fence:
                open_match = BACKTICK_FENCE_OPEN_RE.match(line) or TILDE_FENCE_OPEN_RE.match(line)
                if open_match:
                    marker = open_match.group(1)
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    streaks.clear()
                    continue
            else:
                close_match = FENCE_CLOSE_RE.match(line)
                if close_match:
                    marker = close_match.group(1)
                    if marker[0] == fence_char and len(marker) >= fence_len:
                        in_fence = False
                        fence_char = ""
                        fence_len = 0
                        streaks.clear()
                continue

        line_ignore_all = pending_next_all
        line_ignored_rules = set(pending_next_rules)
        pending_next_all = False
        pending_next_rules.clear()

        directive_found = False
        for dmatch in DIRECTIVE_RE.finditer(line):
            directive_found = True
            action = dmatch.group(1).lower()
            raw_rules = dmatch.group(2)
            rule_set = parse_ignored_rules([raw_rules]) if raw_rules else set()

            if action == "ignore":
                if rule_set:
                    line_ignored_rules.update(rule_set)
                else:
                    line_ignore_all = True
            elif action == "ignore-next-line":
                if rule_set:
                    pending_next_rules.update(rule_set)
                else:
                    pending_next_all = True
            elif action == "disable":
                if rule_set:
                    block_disabled_rules.update(rule_set)
                else:
                    block_disable_all = True
                    streaks.clear()
            elif action == "enable":
                if rule_set:
                    block_disabled_rules.difference_update(rule_set)
                else:
                    block_disable_all = False
                    block_disabled_rules.clear()
                    streaks.clear()

        check_line = DIRECTIVE_RE.sub("", line) if directive_found else line
        if directive_found and not check_line.strip():
            continue

        def _is_suppressed(rule_id: str) -> bool:
            upper = rule_id.upper()
            return (
                upper in ignored
                or block_disable_all
                or upper in block_disabled_rules
                or line_ignore_all
                or upper in line_ignored_rules
            )

        if not _is_suppressed("CLICHE_WORD"):
            for phrase in rules["cliches"]:
                if phrase in allowed:
                    continue
                if phrase in check_line:
                    issues.append({
                        "line": idx,
                        "rule": "CLICHE_WORD",
                        "match": phrase,
                        "message": f"包含常见 AI 套话「{phrase}」，建议直接删除或换更具体的说法",
                    })

        matched_streak_rules: set[str] = set()
        for pat in rules["patterns"]:
            rule_id = pat["id"]
            if _is_suppressed(rule_id):
                continue
            match = pat["regex"].search(check_line)
            if not match:
                continue
            min_streak = pat["min_streak"]
            if min_streak > 1:
                matched_streak_rules.add(rule_id)
                streaks[rule_id] = streaks.get(rule_id, 0) + 1
                if streaks[rule_id] >= min_streak:
                    issues.append({
                        "line": idx,
                        "rule": rule_id,
                        "match": match.group(0).strip(),
                        "message": f"{pat['description']}（已连续 {streaks[rule_id]} 行）",
                    })
            else:
                issues.append({
                    "line": idx,
                    "rule": rule_id,
                    "match": match.group(0),
                    "message": pat["description"],
                })

        if check_line.strip():
            for rule_id in list(streaks.keys()):
                if rule_id not in matched_streak_rules:
                    streaks[rule_id] = 0

    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检测中文文本中的常见 AI 写作痕迹")
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="要检测的 .md/.txt 文件、目录路径，或使用 - 从标准输入读取",
    )
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH, help="自定义 rules.json 路径")
    parser.add_argument("--config", type=Path, default=None, help="项目配置文件路径（默认自动读取 .zh-anti-slop.json）")
    parser.add_argument(
        "--format",
        choices=["text", "json", "github"],
        default=None,
        help="输出格式：text（默认）、json 或 github（GitHub Actions 行内注解）",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果（等同于 --format json）")
    parser.add_argument("--max-issues", type=int, default=None, help="允许的最大问题总数（超出返回退出码 1，默认 0）")
    parser.add_argument("--include-code", action="store_true", help="同时检查 Markdown 围栏代码块内的文本")
    parser.add_argument(
        "--fix",
        action="store_true",
        help="安全清理零宽隐形字符、UTF-8 BOM 与行尾多余空格",
    )
    parser.add_argument(
        "--ignore-rule",
        action="append",
        default=[],
        metavar="RULE_ID",
        help="临时跳过指定规则 ID（可重复传入或以逗号分隔，如 CLICHE_WORD,EM_DASH）",
    )
    parser.add_argument(
        "--allow-word",
        action="append",
        default=[],
        metavar="WORD",
        help="将业务常用词加入白名单，避免误报（可重复传入或以逗号分隔）",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="目录扫描时跳过的通配符路径（可重复传入，如 CHANGELOG.md）",
    )
    args = parser.parse_args(argv)

    if args.json and args.format and args.format != "json":
        print("错误：--json 与 --format 选项冲突，请只指定其中一种输出格式", file=sys.stderr)
        return 2
    output_format = "json" if args.json else (args.format or "text")

    try:
        config = load_config(args.config)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"错误：配置文件加载失败：{exc}", file=sys.stderr)
        return 2

    max_issues = args.max_issues if args.max_issues is not None else int(config.get("max_issues", 0))
    cfg_ignore = [str(x) for x in (config.get("ignore_rules") or [])]
    cfg_allow = [str(x) for x in (config.get("allowlist") or [])]
    cfg_exclude = [str(x) for x in (config.get("exclude") or [])]

    if not args.rules.is_file():
        print(f"错误：找不到规则文件 {args.rules}", file=sys.stderr)
        return 2

    try:
        rules = load_rules(args.rules)
    except (OSError, json.JSONDecodeError, KeyError, re.error) as exc:
        print(f"错误：规则文件加载失败 {args.rules}: {exc}", file=sys.stderr)
        return 2

    has_stdin = any(str(p) == "-" for p in args.paths)
    if has_stdin and args.fix:
        print("错误：标准输入 (-) 不支持 --fix 原地修改", file=sys.stderr)
        return 2

    exclude_patterns = [*cfg_exclude, *args.exclude]
    fs_paths = [p for p in args.paths if str(p) != "-"]
    target_files, missing_paths = collect_target_files(fs_paths, exclude_patterns=exclude_patterns)
    if missing_paths:
        for missing in missing_paths:
            print(f"错误：找不到目标路径 {missing}", file=sys.stderr)
        return 2

    ignored_rules = parse_ignored_rules([*cfg_ignore, *args.ignore_rule])
    allow_words = parse_allow_words([*cfg_allow, *args.allow_word])
    single_item_mode = len(args.paths) == 1 and (has_stdin or args.paths[0].is_file())

    results = []
    total_issues = 0
    fix_summary = {
        "files_checked": len(target_files),
        "files_modified": 0,
        "invisible_removed": 0,
        "trailing_whitespace_lines": 0,
        "trailing_whitespace_chars": 0,
    }

    if has_stdin:
        stdin_content = sys.stdin.read()
        issues = lint_text(
            stdin_content,
            rules,
            skip_code_blocks=not args.include_code,
            ignore_rules=ignored_rules,
            allow_words=allow_words,
        )
        total_issues += len(issues)
        results.append({
            "file": "<stdin>",
            "count": len(issues),
            "density_per_1k": compute_density(stdin_content, len(issues)),
            "issues": issues,
        })

    for target in target_files:
        try:
            with target.open("r", encoding="utf-8", newline="") as fh:
                content = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            print(f"错误：无法按 UTF-8 读取文件 {target}: {exc}", file=sys.stderr)
            return 2

        file_fix_stats = None
        if args.fix:
            cleaned, file_fix_stats = fix_text(content)
            if cleaned != content:
                try:
                    with target.open("w", encoding="utf-8", newline="") as fh:
                        fh.write(cleaned)
                except OSError as exc:
                    print(f"错误：无法写入清理后的文件 {target}: {exc}", file=sys.stderr)
                    return 2
                content = cleaned
                fix_summary["files_modified"] += 1
                fix_summary["invisible_removed"] += file_fix_stats["invisible_removed"]
                fix_summary["trailing_whitespace_lines"] += file_fix_stats["trailing_whitespace_lines"]
                fix_summary["trailing_whitespace_chars"] += file_fix_stats["trailing_whitespace_chars"]

        issues = lint_text(
            content,
            rules,
            skip_code_blocks=not args.include_code,
            ignore_rules=ignored_rules,
            allow_words=allow_words,
        )
        total_issues += len(issues)
        entry: dict = {
            "file": str(target),
            "count": len(issues),
            "density_per_1k": compute_density(content, len(issues)),
            "issues": issues,
        }
        if args.fix and file_fix_stats is not None:
            entry["fixed"] = file_fix_stats
        results.append(entry)

    if output_format == "json":
        if single_item_mode and len(results) == 1:
            payload = dict(results[0])
            if args.fix:
                payload["fix_summary"] = fix_summary
        else:
            payload = {"total_count": total_issues, "files": results}
            if args.fix:
                payload["fix_summary"] = fix_summary
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif output_format == "github":
        for res in results:
            for item in res["issues"]:
                print(format_github_annotation(res["file"], item))
    else:
        if not results:
            print("[PASS] 未找到可检测的 .md 或 .txt 文件。")
        for res in results:
            if args.fix and res.get("fixed"):
                fstats = res["fixed"]
                if fstats["invisible_removed"] or fstats["trailing_whitespace_lines"]:
                    print(
                        f"[FIX] {res['file']}: 已清理 {fstats['invisible_removed']} 个隐形字符，"
                        f"移除 {fstats['trailing_whitespace_lines']} 行行尾多余空格"
                    )
            issues = res["issues"]
            if not issues:
                print(f"[PASS] {res['file']}: 未检测到明显的 AI 写作痕迹。")
            else:
                print(
                    f"[WARN] {res['file']}: 共发现 {len(issues)} 处疑似 AI 写作痕迹"
                    f"（密度 {res['density_per_1k']:g} / 千字）：\n"
                )
                for item in issues:
                    print(f"  第 {item['line']} 行 [{item['rule']}] {item['message']}")
        if args.fix:
            print(
                f"[FIX] 清理统计：共检查 {fix_summary['files_checked']} 个文件，"
                f"修改 {fix_summary['files_modified']} 个文件，"
                f"移除 {fix_summary['invisible_removed']} 个隐形字符，"
                f"清理 {fix_summary['trailing_whitespace_lines']} 行"
                f"（共 {fix_summary['trailing_whitespace_chars']} 个）行尾多余空格。"
            )

    return 1 if total_issues > max_issues else 0


def cli() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(errors="backslashreplace")
    sys.exit(main())


if __name__ == "__main__":
    cli()
