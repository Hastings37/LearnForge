# PEP 618 与 more-itertools 真实仓库试点

试点把公开规范中的设计应用到真实仓库的历史版本，目标是为 `chunked` 增加可选严格模式。启用后先惰性产生完整批次，消费到不足一批时抛出 `ValueError`。默认行为继续返回列表批次，并允许短尾批次。资料是 PEP 618 的节选和摘要，试点目标另行说明如何把 `zip` 的设计适配到 `chunked`。 [PEP 618 规范](https://peps.python.org/pep-0618/#specification)

| 角色 | 固定版本 |
| --- | --- |
| LearnForge 可修改的基线 | `more-itertools` 8.5.0，`88819736f52dde20a7c570c84c84f7b3987114f3` |
| 校验探针的已知上游参考 | `more-itertools` 8.6.0，`4d2e1db8eced66fa797832b2b2d720b4f6ae6483` |

两个版本各自使用浅克隆，下载后校对提交。LearnForge 为基线注册项目，模型的代码工具只访问该仓库的候选 worktree。8.6.0 下载到相邻的参考目录，供操作者校验验收清单。上游已经发布此功能，因此试点是历史重放，模型有可能在训练中见过相关代码。其价值是验证真实代码与资料的工作流，泛化还要用独立案例衡量。 [上游版本历史](https://more-itertools.readthedocs.io/en/stable/versions.html#id174)

## 先验证测试与探针

```bash
uv run learnforge pilot prepare
uv run learnforge pilot verify
```

首次下载需要 GitHub 网络连接。默认执行器使用已构建的 `learnforge-runner:local` 镜像，测试容器关闭网络。项目名称为 `pilot-chunked-strict`。重复准备会校验已有项目和仓库版本，工作树有修改时会退出并保留文件。

| 独立探针 | 8.5.0 的期望 | 已知上游 8.6.0 的期望 |
| --- | --- | --- |
| `strict_incomplete_tail` | 失败 | 完整首批先返回，下一批触发 `ValueError` |
| `strict_complete_and_empty` | 失败 | 整除和空输入正常完成 |
| `default_lists_and_laziness` | 通过 | 默认批次结构、短尾与惰性保持 |

两个版本还分别执行原仓库的 `unittest` 测试。探针从服务端清单传入，验证实际导入的是各自工作区代码。报告写到 `LF_HOME/pilots/pilot-chunked-strict/preflight.json`，记录基线、参考提交、资料和验收清单摘要及每例结果。预检报告中的 `behavior_verified` 描述已知上游参考在这些探针上的结果。

实测在无网络 Docker 执行器中，8.5.0 的 505 项原仓库测试和 8.6.0 的 525 项原仓库测试分别通过。两个目标探针在基线未通过、在已知上游参考通过。默认行为探针在两个版本均通过。

## 用自己的模型从 CLI 跑一次

在本地 `.env` 中配置 `LF_CHAT_BASE_URL`、`LF_CHAT_MODEL`、`LF_CHAT_API_KEY`。编码端点可继承 CHAT，或者用 `LF_CODER_*` 指定支持工具调用的另一个模型。运行后使用以下命令提交、处理和查看属于试点的任务。

DeepSeek V4.1 Flash 在官方 API 使用 `https://api.deepseek.com` 和模型 ID `deepseek-flash`。设 `LF_CHAT_THINKING=disabled` 可使用非思考模式做工具调用联调。也可以将密钥放在 Linux 用户目录中权限为 `600` 的文件，用 `LF_CHAT_API_KEY_FILE` 指定路径。 [DeepSeek 模型文档](https://api-docs.deepseek.com/quick_start/pricing/) · [工具调用文档](https://api-docs.deepseek.com/guides/tool_calls/)

```bash
uv run learnforge doctor
uv run learnforge pilot submit
uv run learnforge worker --once --task <任务ID>
uv run learnforge status <任务ID> --events
uv run learnforge review <任务ID>
```

将 `<任务ID>` 替换为提交输出中的 ID。若飞书服务的 Worker 已领取任务，使用状态命令观察该任务即可。每次重放从固定基线开始，候选留在独立 Git 分支。成功后查看 `patch.diff`、`method-contracts.json`、`verification.json` 和 `budget.json`。失败时用阶段和产物区分模型协议、关联计划、工具执行、已有测试和独立验收问题。

目标源码约 107 KB。编码工具可按行读取限定符号附近的代码，再通过 `replace_text` 提交唯一原片段和替换片段。哈希仍覆盖整个文件，原片段找不到、存在多个匹配或文件内容变化时会拒绝写入。

## 使用飞书复跑同一目标

完成模型配置和 [飞书应用配置](feishu.md) 后启动 `uv run learnforge feishu`。在授权会话里执行 `/use pilot-chunked-strict`，上传 `pilot prepare` 输出的 `attachment`（即 [PEP 618 节选](../src/learnforge/fixtures/pep618_excerpt.md)），使用输出的 `goal` 作为 `/improve` 的参数。结果可用 `/review 任务ID` 查看。这个步骤覆盖真实附件下载、任务接收和飞书回执。

提交修改前可以发送 `/code chunked`，查看基线实现和对应提交号。`/code more_itertools/more.py:119-125` 再读取指定范围。任务完成后发送 `/diff 任务ID` 查看候选补丁，使用 `/review 任务ID` 核对原有测试和独立探针的前后结果。

建议记录任务 ID、模型名、代码和清单版本、单个验收结果、耗时与预算使用。真实模型结果和上游参考结果应各自归档，供以后设计任务级对照实验。

## Embedding 对照

本试点使用百炼 `qwen3.7-text-embedding`。北京工作空间的兼容接口基础地址采用 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，LearnForge 会追加 `/embeddings`。用户 SDK 示例所用的 `/api/v1` 是 DashScope 原生接口。试点实际返回 1,024 维浮点向量，密钥可通过 `LF_EMBED_API_KEY_FILE` 在本地加载。 [百炼同步向量接口](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api/)

对照使用同一份索引和同一组人工标注。结构检索保留 BM25、符号和调用图证据，实验组增加向量召回。批量构建向量独立于改码任务预算，查询接口失败或向量不兼容时保留原有检索信号。可以用 `LF_EMBED_RETRIEVAL=off` 强制使用不带向量的路径。

```bash
uv run learnforge embed-index pilot-chunked-strict
uv run learnforge evaluate pilot-chunked-strict benchmarks/pilot_embedding_cases.json --compare-embeddings --k 5
```

开发集门槛是 Recall@5、nDCG@5 均不退化，标记为关键的检索题没有召回损失。正式启用还需用真实模型生成候选，跑已有测试和独立行为探针。

## 查询翻译对照

给 8 个代码定位意图各编写中文、中英混合、英文三个版本，合计 24 条，共享意图内的人工标注。三组运行固定的原文索引、Qwen 向量模型、BM25、符号与调用图规则。方案分别使用原始查询、翻译后的查询、原文和译文各检索一次后用 RRF 合并。英文问题直接沿用原查询，作为一致性检查。三个方案最终都只评价前 5 个结果。

中文和混合问题由 CPU 上的 Marian 模型生成译文。脚本针对反引号标记的代码或由 `$` 包裹的公式检查字面值，缺失时追加给检索器，并在快照记录恢复项。快照记录模型版本和标注集 SHA-256。以下命令可使用已提交的译文复跑，查询向量由已配置的百炼接口重新生成。 [Marian 中译英模型](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en)

```bash
uv run learnforge evaluate pilot-chunked-strict benchmarks/pilot_translation_cases.json \
  --compare-translation benchmarks/results/pilot-translation-queries.json --k 5
```

如需生成新快照，在单独的 Python 环境中安装 PyTorch 2.7+、Transformers 4.57、SentencePiece 和 sacremoses，再执行下述命令。模型会缓存到 Hugging Face 目录。生成与向量批请求的耗时和本地排序耗时分别记录，单次批处理数据适用于复核实验过程。

```bash
python benchmarks/translate_queries.py benchmarks/pilot_translation_cases.json \
  benchmarks/results/pilot-translation-queries.json
```
