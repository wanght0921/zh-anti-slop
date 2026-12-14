# zh-anti-slop

简体中文 | [English](README_EN.md)

轻量级中文写作“去 AI 味”规则集与本地检测工具，零第三方依赖，仅需 Python 3.8+ 标准库。

项目包含两部分：一份可直接放进代码仓库的写作约束文档 [AGENTS.md](AGENTS.md)，用于从源头约束大模型输出；一套基于 [rules.json](rules.json) 的命令行脚本 [lint_slop.py](lint_slop.py)，用于在本地或 CI 中扫描 Markdown 与纯文本里的常见机器写作痕迹，并支持一键清理隐形字符与行尾多余空格。

## 快速开始

### 1. 用 AGENTS.md 约束 AI 输出

将 [AGENTS.md](AGENTS.md) 复制到你的项目根目录，或在 Cursor、Claude Code、Codex、GitHub Copilot、Antigravity 等工具中引用该文件，让模型在生成中文文档、技术方案和邮件时直接避开高频套话与模板句式。

### 2. 本地运行检测脚本

无需安装任何依赖，直接执行：

```bash
python lint_slop.py tests/sample_ai.md
```

示例输出：

```text
[WARN] tests/sample_ai.md: 共发现 13 处疑似 AI 写作痕迹：

  第 3 行 [CLICHE_WORD] 包含常见 AI 套话「值得注意的是」，建议直接删除或换更具体的说法
  第 3 行 [CLICHE_WORD] 包含常见 AI 套话「赋能」，建议直接删除或换更具体的说法
  第 3 行 [CLICHE_WORD] 包含常见 AI 套话「全方位」，建议直接删除或换更具体的说法
  第 3 行 [CLICHE_WORD] 包含常见 AI 套话「在这个快速变化的时代」，建议直接删除或换更具体的说法
  第 3 行 [AI_CONTRAST] 使用高频“不是……而是……”对立句式，建议直接陈述事实
  第 3 行 [AI_PROGRESSIVE] 使用高频“不仅……更/而且……”递进句式，建议拆分为短句
  第 5 行 [CLICHE_WORD] 包含常见 AI 套话「闭环」，建议直接删除或换更具体的说法
  第 7 行 [CLICHE_WORD] 包含常见 AI 套话「全方位」，建议直接删除或换更具体的说法
  第 7 行 [BOLD_LIST] 连续使用“列表项+加粗小标题”模板，建议改写为自然段（已连续 3 行）
  第 9 行 [CLICHE_WORD] 包含常见 AI 套话「总而言之」，建议直接删除或换更具体的说法
  第 9 行 [CLICHE_WORD] 包含常见 AI 套话「展望未来」，建议直接删除或换更具体的说法
  第 9 行 [CLICHE_WORD] 包含常见 AI 套话「至关重要」，建议直接删除或换更具体的说法
  第 9 行 [EM_DASH] 单行包含过多长破折号，建议拆分为短句
```

检测正常人工写作样本：

```bash
python lint_slop.py tests/sample_human.md
# [PASS] tests/sample_human.md: 未检测到明显的 AI 写作痕迹。
```

### 常用参数

```bash
# 递归扫描整个目录下的 .md 和 .txt 文件（自动跳过 .git、node_modules、__pycache__）
python lint_slop.py docs/

# 同时传入多个文件或目录
python lint_slop.py docs/ README.md notes.txt

# 自动清理零宽隐形字符、UTF-8 BOM 与行尾多余空格，并输出清理统计
python lint_slop.py docs/ --fix

# 按规则 ID 临时跳过指定检查（支持重复传参或逗号分隔）
python lint_slop.py article.md --ignore-rule EM_DASH
python lint_slop.py article.md --ignore-rule CLICHE_WORD,BOLD_LIST

# 输出 JSON，便于接入编辑器或自定义脚本
python lint_slop.py article.md --json

# 放宽阈值：允许最多 2 处提示，超出时返回退出码 1
python lint_slop.py article.md --max-issues 2

# 指定自定义规则文件
python lint_slop.py article.md --rules custom_rules.json

# 默认跳过 Markdown 围栏代码块（``` 或 ~~~）；如需连同代码块一起检查，加上 --include-code
python lint_slop.py article.md --include-code
```

退出码说明：`0` 表示通过（问题数未超过 `--max-issues`），`1` 表示命中超限，`2` 表示路径不存在、编码异常或规则加载失败。

## 内置检测规则

规则定义位于 [rules.json](rules.json)，默认覆盖 6 类常见特征：

| 规则 ID | 检测内容 | 默认触发条件 |
| --- | --- | --- |
| `CLICHE_WORD` | 高频 AI 套话与空泛商业黑话（共 31 个词条，见 `rules.json`） | 单行命中即提示 |
| `AI_CONTRAST` | 高频对称否定转折句式（具体正则见 `rules.json`） | 单行命中即提示 |
| `AI_PROGRESSIVE` | 高频对称递进句式（具体正则见 `rules.json`） | 单行命中即提示 |
| `BOLD_LIST` | 连续“列表项 + 加粗小标题 + 冒号”模板（支持无序与有序列表） | 连续出现 3 行及以上 |
| `EM_DASH` | 同一行内出现多处长破折号或 3 个以上连续破折号 | 单行命中即提示（单个正常中文破折号不报错） |
| `INVISIBLE_CHAR` | 零宽空格、零宽连接符或 UTF-8 BOM 等复制残留 | 单行命中即提示 |

你可以按团队习惯直接增删 `rules.json` 中的 `cliches` 词条或 `patterns` 正则，或者通过 `--rules` 传入项目专属配置。

## 接入 GitHub Actions

仓库已附带示例工作流 [.github/workflows/lint.yml](.github/workflows/lint.yml)。如果你想在自己的文档仓库中拦截高 AI 味稿件，可以在工作流里添加：

```yaml
- name: Check Chinese prose
  run: python lint_slop.py docs/ --max-issues 0
```

## 运行测试与参与贡献

```bash
python -m unittest discover -s tests -v
```

变更历史见 [CHANGELOG.md](CHANGELOG.md)，添加规则词条与提交流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
