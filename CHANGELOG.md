# 更新日志 (Changelog)

本文档记录 `zh-anti-slop` 的版本变更，版本号遵循语义化版本规范。

## [v0.7.0] - 2026-12-30

### 新增
- 新增 `--extra-rules <path>` 参数（可重复传入），在保留内置 `rules.json` 的前提下叠加团队自定义词条、白名单和正则规则（自动去重，同 ID 正则可覆盖）。
- 新增 `--quiet` / `-q` 参数，在文本输出模式下隐藏 `[PASS]` 行，批量扫描大型文档目录时仅显示有问题的文件与统计。
- `rules.json` 补充 5 个高频套话词条：`简言之`、`换言之`、`不可小觑`、`前所未有`、`如火如荼`（词表总量扩充至 59 个）。

## [v0.6.0] - 2026-12-28

### 新增
- 新增 `--version` 命令行参数（`0.6.0`）。
- 新增 `--init` 参数，一键在当前目录生成初始 `.zh-anti-slop.json` 配置（文件已存在时拒绝覆盖并返回退出码 2）。
- JSON 输出、Markdown 汇总表和文本输出（传入 `--summary` 或批量扫描多个目标且有命中时）新增按规则分类的 `by_rule` 命中分布统计。
- `rules.json` 补充 6 个高频词条：`重中之重`、`如前所述`、`久久为功`、`脱颖而出`、`焕然一新`、`有目共睹`（词表总量扩充至 54 个）。

### 改进
- 自动读取 `.zh-anti-slop.json` 时改为从当前目录向上查找，遇到 `.git` 目录后停止，方便在子目录执行命令时沿用仓库级配置。

## [v0.5.0] - 2026-12-25

### 新增
- 支持增量 Git 变更检测：`--staged` 检查暂存区新增或修改的行，`--diff-base <ref>` 对比指定 Git 引用；扫描时仍读取完整文件以保持 `BOLD_LIST` 等连续行规则准确，并启用 `core.quotepath=false` 兼容中文路径。
- 新增 `--format markdown` 输出，生成适合 PR 评论与 GitHub Actions `$GITHUB_STEP_SUMMARY` 的汇总表格。
- `rules.json` 新增 `AI_IN_TODAY_ERA` 开场套话规则，并补充 8 个高频词条（词表总量扩充至 48 个，结构规则扩充至 9 条）。
- 隐形字符检测与 `--fix` 清理扩展支持 `\u2060`（零宽连接符 Word Joiner）和 `\u00ad`（软连字符）。

### 修复
- 默认跳过 Markdown 行内代码（支持单反引号与多反引号定界），避免正文引用参数或示例词时触发误报（传入 `--include-code` 时一并检查）。
- 修复 `INVISIBLE_CHAR` 与 `--fix` 误伤 emoji ZWJ 序列（如程序员、彩虹旗等复合表情）的问题，仅检测和移除游离的零宽字符。

### 改进
- CI 工作流新增 `--format markdown` 步骤汇总输出。
- `tests/test_lint.py` 扩充覆盖行内代码遮罩、emoji ZWJ 保留、Git 增量检测与 Markdown 输出格式。

## [v0.4.0] - 2026-12-21

### 新增
- 新增词条白名单机制（`rules.json` 的 `allowlist` 字段与命令行 `--allow-word`），避免把团队正常业务词一刀切误报。
- 新增 `--exclude <glob>` 参数，目录递归扫描时可跳过指定文件或子目录。
- 支持项目配置文件 `.zh-anti-slop.json`（自动读取或通过 `--config` 指定），可集中配置 `allowlist`、`ignore_rules`、`exclude` 与 `max_issues`。
- JSON 与告警文本输出新增每千非空白字符的问题密度 `density_per_1k`。

### 改进
- GitHub Actions 工作流升级至 `actions/checkout@v7` 与 `actions/setup-python@v7`（消除 Node 20 弃用告警）。

## [v0.3.0] - 2026-12-16

### 新增
- 新增标准 Agent Skill 文件 [SKILL.md](SKILL.md)，支持直接接入 Claude Code、Cursor、Codex、Antigravity 等工具。
- 新增 [pyproject.toml](pyproject.toml) 与 [.pre-commit-hooks.yaml](.pre-commit-hooks.yaml)，支持通过 `pip` 安装 `zh-anti-slop` 命令行入口及配置 `pre-commit` 钩子。
- `lint_slop.py` 新增 `--format {text,json,github}` 参数，支持输出 GitHub Actions 行内注解（保留 `--json` 兼容）。
- `lint_slop.py` 支持传入 `-` 从标准输入读取内容。
- `lint_slop.py` 默认跳过 Markdown 开头的 YAML Frontmatter（`--- ... ---`），并支持 `<!-- anti-slop:ignore -->`、`<!-- anti-slop:ignore-next-line -->`、`<!-- anti-slop:disable -->` / `<!-- anti-slop:enable -->` 行内忽略指令。
- `rules.json` 新增 `AI_TRIPLE_PARALLEL`、`AI_RATHER_THAN`、`AI_CHATBOT_FILLER` 3 条结构规则，并补充 9 个高频套话词条（词表总量扩充至 40 个）。
- 新增 GitHub Issue 模板（新规则提议与误报/缺陷反馈）及 Pull Request 模板。

### 改进
- `AI_CONTRAST` 规则扩展为同时匹配否定转折的书面变体。
- 更新 [AGENTS.md](AGENTS.md)，补充“保留原有事实与确定程度”及“清理对话客套话”规则。
- CI 工作流增加 `--format github` 文档自检及 `pip install .` 打包烟雾测试。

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
