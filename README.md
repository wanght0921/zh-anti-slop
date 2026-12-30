# zh-anti-slop

[![Lint & Test](https://github.com/wanght0921/zh-anti-slop/actions/workflows/lint.yml/badge.svg)](https://github.com/wanght0921/zh-anti-slop/actions/workflows/lint.yml)
[![Release](https://img.shields.io/github/v/release/wanght0921/zh-anti-slop)](https://github.com/wanght0921/zh-anti-slop/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](pyproject.toml)

简体中文 | [English](README_EN.md)

轻量级中文写作“去 AI 味”规则集、Agent Skill 与本地检测工具，运行时零第三方依赖，仅需 Python 3.8+ 标准库。

项目包含三部分：面向大模型写作的约束文档 [AGENTS.md](AGENTS.md)、可直接装入主流编程助手的标准技能文件 [SKILL.md](SKILL.md)，以及基于 [rules.json](rules.json) 的命令行工具 [lint_slop.py](lint_slop.py)，支持本地批量扫描、管道输入、`pre-commit` 拦截与 GitHub Actions 行内注解。

## 快速开始

### 1. 作为 AI 写作约束或 Agent Skill 使用

- 将 [AGENTS.md](AGENTS.md) 复制到你的项目根目录，或在 Cursor、Claude Code、Codex、GitHub Copilot、Antigravity 中直接引用，从生成源头避开套话、三段式排比和对话客套话。
- 将 [SKILL.md](SKILL.md) 放入你的 Agent Skills 目录，让模型按固定流程先局部改写再调用 `lint_slop.py` 复检。

### 2. 直接运行或通过 pip 安装

无需安装任何依赖，克隆仓库后即可直接运行：

```bash
python lint_slop.py tests/sample_ai.md
python lint_slop.py tests/sample_human.md
```

也可以通过 `pip` 安装全局命令 `zh-anti-slop`：

```bash
pip install git+https://github.com/wanght0921/zh-anti-slop.git
zh-anti-slop docs/
```

### 常用命令行示例

```bash
# 递归扫描整个目录下的 .md 和 .txt 文件（自动跳过 .git、node_modules、__pycache__）
python lint_slop.py docs/

# 仅检查 Git 暂存区或指定分支差异中的新增/修改行（仍按全文计算连续列表规则）
python lint_slop.py --staged
python lint_slop.py --diff-base origin/main

# 从标准输入读取内容（便于接入编辑器或脚本管道）
cat draft.md | python lint_slop.py -

# 自动清理游离零宽隐形字符、软连字符、UTF-8 BOM 与行尾多余空格（保留 emoji ZWJ）
python lint_slop.py docs/ --fix

# 按规则 ID 或业务白名单词跳过检测（避免领域术语误报）
python lint_slop.py article.md --ignore-rule EM_DASH
python lint_slop.py article.md --allow-word 闭环,抓手

# 扫描目录时排除特定文件或历史文档
python lint_slop.py docs/ --exclude "CHANGELOG.md" --exclude "legacy/*"

# 在当前目录生成初始 .zh-anti-slop.json 配置，并查看版本
python lint_slop.py --init
python lint_slop.py --version

# 指定项目配置文件（默认从当前目录向上查找 .zh-anti-slop.json，遇到 .git 停止）
python lint_slop.py docs/ --config .zh-anti-slop.json

# 输出 JSON、GitHub Actions 行内注解或 Markdown 汇总表
python lint_slop.py article.md --format json
python lint_slop.py article.md --summary
python lint_slop.py docs/ --format github
python lint_slop.py docs/ --format markdown

# 放宽阈值：允许最多 2 处提示，超出时返回退出码 1
python lint_slop.py article.md --max-issues 2

# 静默模式：仅输出命中的文件，隐藏 [PASS] 行
python lint_slop.py docs/ --quiet

# 在内置规则基础上叠加团队自定义规则（不替换默认 rules.json）
python lint_slop.py docs/ --extra-rules team_rules.json

# 指定自定义规则文件（替换内置规则），或连同 Markdown 围栏代码块与行内代码一起检查
python lint_slop.py article.md --rules custom_rules.json --include-code
```

退出码说明：`0` 表示通过（问题数未超过 `--max-issues`），`1` 表示命中超限，`2` 表示路径不存在、参数冲突、编码异常或规则加载失败。

## 行内忽略指令与语法跳过

脚本默认跳过 Markdown 开头的 YAML Frontmatter（`--- ... ---`）、围栏代码块（`` ``` `` 与 `~~~`）以及行内代码片段，避免把博客元信息、代码注释或示例词误报为套话。

如果正文里个别引文或规则示例确需保留原文，可以使用 HTML 注释指令按行或按区块跳过检查：

```markdown
这句话保留原始引文，不触发检查。 <!-- anti-slop:ignore -->

<!-- anti-slop:ignore-next-line CLICHE_WORD -->
这里只忽略下一行的套话词检测。

<!-- anti-slop:disable -->
这一段历史材料整体跳过检测。
<!-- anti-slop:enable -->
```

## 内置检测规则

规则定义位于 [rules.json](rules.json)，默认包含 59 个高频套话词条与 9 条结构正则规则：

| 规则 ID | 检测内容 | 默认触发条件 |
| --- | --- | --- |
| `CLICHE_WORD` | 高频 AI 套话与空泛商业黑话（共 59 个词条，见 `rules.json`） | 单行命中即提示 |
| `AI_CONTRAST` | 高频对称否定转折句式（具体正则见 `rules.json`） | 单行命中即提示 |
| `AI_PROGRESSIVE` | 高频对称递进句式（具体正则见 `rules.json`） | 单行命中即提示 |
| `AI_TRIPLE_PARALLEL` | 高频三段式排比结构（具体正则见 `rules.json`） | 单行命中即提示 |
| `AI_RATHER_THAN` | 高频比较修辞套式（具体正则见 `rules.json`） | 单行命中即提示 |
| `AI_IN_TODAY_ERA` | 空泛时代或背景开场套话（具体正则见 `rules.json`） | 单行命中即提示 |
| `AI_CHATBOT_FILLER` | 复制粘贴残留的 AI 对话客套话（如寒暄开头或礼貌收尾） | 单行命中即提示 |
| `BOLD_LIST` | 连续“列表项 + 加粗小标题 + 冒号”模板（支持无序与有序列表） | 连续出现 3 行及以上 |
| `EM_DASH` | 同一行内出现多处长破折号或 3 个以上连续破折号 | 单行命中即提示（单个正常中文破折号不报错） |
| `INVISIBLE_CHAR` | 游离零宽字符、软连字符或 UTF-8 BOM（保留 emoji ZWJ 复合表情） | 单行命中即提示 |

你可以直接编辑 `rules.json`，或通过 `--rules` 传入团队专属规则文件。

## 接入 pre-commit 与 GitHub Actions

### pre-commit 钩子

在项目根目录的 `.pre-commit-config.yaml` 中加入：

```yaml
repos:
  - repo: https://github.com/wanght0921/zh-anti-slop
    rev: v0.7.0
    hooks:
      - id: zh-anti-slop
```

如需提交前自动清理零宽字符与行尾空格，可将 hook `id` 改为 `zh-anti-slop-fix`。

### GitHub Actions

在工作流中开启 `--format github`，PR 的 Files changed 页面会直接在对应行显示告警注解（完整示例见 [.github/workflows/lint.yml](.github/workflows/lint.yml)）：

```yaml
- name: Check Chinese prose
  run: python lint_slop.py docs/ --format github --max-issues 0
```

## 运行测试与参与贡献

```bash
python -m unittest discover -s tests -v
```

变更历史见 [CHANGELOG.md](CHANGELOG.md)，提报误报、补充词条及 PR 流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
