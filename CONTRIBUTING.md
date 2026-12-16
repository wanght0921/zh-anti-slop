# 贡献指南 (Contributing)

欢迎提交新规则词条、误报修复和脚本改进。本项目保持运行时零第三方依赖，所有核心代码仅使用 Python 3.8+ 标准库。

## 如何向 `rules.json` 添加新规则

[rules.json](rules.json) 包含两个顶层字段：`cliches`（词条列表）和 `patterns`（正则规则列表）。

1. 新增套话词条时，把高频、空泛的 AI 表达加入 `cliches` 数组，避免收录日常技术或业务写作里的正常高频词，并确认未与现有词条重复。
2. 新增正则规则时，在 `patterns` 中补充包含 `id`、`description`、`regex` 字段的对象；如果需要连续多行才触发，加上整数类型的 `min_streak`（默认为 `1`）。

规则条目示例：

```json
{
  "id": "CUSTOM_PATTERN",
  "description": "简要说明问题和改写建议",
  "regex": "你的正则表达式",
  "min_streak": 1
}
```

提交新规则前，建议先在真实人工撰写的文档目录上跑一遍 `python lint_slop.py <你的文档目录>`，确认没有明显误报。

## 本地运行测试与自检

1. 运行全部单元测试：

```bash
python -m unittest discover -s tests -v
```

2. 对仓库内的干净文档执行自检，确保新增或修改的文档本身没有引入 AI 套话：

```bash
python lint_slop.py tests/sample_human.md README.md README_EN.md CHANGELOG.md CONTRIBUTING.md SKILL.md
```

3. 如果修改了检测逻辑或新增了规则，请在 [tests/test_lint.py](tests/test_lint.py) 中补充对应的正反测试用例。

## 提交 Issue 与 Pull Request

1. 提报新词条或误报时，可直接选择仓库内置的 Issue 模板（[新规则提议](.github/ISSUE_TEMPLATE/new-rule.md) / [缺陷与误报反馈](.github/ISSUE_TEMPLATE/bug-report.md)）。
2. 从 `main` 分支切出功能或修复分支（例如 `feat/add-rules`、`fix/regex-edge-case`），提交信息保持简明清晰。
3. 推送分支并创建 PR，按 PR 模板逐项勾选测试与自检结果。
