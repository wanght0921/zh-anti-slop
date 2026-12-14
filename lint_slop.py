#!/usr/bin/env python3
"""
zh-anti-slop: 轻量级中文文本“去 AI 味”本地检测工具
用法: python lint_slop.py <file_or_dir> [...] [--fix] [--ignore-rule RULE_ID]
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from pathlib import Path

DEFAULT_RULES_PATH = Path(__file__).with_name("rules.json")
SUPPORTED_EXTENSIONS = {".md", ".txt"}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}

BACKTICK_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,})[^`]*$")
TILDE_FENCE_OPEN_RE = re.compile(r"^\s*(~{3,}).*$")
FENCE_CLOSE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*$")
INVISIBLE_CHAR_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
TRAILING_WS_RE = re.compile(r"[ \t]+(?=\r?\n|$)")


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
        "patterns": compiled_patterns,
    }


def collect_target_files(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    """收集待检测文件列表（支持目录递归扫描）及不存在的路径列表。"""
    collected: list[Path] = []
    missing: list[Path] = []
    seen: set[Path] = set()

    for path in paths:
        if not path.exists():
            missing.append(path)
            continue

        if path.is_file():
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


def lint_text(
    text: str,
    rules: dict,
    *,
    skip_code_blocks: bool = True,
    ignore_rules: set[str] | None = None,
) -> list[dict]:
    issues: list[dict] = []
    lines = text.splitlines()
    streaks: dict[str, int] = {}
    ignored = {rule.strip().upper() for rule in ignore_rules if rule.strip()} if ignore_rules else set()

    in_fence = False
    fence_char = ""
    fence_len = 0

    for idx, line in enumerate(lines, start=1):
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

        if "CLICHE_WORD" not in ignored:
            for phrase in rules["cliches"]:
                if phrase in line:
                    issues.append({
                        "line": idx,
                        "rule": "CLICHE_WORD",
                        "match": phrase,
                        "message": f"包含常见 AI 套话「{phrase}」，建议直接删除或换更具体的说法",
                    })

        matched_streak_rules: set[str] = set()
        for pat in rules["patterns"]:
            rule_id = pat["id"]
            if rule_id.upper() in ignored:
                continue
            match = pat["regex"].search(line)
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

        if line.strip():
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
        help="要检测的 .md/.txt 文件或目录路径（目录将自动递归扫描）",
    )
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH, help="自定义 rules.json 路径")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    parser.add_argument("--max-issues", type=int, default=0, help="允许的最大问题总数（超出返回退出码 1）")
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
    args = parser.parse_args(argv)

    if not args.rules.is_file():
        print(f"错误：找不到规则文件 {args.rules}", file=sys.stderr)
        return 2

    try:
        rules = load_rules(args.rules)
    except (OSError, json.JSONDecodeError, KeyError, re.error) as exc:
        print(f"错误：规则文件加载失败 {args.rules}: {exc}", file=sys.stderr)
        return 2

    target_files, missing_paths = collect_target_files(args.paths)
    if missing_paths:
        for missing in missing_paths:
            print(f"错误：找不到目标路径 {missing}", file=sys.stderr)
        return 2

    ignored_rules = parse_ignored_rules(args.ignore_rule)
    single_file_mode = len(args.paths) == 1 and args.paths[0].is_file()

    results = []
    total_issues = 0
    fix_summary = {
        "files_checked": len(target_files),
        "files_modified": 0,
        "invisible_removed": 0,
        "trailing_whitespace_lines": 0,
        "trailing_whitespace_chars": 0,
    }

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
        )
        total_issues += len(issues)
        entry: dict = {
            "file": str(target),
            "count": len(issues),
            "issues": issues,
        }
        if args.fix and file_fix_stats is not None:
            entry["fixed"] = file_fix_stats
        results.append(entry)

    if args.json:
        if single_file_mode and len(results) == 1:
            payload = dict(results[0])
            if args.fix:
                payload["fix_summary"] = fix_summary
        else:
            payload = {"total_count": total_issues, "files": results}
            if args.fix:
                payload["fix_summary"] = fix_summary
        print(json.dumps(payload, ensure_ascii=False, indent=2))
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
                print(f"[WARN] {res['file']}: 共发现 {len(issues)} 处疑似 AI 写作痕迹：\n")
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

    return 1 if total_issues > args.max_issues else 0


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(errors="backslashreplace")
    sys.exit(main())
