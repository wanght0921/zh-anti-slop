# 更新日志 (Changelog)

本文档记录 `zh-anti-slop` 的版本变更，版本号遵循语义化版本规范。

## [v0.2.0] - 2026-12-14

### 新增
- `lint_slop.py` 支持直接传入目录路径，自动递归扫描其中的 `.md` 和 `.txt` 文件，并跳过 `.git`、`node_modules`、`__pycache__` 目录。
- 新增 `--fix` 参数，自动移除隐形零宽字符（`\u200b`、`\u200c`、`\u200d`）、UTF-8 BOM（`\ufeff`）及行尾多余空格，同时保留原始换行符并输出清理统计。
- 新增 `--ignore-rule` 参数，支持重复传参或逗号分隔，按规则 ID 临时跳过指定检查。
- `rules.json` 补充 10 个高频中文 AI 套话词条（词表总量从 21 个扩充至 31 个）。
- 新增 [CHANGELOG.md](CHANGELOG.md) 和 [CONTRIBUTING.md](CONTRIBUTING.md)。

### 改进
- 优化 Markdown 围栏代码块解析逻辑，支持 `` ``` `` 和 `~~~` 围栏并避免把单行内联三反引号误判为代码块起始。
- 扩充 `tests/test_lint.py`，覆盖目录批量扫描、代码块边界场景、`--fix` 清理以及 `--ignore-rule` 过滤。

## [v0.1.0] - 2026-12-14

### 新增
- 发布中文防 AI 写作规范 [AGENTS.md](AGENTS.md) 与规则配置 [rules.json](rules.json)。
- 发布零第三方依赖命令行检测工具 [lint_slop.py](lint_slop.py)，内置 `CLICHE_WORD`、`AI_CONTRAST`、`AI_PROGRESSIVE`、`BOLD_LIST`、`EM_DASH`、`INVISIBLE_CHAR` 六类检测规则，支持 `--json`、`--max-issues`、`--rules` 和 `--include-code`。
- 提供正反测试样本、单元测试套件、中英文 README、GitHub Actions 工作流及 MIT 许可证。
