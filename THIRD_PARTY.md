# 上游复用与个人贡献边界

本项目基于两个本地 MIT 项目中的源代码快照，原仓库保持不变。快照包含本地已有改动，因此不将这些改动认领为本项目新贡献。

| 来源 | 基线提交 | 复用内容 |
| --- | --- | --- |
| HKUDS/nanobot | `c15f63a3` | AgentRunner、Hook、Tool/Registry、Provider 协议、MessageBus、飞书适配器及必要工具函数 |
| HKUDS/RAG-Anything | `0ef67b4` | 22 个 Python 源文件，涵盖多模态解析、处理、索引、查询与状态管理 |

完整提交与每个原文件、快照文件的 SHA-256 见 [upstream-manifest.json](upstream-manifest.json)。许可证保存在相应 `_vendor` 目录。本项目自己的代码采用 MIT。

## 集成方式

- nanobot：保留真实 Agent Runner 与飞书协议实现，置于 `learnforge._vendor.nanobot` 命名空间。以 LearnForge 的最小配置与媒体路径模块替换上游的全量配置；没有复制原仓库的 API Key、`.env` 或运行时数据。
- RAG-Anything：置于 `learnforge._vendor.raganything`，仅替换内部绝对导入并移除修改 `sys.path` 的代码。由 `Documents` 创建独立实例、接入模型路由、提取原始块并在任务结束后关闭存储。可选依赖在 `rag` extra 中。
- 没有复制 nanobot 的 AgentLoop；直接使用 AgentRunner，因此原 AgentLoop 未传 Hook 的缺陷不进入 LearnForge 执行链路。

## LearnForge 新增实现

SQLite 持久化队列与租约、消息 Inbox/Outbox、飞书原始事件落盘、按任务的模型预算与角色路由、资料块与代码符号索引、FTS5/符号/可选向量融合检索、Python 静态调用图与受限结构扩展、语义指纹与变更影响追踪、带精确引句的方法约束、资料与代码关联记录、Git 工作区与候选提交、固定命令及操作者行为验收、已有测试完整性保护、学习上下文与引用校验、失效关联检测、符号级分级检索评测、可复现演示与测试。

实际导入方式、已启用能力与未接入的原项目能力见 [源码集成说明](docs/integration.md)。
