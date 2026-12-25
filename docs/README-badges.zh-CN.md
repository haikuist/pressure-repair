# README 顶部徽章建议

## 推荐徽章块

放在标题和中英文切换链接之后、一句话产品说明之前：

```markdown
[![最新 Release](https://img.shields.io/github/v/release/haikuist/pressure-repair?display_name=tag)](https://github.com/haikuist/pressure-repair/releases/latest)
[![许可证：MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.12-3.13](https://img.shields.io/badge/python-3.12--3.13-blue.svg)](skills/pressure-repair/scripts/repair_rules.py)
[![状态：实验版](https://img.shields.io/badge/status-experimental-orange.svg)](https://github.com/haikuist/pressure-repair)
```

## 选择依据

| 徽章 | 适配原因 | 来源行为 |
| --- | --- | --- |
| 最新 Release | 把用户带到真实 tagged Release | 动态读取仓库最新 Release；当前为 v0.8.5 |
| MIT | 与仓库 `LICENSE` 一致 | 静态标签，链接到本地许可证 |
| Python 3.12-3.13 | 与本地规则助手和 hook 支持的 Python 区间一致（最低 3.12；3.14 尚未支持） | 静态标签，链接到 `skills/pressure-repair/scripts/repair_rules.py` |
| 实验版 | 与仓库描述一致，避免夸大成熟度 | 静态状态标签，链接到仓库 |

## 展示说明

- 徽章行保留这四项即可；更多徽章会增加噪音，也不能解释恢复行为。
- 文档说明 `main` 时，在附近加一句：**“最新 Release：v0.8.5，包含宿主适配包、候选 hook、诊断命令、数据安全与跨端一致性修复、CI 与回归测试。”**仅靠动态 Release 徽章无法表达这个区别。
- `README.md` 与 `README.zh-CN.md` 使用相同顺序；需要时只翻译替代文本。

## 暂不建议的徽章

- **CI / build passing：**`.github/workflows/ci.yml` 在 Windows、macOS 和 Linux 上运行单测与发布校验；有公开运行记录后再加此徽章。
- **Cross-model validated：**当前来源不足以支持此声明。
- **下载量或 star 数：**流行度不能说明适用性或可靠性。
- **自我改进 / 自主学习：**这些能力没有实现，会误导用户。
