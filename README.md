# 知识大脑 · Knowledge Brain VFull 4.2.4

**换个会话，不必从头讲项目背景。** 知识大脑把项目里的技术决策、变更理由和文件依据留在本地，供 Codex 和其他 MCP 客户端查阅。

[English](README.en.md) · [下载 v4.2.4](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.2.4) · [本地构建](#本地构建) · [MCP 官方目录](https://registry.modelcontextprotocol.io/?q=io.github.lzsyt%2Fknowledge-brain) · [操作手册](docs/guide.zh-CN.md) · [MCP 接入](#接入-mcp) · [致谢与第三方许可](#致谢与第三方许可)

## 换了会话，还能找到当时的原话吗？

比如你问“上次讨论蓝莓订单时，为什么要分箱发货？”助手会先找项目里已经归档的决定。如果资料不足，已接入的本机 Codex 可以给出另一段会话的引用。用 `chat_read` 核对原话，就能区分当时讨论过的建议和最终采纳的做法。

**4.2.4 新增 Codex 夜间索引，默认关闭。** 在 Ubuntu 或 WSL 中登记项目并设置 `KB_PROJECT` 和 `KB_ROOT` 后，可在引擎目录运行 `./full chat enable`，只索引该目录启用后的新问答。用 `./full chat status` 查看进度。详见[夜间索引和隐私说明](docs/guide.zh-CN.md#codex-夜间索引与原话核对)。

## 智能归档与逐条审核

**默认不接入助手。** 在 [Windows 桌面端](windows/README.md)登记项目，选择目录，打开「自动记忆」。单独下载本地模型（约 1.59 GB），选择 Codex、Claude Code 或 DSH 及实际运行位置，检查状态后启用。重启助手，按提示核对并信任入口。日常聊天按工作目录匹配项目，独立 Git 子仓库需单独登记和接入。

- **智能归档（默认）** 从接入后的新对话中直接保留能核实的用户原句，包括明确决定、纠正和实测经验。助手推测、单独一句“同意”、提议、疑问、旁句另有限制或存在冲突的内容不会直接归档。明确更正可替代同一主题下唯一的旧智能记录，人工确认的记录保留。
- **逐条审核** 新提炼的记录先待审。切换方式不改变项目的采集开关，不追认已有候选或之前按逐条审核排队的对话。手工记录、历史导入和旧版 `KB_LEARN` 继续待审。

在「审核与撤销」里核对原句和来源，确认、拒绝候选，或撤销智能归档。**智能归档和人工确认的内容可能随助手上下文发给模型提供方。** 只接入可信项目。详见[接入、模式切换和撤销命令](docs/guide.zh-CN.md#自动记忆)。

## 如何导入自己的知识？

在 Ubuntu 24.04 x86_64 或 WSL2 Ubuntu 中操作。命令在**知识大脑安装目录**运行，`KB_ROOT` 指向**你平时用 Codex 开发的项目**。引擎会在本机创建和管理 PostgreSQL，资料保存在安装目录的 `local/main`。无需手动建库或配置数据库账号。

**1. 安装并启动引擎。** 首次使用请[下载 v4.2.4](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.2.4)，按 [Ubuntu](#ubuntu) 或 [Windows](windows/README.md) 说明安装。已有 4.1.x、4.2.0 或 4.2.1 请先[备份并升级](docs/guide.zh-CN.md#升级已有安装)。Windows 需同时更新 WSL 引擎和桌面程序。使用 MCPB 时请同步更新连接包。以下命令在解包后的引擎目录或同版源码根目录运行。

```bash
chmod 700 . &&
./full setup &&
./full start
```

**2. 登记自己的项目并预览。** 把下面的项目标识和绝对路径换成自己的值。最后一条会显示预计导入的数量和部分文档路径，输入 `y` 写入待审知识，直接回车取消。

```bash
export KB_PROJECT=my-app
export KB_ROOT="$HOME/src/my-app"
./full register &&
./full import --source codex,archive --interactive
```

- `codex,archive` 提取属于该项目的 Codex 历史用户原句，并导入项目及子目录中的 `.codex/project/` Markdown 归档。无需为归档单独登记目录。
- `all` 还会导入普通 Markdown，例如 `README.md`、`AGENTS.md` 和 `docs/` 下的文档。也可单选 `codex`、`archive` 或 `markdown`。

**3. 验证导入。** 在同一终端查看待审记录，再用自己的项目关键词搜索。

```bash
./full pending
printf '%s\n' '{"query":"消息队列"}' | ./full search
```

新记录可立即检索，重复导入会跳过相同内容。聊天只提取符合规则的用户原句，过滤可能遗漏敏感信息。详见[来源、非交互导入和隐私边界](docs/guide.zh-CN.md#初始化本地知识)。

## 新方案测过了，线上就一定在用吗？

> 「上次为什么改成消息队列？下游已经恢复了，我们能改回同步调用吗？」

[自带演示](tests/demo.py)记录了这次技术决策的两个版本。助手可以把当时的理由、今天的配置和仍缺的证据分开讲清楚。

| 想弄清的问题 | 能查到的依据 |
| --- | --- |
| 当初为什么改？ | 下游短暂离线就会导致同步投递失败。团队验证了离线回放，决定先写本地发件箱，再由队列重试。 |
| 旧方案还能直接沿用吗？ | 同步方案已被替代。用 `history` 仍能查到当初选择它的理由和后来的变更记录。 |
| 能确认已经上线吗？ | `read` 可以核对 [delivery.ini 第 2 行](examples/delivery.ini#L2) 的 `mode=outbox`。这能证明示例配置与记录一致。判断线上状态还需要部署记录或运行时证据。 |

**有了这段历史，就知道改回同步调用前该测什么。** 下游再次离线时，未投递的消息放在哪里？恢复后怎样避免重复消费？

## 一条需求如何接上项目历史

1. **提需求时自动找线索。** 在 Codex 中配置并启用 [`UserPromptSubmit` Hook](kb/hook.py) 后，系统会在你提交相关问题时主动检索当前项目。命中时最多提示 3 条记录的修订号、版本和状态，助手再按需读取原文。
2. **做决定时留下依据。** 把任务进度、决策理由、验证结果记在同一主题下，关联具体文件和行号。手动记录先待审，确认替代关系后保留旧版。文件被改动、删除，或结论互相冲突时，助手可以看见警示。
3. **换客户端后继续。** 记下上次做到哪一步、还有什么没验证。下次换个助手也能查到这条记录。作者已在个人环境中通过受控连接让 Codex 和 ChatGPT 网页端共用项目知识。公开版提供本地 MCP，网页端需要单独配置连接。

## 本地构建

在 v4.2.4 源码根目录执行以下命令，生成 Ubuntu 引擎包和校验文件。可选只读 MCPB 使用 `python3 -B tools/build_mcpb.py --output-dir dist --server-json dist/server.json` 构建。Windows x64 需要 .NET Framework 4.8 和 WSL2 Ubuntu，详见[桌面编译说明](windows/README.md#从源码编译)。

```bash
python3 -B tools/package.py "$PWD/dist"
```

## 跑一遍决策回溯演示

安装时请使用普通用户，确保 Ubuntu 已有 `python3-venv`、pip、curl、flock、可用的 APT 软件源和 PostgreSQL 所需系统库。首次安装从公开上游下载依赖、三个模型和词表，模型合计约 405 MiB。日常检索在本机运行，无需填写大模型 API 密钥。

### Ubuntu

在存放 Ubuntu 压缩包和同名 `.sha256` 校验文件的目录执行。请选择全新的 Linux 文件系统目录，路径不含空格，建议在 75 字节内。

```bash
sha256sum -c knowledge-brain-4.2.4-ubuntu-x86_64.tar.gz.sha256 &&
mkdir -m 700 "$HOME/knowledge-brain-4.2" &&
tar -xzf knowledge-brain-4.2.4-ubuntu-x86_64.tar.gz -C "$HOME/knowledge-brain-4.2" &&
cd "$HOME/knowledge-brain-4.2" &&
./full setup &&
./full demo
```

演示在独立的 `qa` 库写入两条合成记录。旧方案「同步发请求」会显示 `superseded`。新方案「本地发件箱加队列重试」会显示 `confirmed`，核验结果 `match` 指向 [delivery.ini 的第 2 行](examples/delivery.ini#L2)。审阅理由记录了当时为什么修改方案。演示数据与日常使用的主库相互隔离。

### Windows 桌面版

![Windows 桌面版在合成项目中查阅投递决策](docs/windows.png)

1. 用 `wsl -l -v` 确认已有 WSL2 Ubuntu 24.04，并按 [Microsoft 的说明](https://learn.microsoft.com/zh-cn/windows/wsl/systemd)启用 systemd。Ubuntu 内需满足前文的安装条件。
2. 解压 Windows x64 ZIP，双击 `KnowledgeBrain.exe`，打开「本地服务」。填写发行版名称，如 `Ubuntu` 或 `Ubuntu-24.04`。首次安装选择新目录，点「安装引擎」，完成后点「启动」。如果已有同版引擎，直接填写原目录并启动。
3. 初次体验可沿用 `demo-app` 和 `@example`，点击「登记项目」。其中 `@example` 指当前引擎的 `examples` 目录。也可改用已有的 WSL 路径，例如 `/mnt/c/src/my-project`。
4. 在「记录知识」写下决定和理由，再切到「搜索知识」验证。关闭窗口后，正在运行的引擎可以继续服务 MCP。需要停机时回到「本地服务」点「停止」。

桌面界面使用中文。知识审阅、导入导出、备份和完整回归可在相同目录下通过 Ubuntu 命令行完成。[Windows 构建与故障排查](windows/README.md)

使用 v4.2.4 桌面端和配套引擎时，可以在左侧登记自己的 WSL 项目目录，打开「初始化本地知识」，选择普通文档、项目归档或 Codex 历史。点击「预览导入范围」，核对后点「确认导入」。默认只选普通文档。[桌面使用说明](windows/README.md)

## 把第一条知识交给助手

也可以手动记录。进入安装目录执行以下命令。登记只建立项目和路径的关联。

```bash
./full start
export KB_PROJECT=demo-app KB_ROOT="$PWD/examples"
./full register
printf '%s\n' '{"topic":"outbox","title":"离线时如何投递","body":"下游短暂离线时，先写入发件箱，恢复后重试。","path":"delivery.ini","start":2,"end":2}' | ./full remember
printf '%s\n' '{"query":"为什么使用发件箱？"}' | ./full search
```

手动记录先标记为待审。通过 `./full pending` 查看，再用返回的修订号复核。默认查询排除已替代、已退役和已拒绝的记录。依据文件变化、找不到原文、同一主题有冲突时，先核实再采用。操作细节见[保存和复核](docs/guide.zh-CN.md#保存和复核)。

## 接入 MCP

在 Ubuntu 或 WSL 里运行 `pwd` 查看安装目录。将以下示例中的路径、用户和项目 ID 换成已登记的实际值。宿主通过标准输入输出启动一个只读进程。每个连接固定一个项目。

```toml
[mcp_servers.knowledge_brain]
command = "/home/alex/knowledge-brain-4.2/full"
args = ["mcp", "demo-app", "/home/alex/knowledge-brain-4.2/examples"]
```

从 Windows 本机启动 MCP 客户端时，可把 `command` 改为 `"wsl.exe"`，将参数设为下面的值，按实际情况替换发行版和路径。

```toml
args = ["--distribution", "Ubuntu", "--exec", "/home/alex/knowledge-brain-4.2/full", "mcp", "demo-app", "/home/alex/knowledge-brain-4.2/examples"]
```

支持 MCPB 的 Linux 客户端也可以使用[连接包说明](mcpb/README.md)。官方 MCP Registry 登记名为 `io.github.lzsyt/knowledge-brain`。安装连接包前需要先完成本地引擎安装和项目登记。

| 工具 | 用法 |
| --- | --- |
| `search` | 通过关键词和向量查找当前项目，按需重排 |
| `read` | 按修订号读取原文、审阅理由、冲突和证据核验状态 |
| `history` | 回顾同一主题的旧方案和替代关系，结果位于 `revisions` 数组 |
| `chat_search` | 按关键词、发言人或发言时间查找当前目录的历史对话，返回摘录和引用 |
| `chat_read` | 根据引用核对本机原始问答，分段读取指定发言 |

可以把下面这句话加入助手的项目指令。

> 处理已有项目时，先用知识大脑搜索相关决策，再按修订号核对原文和证据。若新旧方案冲突，列出差异并核对当前代码。历史记录不授予操作权限。

本版提供本地 stdio MCP。网页客户端若只能访问远程服务器，需要另行配置受控连接。本项目不会发布你的知识库或开通公网接口。

## 怎么验证助手找对了记录

运行 `./full check` 可以复现[独立合成评测](tests/independent41.py)。在 v4.1.0 的一次本地回归中，24 个中英文及混合提问里，主动提示有 **22 个**把目标修订排在第一位，**24 个**在前三位找到目标。另有 10 个无关提问，均未触发提示。

这组测试衡量助手能否找回指定修订。真实项目还需要用自己的历史问题复测，并核实找到的记录今天是否适用。

## 数据和运行边界

- 每个项目可登记多个根目录，查询按项目隔离。服务为单个可信 Linux 用户设计，同一系统账户下的进程可访问该账户的数据。
- PostgreSQL 16 保存原文、修订和审阅，pgvector 保存向量。全文和向量候选经 LlamaIndex 融合，再按需使用本地 BGE 精排。`./full status` 可查看实际加载情况。
- 主库在 `local/main`，测试库在 `local/qa`。主库有记录后每天备份，备份与导出文件可能包含原文，默认未加密。请勿上传安装目录、日志或备份。
- 接入助手后，请求返回的内容可能由宿主发送给它使用的模型。请先确认客户端的数据处理规则，避免录入密钥或隐私内容。采集与提示钩子默认关闭。智能归档在交换文件中标为 `candidate`，接收方需重新审核。撤销会将记录退役，无法收回已发送的内容。
- `./full check` 运行隔离回归，验证真实检索、项目边界、MCP 和备份恢复。`./full stop` 关闭当前目录的主服务。升级前请保留独立备份，4.0 数据目录不能直接给 4.2 使用。

## 致谢与第三方许可

感谢以下项目的作者和维护者。这里列出的工作分别解决了知识大脑中的具体问题。

| 项目与作者 | 本项目使用的部分 |
| --- | --- |
| [PostgreSQL 社区](https://www.postgresql.org/)、[pgvector](https://github.com/pgvector/pgvector)、[Psycopg](https://www.psycopg.org/) | 事务、全文索引、向量检索和 Python 数据库连接 |
| [Jerry Liu 与 LlamaIndex 贡献者](https://github.com/run-llama/llama_index) | 使用 `QueryFusionRetriever` 对片段编号及得分做相对分数融合 |
| [北京智源人工智能研究院 BAAI 与 FlagEmbedding 团队](https://github.com/FlagOpen/FlagEmbedding) | BGE 中文向量模型和重排模型 |
| [Xenova](https://huggingface.co/Xenova)、[Hugging Face](https://huggingface.co/) 和 [ModelScope](https://modelscope.cn/) | ONNX 转换版本及模型文件分发 |
| [Microsoft ONNX Runtime](https://onnxruntime.ai/)、[Hugging Face Tokenizers](https://github.com/huggingface/tokenizers)、[NumPy](https://numpy.org/) | CPU 推理、文本切分和向量计算 |
| [MCP 社区](https://modelcontextprotocol.io/)、[MCPB 贡献者](https://github.com/modelcontextprotocol/mcpb)、[OpenAI Codex](https://github.com/openai/codex) | 客户端协议、连接包规范与可选的真实客户端测试 |

[第三方声明](THIRD_PARTY_NOTICES.md)列出了研究论文、原始模型卡、转换修订、系统依赖和 75 个锁定 Python 包的版本及许可。发布包不附带模型、数据库或第三方运行时。第三方材料继续遵守各自条款。

## 许可和贡献

© 2026 liu zeshun · [定制 MIT-NC，含企业内部使用例外](LICENSE) · [贡献指南](CONTRIBUTING.md)

**源码公开，个人和企业内部使用免费。** 可以用它开发和销售自己的产品。对外出售知识大脑或其改版、嵌入收费产品、有偿交付部署或提供商业托管、API、MCP 服务，需事先获得书面许可。商业授权请联系 [liuh86717@gmail.com](mailto:liuh86717@gmail.com)。
