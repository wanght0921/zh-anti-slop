# zh-anti-slop

[简体中文](README.md) | English

A lightweight, zero-dependency ruleset and local CLI linter for detecting and reducing AI-generated writing patterns ("AI slop") in Chinese text. Requires only the Python 3.8+ standard library.

The repository ships two components:

- [AGENTS.md](AGENTS.md): a drop-in style guide to constrain LLM output at generation time.
- [lint_slop.py](lint_slop.py) + [rules.json](rules.json): a configurable local/CI linter for Markdown and plain-text files, with directory scanning and safe invisible-character cleanup.

## Quick Start

### 1. Constrain LLM output with `AGENTS.md`

Copy [AGENTS.md](AGENTS.md) into your repository root (or load it in Cursor, Claude Code, Codex, GitHub Copilot, or Antigravity) to keep generated Chinese docs, specs, and emails free of stock phrasing and templated layouts.

### 2. Run the linter locally

No package installation is required:

```bash
python lint_slop.py tests/sample_ai.md
python lint_slop.py tests/sample_human.md
```

### CLI Options

```bash
# Recursively scan all .md and .txt files in a directory (skips .git, node_modules, __pycache__)
python lint_slop.py docs/

# Pass multiple files and/or directories in one run
python lint_slop.py docs/ README.md notes.txt

# Safely strip zero-width chars, UTF-8 BOM, and trailing spaces/tabs with a cleanup summary
python lint_slop.py docs/ --fix

# Temporarily skip specific rule IDs (repeatable or comma-separated)
python lint_slop.py article.md --ignore-rule EM_DASH
python lint_slop.py article.md --ignore-rule CLICHE_WORD,BOLD_LIST

# Output machine-readable JSON
python lint_slop.py article.md --json

# Allow up to N findings before failing with exit code 1
python lint_slop.py article.md --max-issues 2

# Use a custom rules file
python lint_slop.py article.md --rules custom_rules.json

# Include fenced Markdown code blocks (``` and ~~~ are skipped by default)
python lint_slop.py article.md --include-code
```

Exit codes: `0` when total issues are within `--max-issues`, `1` when exceeded, `2` when a target path or rules file cannot be read or parsed.

## Built-in Rules

Rules are configured in [rules.json](rules.json):

| Rule ID | What It Catches | Trigger |
| --- | --- | --- |
| `CLICHE_WORD` | 31 high-frequency Chinese AI filler phrases and corporate buzzwords | Any line match |
| `AI_CONTRAST` | Overused "not A, but B" parallel contrast clauses | Any line match |
| `AI_PROGRESSIVE` | Overused "not only A, but also B" progressive clauses | Any line match |
| `BOLD_LIST` | Consecutive bullet or numbered items starting with bold colon headings | 3+ consecutive items |
| `EM_DASH` | Multiple em-dashes on the same line or 3+ consecutive U+2014 dashes | Any line match (a single standard Chinese `——` is allowed) |
| `INVISIBLE_CHAR` | Zero-width characters (`\u200b`–`\u200d`) and UTF-8 BOM (`\ufeff`) artifacts | Any line match |

## CI Integration

See [.github/workflows/lint.yml](.github/workflows/lint.yml) for a complete GitHub Actions setup. To run the linter in your own workflow:

```yaml
- name: Check Chinese prose
  run: python lint_slop.py docs/ --max-issues 0
```

## Running Tests & Contributing

```bash
python -m unittest discover -s tests -v
```

See [CHANGELOG.md](CHANGELOG.md) for release history and [CONTRIBUTING.md](CONTRIBUTING.md) for how to submit new rules or improvements.

## License

Released under the [MIT License](LICENSE).
