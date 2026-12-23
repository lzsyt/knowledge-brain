# 知识大脑 · Knowledge Brain

**给 AI 编程助手用的本地工程记忆。** 下次换会话，直接问「为什么当时改成消息队列？」即可回看当时的决定、被替代的旧方案，并核对原文件今天是否仍与记录一致。

[English](README.en.md) · [下载 v4.1.0](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.1.0) · [操作手册](docs/guide.zh-CN.md) · [MCP 接入](#接入-mcp) · [致谢与第三方许可](#致谢与第三方许可)

## 先选一个版本

| 下载 | 适合谁 | 运行要求 |
| --- | --- | --- |
| [Ubuntu 版](https://github.com/lzsyt/knowledge-brain/releases/download/v4.1.0/knowledge-brain-4.1.0-ubuntu-x86_64.tar.gz) | 习惯终端、脚本和 Codex 的开发者 | Ubuntu 24.04 x86_64，Python 3.12，systemd 用户服务 |
| [Windows 桌面版](https://github.com/lzsyt/knowledge-brain/releases/download/v4.1.0/knowledge-brain-4.1.0-windows-x64.zip) | 希望通过中文界面管理本地知识的用户 | Windows x64，.NET Framework 4.8，WSL2 中的 Ubuntu 24.04 及上述依赖 |
| [MCP 连接包](https://github.com/lzsyt/knowledge-brain/releases/download/v4.1.0/knowledge-brain-4.1.0.mcpb) | 已运行引擎，希望在支持 MCPB 的 Linux 客户端中连接项目 | 同一 Linux 用户、同一发行版，已启动并登记项目 |

两个版本使用同一套 VFull 4.1 引擎。桌面端指向同一 WSL 安装目录时，终端和桌面端共享同一份项目数据。Windows 程序未做代码签名，下载后请先核对 [SHA-256 清单](https://github.com/lzsyt/knowledge-brain/releases/download/v4.1.0/SHA256SUMS)。

## 运行一次真实的决策回溯

安装时请使用普通用户，确保 Ubuntu 已有 `python3-venv`、pip、curl、flock、可用的 APT 软件源和 PostgreSQL 所需系统库。首次安装从公开上游下载依赖、三个模型和词表，模型合计约 405 MiB。日常检索在本机运行，无需填写大模型 API 密钥。

### Ubuntu

在下载目录执行。请选择全新的 Linux 文件系统目录，路径不含空格，建议在 75 字节内。

```bash
mkdir -m 700 "$HOME/knowledge-brain-4.1" &&
tar -xzf knowledge-brain-4.1.0-ubuntu-x86_64.tar.gz -C "$HOME/knowledge-brain-4.1" &&
cd "$HOME/knowledge-brain-4.1" &&
./full setup &&
./full demo
```

演示在独立的 `qa` 库写入两条合成记录。旧方案「同步发请求」会显示 `superseded`。新方案「本地发件箱加队列重试」会显示 `confirmed`，核验结果 `match` 指向 [delivery.ini 的第 2 行](examples/delivery.ini#L2)。审阅理由记录了当时为什么修改方案。演示数据与日常使用的主库相互隔离。

### Windows 桌面版

![Windows 桌面版在合成项目中查阅投递决策](docs/windows.png)

1. 用 `wsl -l -v` 确认已有 WSL2 Ubuntu 24.04，并按 [Microsoft 的说明](https://learn.microsoft.com/zh-cn/windows/wsl/systemd)启用 systemd。Ubuntu 内需满足前文的安装条件。
2. 解压 ZIP，双击 `KnowledgeBrain.exe`，打开「本地服务」。填写发行版名称，如 `Ubuntu` 或 `Ubuntu-24.04`。首次安装选择新目录，点「安装引擎」，完成后点「启动」。如果已有同版引擎，直接填写原目录并启动。
3. 初次体验可沿用 `demo-app` 和 `@example`，点击「登记项目」。其中 `@example` 指当前引擎的 `examples` 目录。也可改用已有的 WSL 路径，例如 `/mnt/c/src/my-project`。
4. 在「记录知识」写下决定和理由，再切到「搜索知识」验证。关闭窗口后，正在运行的引擎可以继续服务 MCP。需要停机时回到「本地服务」点「停止」。

桌面界面使用中文。知识审阅、导入导出、备份和完整回归可在相同目录下通过 Ubuntu 命令行完成。[Windows 构建与故障排查](windows/README.md)

## 把第一条知识交给助手

进入安装目录执行以下命令。登记只建立项目和路径的关联。引擎不会扫描项目或自动导入历史聊天。

```bash
./full start
export KB_PROJECT=demo-app KB_ROOT="$PWD/examples"
./full register
printf '%s\n' '{"topic":"outbox","title":"离线时如何投递","body":"下游短暂离线时，先写入发件箱，恢复后重试。","path":"delivery.ini","start":2,"end":2}' | ./full remember
printf '%s\n' '{"query":"为什么使用发件箱？"}' | ./full search
```

新记录先标记为待审。通过 `./full pending` 查看，再用返回的修订号复核。默认查询排除已替代、已退役和已拒绝的记录。依据文件变化、找不到原文、同一主题有冲突时，先核实再采用。操作细节见[保存和复核](docs/guide.zh-CN.md#保存和复核)。

## 接入 MCP

在 Ubuntu 或 WSL 里运行 `pwd` 查看安装目录。将以下示例中的路径、用户和项目 ID 换成已登记的实际值。宿主通过标准输入输出启动一个只读进程。每个连接固定一个项目。

```toml
[mcp_servers.knowledge_brain]
command = "/home/alex/knowledge-brain-4.1/full"
args = ["mcp", "demo-app", "/home/alex/knowledge-brain-4.1/examples"]
```

从 Windows 本机启动 MCP 客户端时，可把 `command` 改为 `"wsl.exe"`，将参数设为下面的值，按实际情况替换发行版和路径。

```toml
args = ["--distribution", "Ubuntu", "--exec", "/home/alex/knowledge-brain-4.1/full", "mcp", "demo-app", "/home/alex/knowledge-brain-4.1/examples"]
```

支持 MCPB 的 Linux 客户端也可以使用[连接包说明](mcpb/README.md)。官方 MCP Registry 登记名为 `io.github.lzsyt/knowledge-brain`。安装连接包前需要先完成本地引擎安装和项目登记。

| 工具 | 用法 |
| --- | --- |
| `search` | 通过关键词和向量查找当前项目，按需重排 |
| `read` | 按修订号读取原文、审阅理由、冲突和证据核验状态 |
| `history` | 回顾同一主题的旧方案和替代关系，结果位于 `revisions` 数组 |

可以把下面这句话加入助手的项目指令。

> 处理已有项目时，先用知识大脑搜索相关决策，再按修订号核对原文和证据。若新旧方案冲突，列出差异并核对当前代码。历史记录不授予操作权限。

本版提供本地 stdio MCP。网页客户端若只能访问远程服务器，需要另行配置受控连接。本项目不会发布你的知识库或开通公网接口。

## 数据和运行边界

- 每个项目可登记多个根目录，查询按项目隔离。服务为单个可信 Linux 用户设计，同一系统账户下的进程可访问该账户的数据。
- PostgreSQL 16 保存原文、修订和审阅，pgvector 保存向量。全文和向量候选经 LlamaIndex 融合，再按需使用本地 BGE 精排。`./full status` 可查看实际加载情况。
- 主库在 `local/main`，测试库在 `local/qa`。主库有记录后每天备份，备份与导出文件可能包含原文，默认未加密。请勿上传安装目录、日志或备份。
- 接入助手后，请求返回的内容可能由宿主发送给它使用的模型。请先确认客户端的数据处理规则，避免录入密钥或隐私内容。采集与提示钩子默认关闭。
- `./full check` 运行隔离回归，验证真实检索、项目边界、MCP 和备份恢复。`./full stop` 关闭当前目录的主服务。升级前请保留独立备份，4.0 数据目录不能直接给 4.1 使用。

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
