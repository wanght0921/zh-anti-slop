#!/usr/bin/env python3
"""
zh-anti-slop: 轻量级中文文本“去 AI 味”本地检测工具
用法: python lint_slop.py article.md [more.md ...]
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path

DEFAULT_RULES_PATH = Path(__file__).with_name("rules.json")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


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


def lint_text(text: str, rules: dict, *, skip_code_blocks: bool = True) -> list[dict]:
    issues: list[dict] = []
    lines = text.splitlines()
    streaks: dict[str, int] = {}
    in_fence = False
    fence_char = ""
    fence_len = 0

    for idx, line in enumerate(lines, start=1):
        if skip_code_blocks:
            fence_match = FENCE_RE.match(line)
            if fence_match:
                marker = fence_match.group(1)
                if not in_fence:
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    streaks.clear()
                    continue
                if marker[0] == fence_char and len(marker) >= fence_len and line.strip() == marker:
                    in_fence = False
                    fence_char = ""
                    fence_len = 0
                    streaks.clear()
                    continue
            if in_fence:
                continue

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
            match = pat["regex"].search(line)
            if not match:
                continue
            rule_id = pat["id"]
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
    parser.add_argument("files", nargs="+", type=Path, help="要检测的 .md 或 .txt 文件路径（可传入多个）")
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH, help="自定义 rules.json 路径")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    parser.add_argument("--max-issues", type=int, default=0, help="允许的最大问题总数（超出返回退出码 1）")
    parser.add_argument("--include-code", action="store_true", help="同时检查 Markdown 代码块内的文本")
    args = parser.parse_args(argv)

    if not args.rules.is_file():
        print(f"错误：找不到规则文件 {args.rules}", file=sys.stderr)
        return 2

    try:
        rules = load_rules(args.rules)
    except (OSError, json.JSONDecodeError, KeyError, re.error) as exc:
        print(f"错误：规则文件加载失败 {args.rules}: {exc}", file=sys.stderr)
        return 2

    results = []
    total_issues = 0

    for target in args.files:
        if not target.is_file():
            print(f"错误：找不到目标文件 {target}", file=sys.stderr)
            return 2
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"错误：无法按 UTF-8 读取文件 {target}: {exc}", file=sys.stderr)
            return 2

        issues = lint_text(content, rules, skip_code_blocks=not args.include_code)
        total_issues += len(issues)
        results.append({
            "file": str(target),
            "count": len(issues),
            "issues": issues,
        })

    if args.json:
        payload = results[0] if len(results) == 1 else {"total_count": total_issues, "files": results}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for res in results:
            issues = res["issues"]
            if not issues:
                print(f"[PASS] {res['file']}: 未检测到明显的 AI 写作痕迹。")
            else:
                print(f"[WARN] {res['file']}: 共发现 {len(issues)} 处疑似 AI 写作痕迹：\n")
                for item in issues:
                    print(f"  第 {item['line']} 行 [{item['rule']}] {item['message']}")

    return 1 if total_issues > args.max_issues else 0


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(errors="backslashreplace")
    sys.exit(main())
