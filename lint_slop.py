#!/usr/bin/env python3
"""
zh-anti-slop: 轻量级中文文本“去 AI 味”本地检测工具
用法: python lint_slop.py <file_or_dir|-> [...] [--staged|--diff-base REF] [--fix] [--format text|json|github|markdown]
"""

from __future__ import annotations

import argparse
import fnmatch
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

__version__ = "0.7.0"
DEFAULT_RULES_PATH = Path(__file__).with_name("rules.json")
DEFAULT_CONFIG_NAME = ".zh-anti-slop.json"
STARTER_CONFIG = {
    "max_issues": 0,
    "allowlist": [],
    "ignore_rules": [],
    "exclude": ["CHANGELOG.md", "node_modules/*"],
}
SUPPORTED_EXTENSIONS = {".md", ".txt"}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}

BACKTICK_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,})[^`]*$")
TILDE_FENCE_OPEN_RE = re.compile(r"^\s*(~{3,}).*$")
FENCE_CLOSE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*$")
INVISIBLE_CHAR_RE = re.compile(r"[\u200b\u200c\u200d\u2060\u00ad\ufeff]")
HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
TRAILING_WS_RE = re.compile(r"[ \t]+(?=\r?\n|$)")
DIRECTIVE_RE = re.compile(
    r"<!--\s*anti-slop:(ignore-next-line|ignore|disable|enable)(?:\s+([A-Za-z0-9_,\s-]+))?\s*-->",
    re.IGNORECASE,
)


def load_rules(rules_path: Path, extra_rules_paths: list[Path] | None = None) -> dict:
    def _read_rule_file(path: Path) -> dict:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError(f"规则文件应为 JSON 对象：{path}")
        return raw

    sources = [_read_rule_file(rules_path)]
    for extra in extra_rules_paths or []:
        sources.append(_read_rule_file(extra))

    cliches: list[str] = []
    seen_cliches: set[str] = set()
    allowlist: list[str] = []
    seen_allow: set[str] = set()
    patterns_by_id: dict[str, dict] = {}
    pattern_order: list[str] = []

    for data in sources:
        for phrase in data.get("cliches", []):
            if phrase not in seen_cliches:
                seen_cliches.add(phrase)
                cliches.append(phrase)
        for word in data.get("allowlist", []):
            if word not in seen_allow:
                seen_allow.add(word)
                allowlist.append(word)
        for item in data.get("patterns", []):
            pid = item["id"]
            compiled = {
                "id": pid,
                "description": item["description"],
                "regex": re.compile(item["regex"]),
                "min_streak": int(item.get("min_streak", 1)),
            }
            if pid not in patterns_by_id:
                pattern_order.append(pid)
            patterns_by_id[pid] = compiled

    return {
        "cliches": cliches,
        "allowlist": allowlist,
        "patterns": [patterns_by_id[pid] for pid in pattern_order],
    }


def find_config_path(start_dir: Path | None = None) -> Path | None:
    """从当前目录向上查找 .zh-anti-slop.json，遇到 .git 根目录后停止。"""
    current = (start_dir or Path.cwd()).resolve()
    for directory in (current, *current.parents):
        candidate = directory / DEFAULT_CONFIG_NAME
        if candidate.is_file():
            return candidate
        if (directory / ".git").exists():
            break
    return None


def load_config(config_path: Path | None, start_dir: Path | None = None) -> dict:
    target = config_path
    if target is None:
        target = find_config_path(start_dir)
        if target is None:
            return {}
    elif not target.is_file():
        raise FileNotFoundError(f"找不到配置文件 {target}")
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"配置文件应为 JSON 对象：{target}")
    return data


def summarize_by_rule(results: list[dict]) -> dict[str, int]:
    """统计所有检测结果中各规则 ID 的命中次数，按次数降序排列。"""
    counts: dict[str, int] = {}
    for res in results:
        for item in res["issues"]:
            rule_id = item["rule"]
            counts[rule_id] = counts.get(rule_id, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def init_config_file(target: Path) -> None:
    if target.exists():
        raise FileExistsError(f"配置文件已存在：{target}")
    target.write_text(
        json.dumps(STARTER_CONFIG, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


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


def _is_emoji_component(ch: str) -> bool:
    code = ord(ch)
    return (
        0x1F000 <= code <= 0x1FAFF
        or 0x2600 <= code <= 0x27BF
        or code in {0xFE0F, 0x20E3}
    )


def _is_emoji_zwj(text: str, index: int) -> bool:
    if text[index] != "\u200d":
        return False
    if index == 0 or index + 1 >= len(text):
        return False
    return _is_emoji_component(text[index - 1]) and _is_emoji_component(text[index + 1])


def mask_inline_code(line: str) -> str:
    """用等长空格遮罩单行内的 Markdown 行内代码（支持多反引号定界），保持索引与行号不变。"""
    if "`" not in line:
        return line
    chars = list(line)
    n = len(line)
    i = 0
    while i < n:
        if line[i] != "`":
            i += 1
            continue
        run_end = i
        while run_end < n and line[run_end] == "`":
            run_end += 1
        fence_len = run_end - i
        close = -1
        j = run_end
        while j < n:
            if line[j] == "`":
                c_end = j
                while c_end < n and line[c_end] == "`":
                    c_end += 1
                if c_end - j == fence_len:
                    close = c_end
                    break
                j = c_end
            else:
                j += 1
        if close != -1:
            for k in range(i, close):
                chars[k] = " "
            i = close
        else:
            i = run_end
    return "".join(chars)


def parse_git_diff_added_lines(diff_text: str) -> dict[str, set[int]]:
    """解析 git diff --unified=0 输出，返回每个文件路径新增或修改的 1-based 行号集合。"""
    added: dict[str, set[int]] = {}
    current_file: str | None = None
    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ "):
            target = raw_line[4:].strip()
            if target == "/dev/null":
                current_file = None
            elif target.startswith("b/"):
                current_file = target[2:]
            else:
                current_file = target
            continue
        if current_file is None or not raw_line.startswith("@@ "):
            continue
        match = HUNK_HEADER_RE.match(raw_line)
        if not match:
            continue
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        if count == 0:
            continue
        line_set = added.setdefault(current_file, set())
        line_set.update(range(start, start + count))
    return added


def collect_git_diff_targets(
    *,
    staged: bool,
    diff_base: str | None,
    scope_paths: list[Path],
    exclude_patterns: list[str],
) -> tuple[list[tuple[Path, str, set[int]]], Path]:
    """调用 git diff 获取变更的 .md/.txt 文件及其新增/修改行号。"""
    try:
        root_proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"无法执行 git 命令：{exc}") from exc
    if root_proc.returncode != 0:
        raise RuntimeError(root_proc.stderr.strip() or "当前目录不在 Git 仓库内")
    repo_root = Path(root_proc.stdout.strip())

    cmd = [
        "git",
        "-c",
        "core.quotepath=false",
        "diff",
        "--unified=0",
        "--diff-filter=ACMR",
        "--no-color",
    ]
    if staged:
        cmd.append("--cached")
    elif diff_base:
        cmd.append(diff_base)
    cmd.append("--")

    diff_proc = subprocess.run(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if diff_proc.returncode != 0:
        raise RuntimeError(diff_proc.stderr.strip() or "git diff 执行失败")

    added_map = parse_git_diff_added_lines(diff_proc.stdout)
    resolved_scopes = [p.resolve() for p in scope_paths]
    targets: list[tuple[Path, str, set[int]]] = []
    for rel_str in sorted(added_map.keys()):
        rel_path = Path(rel_str)
        if rel_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        if _is_excluded(rel_path, exclude_patterns):
            continue
        abs_path = (repo_root / rel_path).resolve()
        if not abs_path.is_file():
            continue
        if resolved_scopes:
            in_scope = any(
                abs_path == scope or scope in abs_path.parents
                for scope in resolved_scopes
            )
            if not in_scope:
                continue
        line_nums = added_map[rel_str]
        if not line_nums:
            continue
        targets.append((abs_path, rel_path.as_posix(), line_nums))
    return targets, repo_root


def fix_text(text: str) -> tuple[str, dict[str, int]]:
    """清理文本中的游离零宽隐形字符、UTF-8 BOM 和行尾多余空格，保留 emoji ZWJ 与原有换行符。"""
    invisible_removed = 0

    def _strip_invisible(match: re.Match[str]) -> str:
        nonlocal invisible_removed
        if _is_emoji_zwj(text, match.start()):
            return match.group(0)
        invisible_removed += 1
        return ""

    cleaned = INVISIBLE_CHAR_RE.sub(_strip_invisible, text)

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


def _escape_md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def format_markdown_report(results: list[dict], total_issues: int) -> str:
    if total_issues == 0:
        return (
            "### zh-anti-slop 检查结果\n\n"
            f"已检查 {len(results)} 个目标，未检测到明显的 AI 写作痕迹。"
        )
    by_rule = summarize_by_rule(results)
    breakdown = "、".join(f"`{rule}`: {count}" for rule, count in by_rule.items())
    lines = [
        "### zh-anti-slop 检查结果",
        "",
        f"已检查 {len(results)} 个目标，共发现 **{total_issues}** 处疑似 AI 写作痕迹。",
        f"命中分布：{breakdown}",
        "",
        "| 文件 | 行号 | 规则 | 密度 (/千字) | 说明 |",
        "| --- | ---: | --- | ---: | --- |",
    ]
    for res in results:
        file_cell = _escape_md_cell(res["file"].replace("\\", "/"))
        density_cell = f"{res['density_per_1k']:g}"
        for item in res["issues"]:
            msg_cell = _escape_md_cell(item["message"])
            lines.append(
                f"| `{file_cell}` | {item['line']} | `{item['rule']}` | {density_cell} | {msg_cell} |"
            )
    return "\n".join(lines)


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
        style_line = mask_inline_code(check_line) if skip_code_blocks else check_line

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
                if phrase in style_line:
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
            if rule_id == "INVISIBLE_CHAR":
                hit = next(
                    (
                        m
                        for m in pat["regex"].finditer(check_line)
                        if not _is_emoji_zwj(check_line, m.start())
                    ),
                    None,
                )
                if hit:
                    issues.append({
                        "line": idx,
                        "rule": rule_id,
                        "match": hit.group(0),
                        "message": pat["description"],
                    })
                continue
            match = pat["regex"].search(style_line)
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
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="要检测的 .md/.txt 文件、目录路径，或使用 - 从标准输入读取（使用 --staged/--diff-base/--init 时可省略）",
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="在当前目录生成初始 .zh-anti-slop.json 配置文件（若已存在则不覆盖）",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="在文本输出末尾补充按规则汇总的命中统计",
    )
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH, help="自定义 rules.json 路径（替换内置规则）")
    parser.add_argument(
        "--extra-rules",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help="在内置规则基础上叠加自定义规则文件（可重复传入，同 ID 正则将覆盖）",
    )
    parser.add_argument("--config", type=Path, default=None, help="项目配置文件路径（默认自动读取 .zh-anti-slop.json）")
    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="文本输出模式下隐藏 [PASS] 行，仅打印命中的文件或汇总信息",
    )
    parser.add_argument(
        "--format",
        choices=["text", "json", "github", "markdown"],
        default=None,
        help="输出格式：text（默认）、json、github 或 markdown",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果（等同于 --format json）")
    parser.add_argument("--max-issues", type=int, default=None, help="允许的最大问题总数（超出返回退出码 1，默认 0）")
    parser.add_argument("--include-code", action="store_true", help="同时检查 Markdown 围栏代码块与行内代码中的文本")
    parser.add_argument(
        "--staged",
        action="store_true",
        help="仅检查 Git 暂存区中新增或修改的行（仍基于全文计算连续规则）",
    )
    parser.add_argument(
        "--diff-base",
        type=str,
        default=None,
        metavar="REF",
        help="仅检查相对指定 Git 引用的新增或修改行（如 origin/main 或 HEAD~1）",
    )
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

    if args.init:
        target_cfg = args.config or (Path.cwd() / DEFAULT_CONFIG_NAME)
        try:
            init_config_file(target_cfg)
        except (OSError, FileExistsError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
        print(f"[INIT] 已生成配置文件：{target_cfg}")
        return 0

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
    for extra_path in args.extra_rules:
        if not extra_path.is_file():
            print(f"错误：找不到叠加规则文件 {extra_path}", file=sys.stderr)
            return 2

    try:
        rules = load_rules(args.rules, extra_rules_paths=args.extra_rules)
    except (OSError, json.JSONDecodeError, KeyError, ValueError, re.error) as exc:
        print(f"错误：规则文件加载失败 {args.rules}: {exc}", file=sys.stderr)
        return 2

    has_stdin = any(str(p) == "-" for p in args.paths)
    diff_mode = args.staged or (args.diff_base is not None)
    if args.staged and args.diff_base is not None:
        print("错误：--staged 与 --diff-base 不能同时使用", file=sys.stderr)
        return 2
    if not diff_mode and not args.paths:
        print("错误：请至少提供一个文件或目录路径，或使用 --staged / --diff-base", file=sys.stderr)
        return 2
    if has_stdin and args.fix:
        print("错误：标准输入 (-) 不支持 --fix 原地修改", file=sys.stderr)
        return 2
    if diff_mode and has_stdin:
        print("错误：--staged / --diff-base 不能与标准输入 (-) 同时使用", file=sys.stderr)
        return 2
    if diff_mode and args.fix:
        print("错误：--staged / --diff-base 暂不支持与 --fix 同时使用", file=sys.stderr)
        return 2

    exclude_patterns = [*cfg_exclude, *args.exclude]
    fs_paths = [p for p in args.paths if str(p) != "-"]
    diff_targets: list[tuple[Path, str, set[int]]] = []
    if diff_mode:
        try:
            diff_targets, _ = collect_git_diff_targets(
                staged=args.staged,
                diff_base=args.diff_base,
                scope_paths=fs_paths,
                exclude_patterns=exclude_patterns,
            )
        except RuntimeError as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
        target_files = [item[0] for item in diff_targets]
        missing_paths = []
    else:
        target_files, missing_paths = collect_target_files(fs_paths, exclude_patterns=exclude_patterns)
        if missing_paths:
            for missing in missing_paths:
                print(f"错误：找不到目标路径 {missing}", file=sys.stderr)
            return 2

    ignored_rules = parse_ignored_rules([*cfg_ignore, *args.ignore_rule])
    allow_words = parse_allow_words([*cfg_allow, *args.allow_word])
    single_item_mode = (not diff_mode) and len(args.paths) == 1 and (has_stdin or args.paths[0].is_file())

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

    file_entries: list[tuple[Path, str, set[int] | None]]
    if diff_mode:
        file_entries = [(abs_p, label, lines) for abs_p, label, lines in diff_targets]
    else:
        file_entries = [(target, str(target), None) for target in target_files]

    for target, display_label, allowed_lines in file_entries:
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
        if allowed_lines is not None:
            issues = [item for item in issues if item["line"] in allowed_lines]
        total_issues += len(issues)
        entry: dict = {
            "file": display_label,
            "count": len(issues),
            "density_per_1k": compute_density(content, len(issues)),
            "issues": issues,
        }
        if args.fix and file_fix_stats is not None:
            entry["fixed"] = file_fix_stats
        results.append(entry)

    by_rule = summarize_by_rule(results)

    if output_format == "json":
        if single_item_mode and len(results) == 1:
            payload = dict(results[0])
            payload["by_rule"] = by_rule
            if args.fix:
                payload["fix_summary"] = fix_summary
        else:
            payload = {"total_count": total_issues, "by_rule": by_rule, "files": results}
            if args.fix:
                payload["fix_summary"] = fix_summary
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif output_format == "github":
        for res in results:
            for item in res["issues"]:
                print(format_github_annotation(res["file"], item))
    elif output_format == "markdown":
        print(format_markdown_report(results, total_issues))
    else:
        if not results and not args.quiet:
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
                if not args.quiet:
                    print(f"[PASS] {res['file']}: 未检测到明显的 AI 写作痕迹。")
            else:
                print(
                    f"[WARN] {res['file']}: 共发现 {len(issues)} 处疑似 AI 写作痕迹"
                    f"（密度 {res['density_per_1k']:g} / 千字）：\n"
                )
                for item in issues:
                    print(f"  第 {item['line']} 行 [{item['rule']}] {item['message']}")
        if total_issues > 0 and (args.summary or len(results) > 1):
            breakdown = "，".join(f"{rule}={count}" for rule, count in by_rule.items())
            print(f"[STATS] 命中分布：{breakdown}")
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
