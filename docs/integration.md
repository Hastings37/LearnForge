# 两个上游项目究竟如何被使用

当前采用源码快照内置（vendoring），不是运行时通过 `sys.path` 加载旁边的原仓库，也不是把两个完整应用分别启动后通过 HTTP 拼接。

```text
LearnForge/src/learnforge/
├── _vendor/nanobot/       选取的 Agent、工具、Provider、消息与飞书实现
├── _vendor/raganything/   RAG-Anything 的 22 个 Python 源文件
├── documents.py           文档后端和模型回调适配
├── gateway.py             飞书事件、命令和持久消息桥接
├── workflows.py           自己实现的论文到代码任务编排
├── codegraph.py           自己实现的静态代码图与影响分析
├── planning.py            自己实现的方法约束与原文引句校验
└── acceptance.py          自己实现的操作者行为验收
```

实际导入例如：

```python
from learnforge._vendor.nanobot.agent.runner import AgentRunner, AgentRunSpec
from learnforge._vendor.nanobot.providers.base import LLMProvider
from learnforge._vendor.raganything import RAGAnything, RAGAnythingConfig
```

前两种用于 Agent 与模型协议；最后一种在启用 RAG-Anything 后端时延迟导入。源码体量与实际启用能力不能等同。

| 能力 | 当前复用和启用情况 |
| --- | --- |
| Agent 工具循环 | 直接使用 nanobot 的 AgentRunner、Hook、Tool/Registry |
| 飞书消息协议 | 复用真实 FeishuChannel，并适配持久 Inbox/Outbox 与任务队列 |
| 模型提供商 | 复用 Provider/响应/重试协议；LearnForge 自己实现 OpenAI-compatible HTTP 传输与按角色路由。没有搬入全部原生 Provider 适配器 |
| 微信、QQ、Slack 等 | 当前没有接入；不能因原 nanobot 支持就说 LearnForge 已支持 |
| nanobot AgentLoop、Cron、全部 Skills/记忆系统 | 没有整体引入，不属于当前工作流 |
| RAG-Anything 多模态处理 | 已内置源码，`LF_DOCUMENT_BACKEND=raganything` 时通过适配层调用，需要 `rag` 可选依赖、相应模型和解析资源 |
| 默认文档模式 | `basic`：文本、pypdf 文本页、结构化内容列表和可选视觉描述；不是完整 MinerU/LightRAG 路径 |
| 知识图谱检索 | 可选后端使用 LightRAG 提名相关资料来源，最终引用仍落回本地原始资料块 |

原仓库目录保持独立。LearnForge 的上游文件来自固定版本和本地快照，来源提交、原始与快照 SHA-256、许可证见 [上游清单](../upstream-manifest.json) 和 [贡献边界](../THIRD_PARTY.md)。保留文件多，不代表每个分支都经过真实模型联调。

这种方式能固定行为和适配内部接口，但需要我们主动跟踪上游修复。升级时应重新生成快照和来源清单、审查差异、执行协议与端到端测试。它没有自动继承原仓库未来的更新。
