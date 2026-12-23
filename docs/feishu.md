# 飞书接入与日常使用

## 服务端

1. `uv sync --extra feishu --extra dev`。
2. 在飞书开放平台创建企业自建应用，开启机器人能力。
3. 首次单聊试点开通 `im:message.p2p_msg:readonly` 和 `im:message:send_as_bot`。下载用户发送的 PDF 时，可以开通消息资源接口接受的 `im:message:readonly` 权限。群聊中 @ 机器人需要 `im:message.group_at_msg:readonly`。
4. 在 `.env` 设置 `LF_FEISHU_APP_ID` 和 `LF_FEISHU_APP_SECRET_FILE`，后者指向仅服务账号可以读取的本地密钥文件。也可通过环境变量 `LF_FEISHU_APP_SECRET` 注入。
5. 用 `LF_FEISHU_ALLOW_FROM` 填写同一应用下允许使用的账号 `open_id`，多个值以逗号分隔。白名单为空时正式服务拒绝启动。 [飞书 Open ID 文档](https://open.feishu.cn/document/home/user-identity-introduction/open-id)
6. 在服务端注册项目，启动 `uv run learnforge feishu`。保持进程在线，在「事件与回调」选择长连接并订阅 `im.message.receive_v1`，发布应用版本并将试点账号纳入可用范围。

长连接无需公网回调地址，但服务端需要能访问飞书。手机只是入口；电脑休眠或服务停止后不能继续计算。生产常驻可放在持续在线的主机上，挂载持久数据目录。

在 WSL 中部署时，可以通过 `LF_DB_PATH` 将 SQLite 文件保存在 Linux 文件系统。`LF_HOME` 继续定位附件、代码工作区和任务产物。迁移已有数据库时，先停止 Worker 和飞书服务，再使用 SQLite 备份接口复制数据库并验证完整性，再更新 `LF_DB_PATH`。

[长连接接收事件](https://open.feishu.cn/document/ukTMukTMukTM/uYDNxYjL2QTM24iN0EjN/event-subscription-configure-) · [接收消息](https://open.feishu.cn/document/server-docs/im-v1/message/events/receive) · [发送消息](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/im-v1/message/create) · [获取消息资源](https://open.feishu.cn/document/server-docs/im-v1/message/get-2) · [机器人权限列表](https://open.feishu.cn/document/develop-robots/add-bot-to-external-group?lang=zh-CN)

客户端提示「这个 App 现在无法使用」且机器人信息接口返回 `11205 app do not have bot` 时，在开放平台添加或启用「机器人」能力。发布含机器人能力的版本并确认账号在可用范围内，随后用 `/projects` 验证事件和回执。 [机器人使用指南](https://open.feishu.cn/document/client-docs/bot-v3/how-to-use-bot-in-feishu) · [自建应用发布与审核](https://open.feishu.cn/document/best-practices/intro-to-custom-app-review)

收到附件事件后，如果下载接口返回 `99991672`，按接口报错检查使用应用身份开通的权限，并发布权限变更。可用 `im:message:readonly` 满足本次 PDF 下载所需权限。机器人会回传附件下载失败提示，权限生效后可以重发文件。 [获取消息资源](https://open.feishu.cn/document/server-docs/im-v1/message/get-2)

## 项目注册

项目必须已经有 Git 提交。改码任务要求目标仓库处于干净状态，索引和实现均基于这个提交。

```bash
uv run learnforge project-add my-project /absolute/repo \
  --check '["python3","-m","unittest","discover","-s","tests"]' \
  --editable '*.py' --editable '*.md'
```

可重复指定 `--check`，每个值都是 JSON argv 数组，不会交给 Shell 解析。检查需要额外库时，扩展 `Dockerfile.runner` 并重建镜像；容器运行阶段不下载依赖。测试命令、编辑范围和仓库路径只在服务端配置，聊天消息不能修改这些策略。

LearnForge 自身也可作为目标，先构建检查镜像，再注册：

```bash
docker build -f Dockerfile.runner -t learnforge-runner:local .
uv run learnforge project-add learnforge ~/projects/LearnForge \
  --check '["python3","-m","pytest","-q","-p","no:cacheprovider"]' \
  --editable 'src/learnforge/retrieval.py' --editable 'tests/test_retrieval_*.py'
```

镜像内已安装本项目测试依赖和 Git，`PYTHONPATH=/workspace/src` 确保测试执行候选工作区代码。增加其他仓库的依赖仍需扩展镜像。服务进程推荐在宿主机运行；另附的 `Dockerfile` 是面向受信任仓库的进程镜像，使用容器内本地执行模式，不在服务容器中嵌套 Docker。

## 手机侧操作

```text
/projects
/use my-project
（发送 PDF 或 Markdown 附件）
/ask 这篇报告的方法有哪些适用条件？
/code more_itertools.more.chunked
/code more_itertools/more.py:1-40
/improve 根据报告实现一个最小可验证的改进，并保留现有功能
/status
/status 任务ID
/review 任务ID
/diff 任务ID
/learn 解释这次改进的原理和代码，给我一个练习
/maintain
/cancel 任务ID
```

附件也可与 `/improve` 文本一起发送。图像需要视觉端点。可接受最大 25 MiB 的归档文件；消息资源下载还受平台和 SDK 限制。

`/code` 从所选仓库的当前 Git 提交读取源码，返回文件路径、行号和提交号。可以使用 Python 函数名、类名、限定名或仓库相对路径。一个名称有多个匹配时会返回可用的行范围。每条回执最多展示 60 行，后续行可继续按范围查询。

`/review` 汇总本人改码任务的基线、候选提交、常规检查、行为探针和静态影响范围。失败任务也可查看已生成的阶段记录和差异。处于排队状态的任务可立即取消。运行中的任务先记录取消请求，Worker 在停止后写入最终状态。终态和最终通知在同一个数据库事务中写入，飞书投递随后重试。

绑定与任务权限使用 `channel + sender_id + chat_id`，不同会话不会自动共享学习记录。第一版不支持跨平台自动认定相同用户。群聊采用 @机器人 才响应的策略，整个部署仍由操作者的白名单控制。

## 模型与多模态

`.env.example` 中 `LF_CHAT_*` 用于规划和讲解；`LF_CODER_*` 未填写时继承 CHAT；VISION 和 EMBED 必须显式配置。各角色可指向不同 OpenAI-compatible 服务。本版提供角色路由与同端点瞬时错误重试，未实现跨供应商自动故障转移。

基础模式支持文本、Markdown、可提取文字的 PDF、视觉模型图片讲解，以及预解析 content-list JSON。要使用 MinerU 和图谱融合：

```bash
uv sync --extra feishu --extra rag --extra dev
# .env: LF_DOCUMENT_BACKEND=raganything，并填写 CHAT / EMBED / 可选 VISION
```

首次使用 MinerU 还可能需要下载模型及相应硬件环境。大型文档的图谱构建会触发多次模型调用，应按预算调整 `LF_MAX_MODEL_CALLS` 与 `LF_MAX_OUTPUT_TOKENS`。先用短文档确认接口兼容。

本实现不会扫描原项目的密钥配置。未提供真实飞书凭证时，离线测试只能验证事件与任务逻辑，无法证明账号权限、附件接收和消息回传已在飞书生产环境成功。
