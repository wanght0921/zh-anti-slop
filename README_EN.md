# zh-anti-slop

[![Lint & Test](https://github.com/wanght0921/zh-anti-slop/actions/workflows/lint.yml/badge.svg)](https://github.com/wanght0921/zh-anti-slop/actions/workflows/lint.yml)
[![Release](https://img.shields.io/github/v/release/wanght0921/zh-anti-slop)](https://github.com/wanght0921/zh-anti-slop/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](pyproject.toml)

[简体中文](README.md) | English

A lightweight, zero-dependency ruleset, Agent Skill, and local CLI linter for detecting and reducing AI-generated writing patterns ("AI slop") in Chinese text. Runtime requires only the Python 3.8+ standard library.

The repository ships three components:

- [AGENTS.md](AGENTS.md): a drop-in style guide to constrain LLM output at generation time.
- [SKILL.md](SKILL.md): a standard Agent Skill workflow for Claude Code, Cursor, Codex, and Antigravity.
- [lint_slop.py](lint_slop.py) + [rules.json](rules.json): a configurable local/CI linter with directory scanning, stdin piping, inline ignore comments, safe invisible-character cleanup, `pre-commit` hooks, and GitHub Actions annotations.

## Quick Start

### 1. Use as LLM Instructions or an Agent Skill

- Copy [AGENTS.md](AGENTS.md) into your repository root (or load it in Cursor, Claude Code, Codex, GitHub Copilot, or Antigravity).
- Load [SKILL.md](SKILL.md) into your agent skills directory to run guided Chinese de-slop edits followed by automated verification via `lint_slop.py`.

### 2. Run Directly or Install via `pip`

Run directly with zero setup:

```bash
python lint_slop.py tests/sample_ai.md
python lint_slop.py tests/sample_human.md
```

Or install the `zh-anti-slop` CLI command:

```bash
pip install git+https://github.com/wanght0921/zh-anti-slop.git
zh-anti-slop docs/
```

### CLI Options

```bash
# Recursively scan all .md and .txt files in a directory (skips .git, node_modules, __pycache__)
python lint_slop.py docs/

# Lint only added/modified lines in git staged changes or against a ref (multi-line streaks still use full-file context)
python lint_slop.py --staged
python lint_slop.py --diff-base origin/main

# Lint content from standard input
cat draft.md | python lint_slop.py -

# Safely strip stray zero-width chars, soft hyphens, UTF-8 BOM, and trailing spaces/tabs (preserves emoji ZWJ)
python lint_slop.py docs/ --fix

# Skip rule IDs or allowlist domain-specific terms
python lint_slop.py article.md --ignore-rule EM_DASH
python lint_slop.py article.md --allow-word 闭环,抓手

# Exclude files during recursive directory scans
python lint_slop.py docs/ --exclude "CHANGELOG.md" --exclude "legacy/*"

# Create a starter .zh-anti-slop.json config and check CLI version
python lint_slop.py --init
python lint_slop.py --version

# Load project defaults (walks upward to locate .zh-anti-slop.json, stopping at .git)
python lint_slop.py docs/ --config .zh-anti-slop.json

# Output JSON, GitHub Actions inline annotations, or a Markdown summary table
python lint_slop.py article.md --format json
python lint_slop.py article.md --summary
python lint_slop.py docs/ --format github
python lint_slop.py docs/ --format markdown

# Allow up to N findings before failing with exit code 1
python lint_slop.py article.md --max-issues 2

# Quiet mode: hide [PASS] lines and show only files with findings
python lint_slop.py docs/ --quiet

# Layer team-specific rules on top of built-in rules.json
python lint_slop.py docs/ --extra-rules team_rules.json

# Use a custom rules file (replaces built-in rules) or include fenced code blocks and inline code spans
python lint_slop.py article.md --rules custom_rules.json --include-code
```

Exit codes: `0` when total issues are within `--max-issues`, `1` when exceeded, `2` on missing path, conflicting flags, read/decode failure, or invalid rules.

## Frontmatter & Inline Ignore Directives

Leading YAML frontmatter (`--- ... ---`), fenced Markdown code blocks (`` ``` `` and `~~~`), and inline Markdown code spans are skipped automatically.

To suppress legitimate quotes or examples inside prose, use HTML comment directives:

```markdown
Keep this quoted line untouched. <!-- anti-slop:ignore -->

<!-- anti-slop:ignore-next-line CLICHE_WORD -->
Only CLICHE_WORD is ignored on this line.

<!-- anti-slop:disable -->
Everything in this block is skipped.
<!-- anti-slop:enable -->
```

## Built-in Rules

Rules are configured in [rules.json](rules.json) (59 cliché phrases and 9 structural patterns):

| Rule ID | What It Catches | Trigger |
| --- | --- | --- |
| `CLICHE_WORD` | 59 high-frequency Chinese AI filler phrases and corporate buzzwords | Any line match |
| `AI_CONTRAST` | Overused "not A, but B" parallel contrast clauses | Any line match |
| `AI_PROGRESSIVE` | Overused "not only A, but also B" progressive clauses | Any line match |
| `AI_TRIPLE_PARALLEL` | Formulaic three-step "from A to B, and further to C" parallelism | Any line match |
| `AI_RATHER_THAN` | Formulaic "rather than A, better called B" rhetorical contrast | Any line match |
| `AI_IN_TODAY_ERA` | Generic "in today's ... era/context" boilerplate openers | Any line match |
| `AI_CHATBOT_FILLER` | Uncleaned chatbot openers/closers accidentally pasted into docs | Any line match |
| `BOLD_LIST` | Consecutive bullet or numbered items starting with bold colon headings | 3+ consecutive items |
| `EM_DASH` | Multiple em-dashes on the same line or 3+ consecutive U+2014 dashes | Any line match (a single standard Chinese `——` is allowed) |
| `INVISIBLE_CHAR` | Stray zero-width characters, soft hyphens, and UTF-8 BOM (preserves emoji ZWJ sequences) | Any line match |

## pre-commit & GitHub Actions

### pre-commit

Add to `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/wanght0921/zh-anti-slop
    rev: v0.7.0
    hooks:
      - id: zh-anti-slop
```

Use `id: zh-anti-slop-fix` to also auto-clean invisible characters and trailing whitespace before commit.

### GitHub Actions

Use `--format github` to render inline warnings directly on PR diffs (see [.github/workflows/lint.yml](.github/workflows/lint.yml)):

```yaml
- name: Check Chinese prose
  run: python lint_slop.py docs/ --format github --max-issues 0
```

## Running Tests & Contributing

```bash
python -m unittest discover -s tests -v
```

See [CHANGELOG.md](CHANGELOG.md) for release history and [CONTRIBUTING.md](CONTRIBUTING.md) for rule proposals, false-positive reports, and PR guidelines.

## License

Released under the [MIT License](LICENSE).
