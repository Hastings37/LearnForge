# LearnForge · 多模态学习与工作系统

通过飞书上传技术资料，将资料中的设计关联到代码，在独立 Git 工作区执行改进、运行测试，并围绕资料与变更提供学习讲解。

当前已实现 Python 静态调用图、变更影响追踪、带精确引句的方法约束、操作者预设的行为验收与符号级检索对照评测。`demo` 无需 API 密钥；真实开放式规划、编码与讲解需要配置模型；飞书需要你自己的应用凭证。演示使用明确标记的合成技术说明和确定性 Provider，不代表真实论文自动复现成功率。

## 从一条消息到可核对的改动

| 从哪里开始 | 可以核对什么 |
| --- | --- |
| 在飞书发起任务 | 长连接收取消息，Inbox 去重并排队，Outbox 保存待发送结果 |
| 追问资料如何对应代码 | 按原文引句、Git 版本和目标符号定位证据，沿静态调用关系补充上下文 |
| 检查候选修改 | 对照基线与候选版本的行为检查，确认原有测试未被替换 |

![LearnForge 文档与代码检索流程](docs/showcase/retrieval.svg)

[查看飞书消息处理流程](docs/showcase/feishu.svg) · [配置飞书](docs/feishu.md) · [了解检索与验收边界](docs/architecture.md)

## 浏览器工作台

[启动指南](docs/workbench.md) · [飞书接入](docs/feishu.md) · [架构与数据流](docs/architecture.md)

在浏览器里查看论文引句、源码位置、逐行变更和测试结果。个人模式可直接浏览本机已有的飞书任务。演示模式使用独立目录、脚本模型和合成查询，实际运行 Git 修改与测试，无需 API 密钥。

![LearnForge 离线工作台，显示任务轨迹、检索对比与代码差异](docs/images/workbench.png)

安装 Git 和 uv 后，在 Linux 或 WSL 的项目根目录运行以下命令。Windows 用户可双击 `LearnForge-demo.cmd` 或 `LearnForge-personal.cmd`。

~~~bash
bash workbench.sh --open
# 个人模式
bash workbench.sh --personal --open
~~~

## 快速开始

```bash
git clone https://github.com/Hastings37/LearnForge.git
cd LearnForge
uv sync --extra dev --extra feishu --extra web
uv run learnforge doctor
uv run learnforge demo
uv run pytest -q
```

演示会创建独立的小型 Git 仓库，执行纳入证据的方案、真实文件修改、回归测试和候选分支提交，输出 `before/after`、任务 ID 与产物位置。现有两个上游仓库不参与修改。

公开资料试点使用 PEP 618 和 `more-itertools` 历史版本。执行 `uv run learnforge pilot prepare` 和 `uv run learnforge pilot verify`，可以在配置模型前检查仓库与独立验收。CLI 真模型和飞书重放见 [试点说明](docs/pilot.md)。

## 配置并连接飞书

```bash
cp .env.example .env
# 在 .env 中填写 LF_CHAT_*、可选 LF_CODER_*，以及飞书凭证和用户 open_id 白名单。
docker build -f Dockerfile.runner -t learnforge-runner:local .
uv run learnforge project-add my-project /absolute/path/to/clean/git/repo \
  --check '["python3","-m","unittest","discover","-s","tests"]' \
  --editable '*.py' --editable '*.md'
uv run learnforge feishu
```

在飞书执行 `/projects` → `/use my-project` → 上传资料 → `/improve 目标`。完成后用 `/review 任务ID` 查看候选提交、检查和验收结果，用 `/diff 任务ID` 看差异，或用 `/learn` 追问设计。终端可以执行 `uv run learnforge review 任务ID`，获取同一审阅摘要的 JSON。

详见 [飞书配置](docs/feishu.md)、[架构与数据流](docs/architecture.md)、[源码集成方式](docs/integration.md)、[上游来源](THIRD_PARTY.md)。
