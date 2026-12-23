# 第三方声明与致谢 / Third-party notices and acknowledgements

感谢下列作者、维护者和社区。项目的[定制 MIT-NC 许可](LICENSE)仅适用于 liu zeshun 的原创部分。第三方软件、模型、词表和文献保留各自的权利和许可。列出名称仅为注明来源，不表示合作或背书。

We thank the authors, maintainers and communities credited below. The [custom MIT-NC license](LICENSE) applies only to original work by liu zeshun. Third-party software, models, tokenizers and publications retain their own terms. Attribution implies no affiliation or endorsement.

## 分发范围 / Distribution

源码包、内嵌源码包的 Windows 桌面程序和 MCPB 启动包均不附带第三方安装包、运行时或模型文件。MCPB 连接已安装的服务。首次运行 `./full setup` 时，`tools/setup.sh` 按需从 APT 软件源、[PyPI](https://pypi.org/) 和下列模型仓库获取缺少的文件。若自行分发安装后的环境或模型，请逐项核对实际版本及其内含组件的许可，按要求保留版权、许可和 NOTICE 文件，并履行适用的源码提供义务。

The source archive, Windows app with embedded sources and MCPB launcher ship without third-party packages, runtimes or model files. MCPB connects to an existing installation. The first run of `./full setup` fetches missing files from configured APT repositories, PyPI and the model sources below. Before redistributing an installed environment or model, review the exact artifacts and their bundled components. Preserve required copyright, license and NOTICE files and meet any applicable source distribution obligations.

## 模型与词表 / Models and tokenizers

可选的离线讨论提炼使用 [Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct)（上游标注 Apache-2.0）及 [onnx-community 转换与词表](https://huggingface.co/onnx-community/Qwen2.5-1.5B-Instruct/tree/d54957e3af1be04546436e874a60fe386041b244)。启用者单独下载，程序包不含权重。请查阅上游许可和使用条件。

Optional local summarization downloads the pinned ONNX model and tokenizer separately. The original Qwen model is marked Apache-2.0. Consult the linked sources for the applicable terms.

感谢北京智源人工智能研究院（BAAI）与 [FlagEmbedding](https://github.com/FlagOpen/FlagEmbedding) 团队提供 BGE 系列模型，感谢 Xenova 发布 ONNX 转换版本。三份 BAAI 原模型卡均标注 MIT。下列 Xenova 转换版的模型卡注明了原模型，未另列许可证。本项目不为转换文件另行授权。

We thank the Beijing Academy of Artificial Intelligence (BAAI) and the FlagEmbedding team for BGE, and Xenova for the ONNX conversions. All three BAAI model cards list MIT. The pinned Xenova cards identify their base models and specify no separate license. This project grants no license to those files.

| 用途 / Use | BAAI 原模型 / Original | Xenova 转换修订 / ONNX revision |
| --- | --- | --- |
| 中文向量 / Chinese embeddings · 768 | [bge-base-zh-v1.5](https://huggingface.co/BAAI/bge-base-zh-v1.5) | [71e50dc](https://huggingface.co/Xenova/bge-base-zh-v1.5/blob/71e50dc531959f9e04ebf190ea25b00261a0a186/README.md) |
| 中文向量 / Chinese embeddings · 512 | [bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) | [75c43b0](https://huggingface.co/Xenova/bge-small-zh-v1.5/blob/75c43b069aac4d136ba6bc1122f995fedcfd2781/README.md) |
| 文本对精排 / Pair reranking | [bge-reranker-base](https://huggingface.co/BAAI/bge-reranker-base) | [280bcc2](https://huggingface.co/Xenova/bge-reranker-base/blob/280bcc27a84e0b898c251e06fddb25171bd9b101/README.md) |

`tools/get-model.sh` 从 Hugging Face 获取各修订的 `tokenizer.json` 和 `onnx/model_quantized.onnx`，必要时改用 [ModelScope](https://modelscope.cn/models) 的同名 Xenova 仓库。两个来源均按 `kb/model.py` 的 SHA-256 校验，推理时从本地加载。

The downloader fetches `tokenizer.json` and `onnx/model_quantized.onnx` from the pinned Hugging Face revisions, with the identically named Xenova repositories on ModelScope as a fallback. Both sources use the same SHA-256 checks in `kb/model.py`. Inference loads local files.

## 直接依赖 / Direct dependencies

| 上游与许可 / Upstream and license | 在本项目中的用途 / Role |
| --- | --- |
| [PostgreSQL 16, libpq](https://www.postgresql.org/about/licence/) · PostgreSQL License | 主档、全文检索与备份恢复 / Revision storage, full-text search, backup and restore |
| [pgvector](https://github.com/pgvector/pgvector/blob/master/LICENSE) · PostgreSQL License | 向量列和余弦距离 / Vector storage and cosine distance |
| [Psycopg](https://pypi.org/project/psycopg/3.2.9/) + [binary](https://pypi.org/project/psycopg-binary/3.2.9/) · LGPLv3 | Python 数据库连接 / PostgreSQL adapter for Python |
| [Jerry Liu & LlamaIndex contributors](https://github.com/run-llama/llama_index/blob/main/LICENSE) · MIT | 关键词与向量候选排序融合 / Fusion of keyword and vector rankings |
| [Hugging Face Tokenizers](https://github.com/huggingface/tokenizers/blob/v0.21.2/LICENSE) · Apache-2.0 | 文本及文本对分词 / Tokenization of texts and pairs |
| [Microsoft ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/v1.20.1/LICENSE) · MIT | CPU 编码与精排 / CPU inference for embedding and reranking |
| [NumPy](https://github.com/numpy/numpy/blob/v1.26.4/LICENSE.txt) · BSD-3-Clause | 模型输入和向量归一化 / Model inputs and vector normalization |

混合检索模块 `kb/llama_fusion.py` 将 PostgreSQL 筛选后的片段编号与分数交给 LlamaIndex Core 的 `QueryFusionRetriever`，使用 `RELATIVE_SCORE` 模式融合。单次查询使用本地 `MockLLM` 占位，不调用生成模型。

Hybrid retrieval passes filtered fragment IDs and scores to LlamaIndex Core’s `QueryFusionRetriever` in `RELATIVE_SCORE` mode. A single query uses a local `MockLLM` placeholder without calling a generative model.

## 方法与协议 / Methods and specifications

- Xiao et al., [C-Pack](https://arxiv.org/abs/2309.07597) · BGE 中文向量研究 / Research behind BGE Chinese embeddings.
- Cormack, Clarke & Buettcher, [Reciprocal Rank Fusion](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf) · `kb/retrieval.py` 中的变体以 10 为名次偏移量，按查询词覆盖率加权词法得分 / This variant uses a rank offset of 10 and weights the lexical contribution by query term coverage.
- Weinberger et al., [Feature Hashing for Large Scale Multitask Learning](https://arxiv.org/abs/0902.2206) · 无模型模式的带符号特征哈希 / Signed feature hashing in model-free mode.
- [JSON-RPC 2.0](https://www.jsonrpc.org/specification) · [MCP 2025-06-18 stdio](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) · [MCP tools](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) · `kb/mcp.py` 只读工具接口 / Read-only tool interface.
- [MCPB manifest 0.3](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md) · [MCP Registry package types](https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/package-types.mdx) · [Server schema 2025-12-11](https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json) · 启动包与登记格式 / Launcher packaging and registry formats.

## 宿主系统与测试 / Host system and testing

| 组件 / Component | 来源与适用范围 / Source and scope |
| --- | --- |
| Ubuntu 24.04 x86_64 | GNU Bash、Coreutils、tar、gzip、awk、[APT](https://github.com/Debian/apt/blob/main/COPYING)、[dpkg](https://packages.ubuntu.com/noble/dpkg) 和系统库按各软件包许可使用 / The shell, utilities and system libraries retain their package-specific terms. |
| [Python 3.12](https://docs.python.org/3.12/license.html) · PSF-2.0 / [pip](https://github.com/pypa/pip/blob/main/LICENSE.txt) · MIT | `venv`、安装和 `unittest` 测试 / Virtual environments, installation and unit tests |
| [curl](https://curl.se/docs/copyright.html) · curl / [systemd](https://github.com/systemd/systemd/blob/main/LICENSES/README.md) · LGPL-2.1-or-later¹ / [util-linux flock](https://github.com/util-linux/util-linux/blob/master/sys-utils/flock.c) · MIT | 模型下载、用户服务和进程锁 / Model downloads, user services and process locks |
| [OpenAI Codex CLI](https://github.com/openai/codex/blob/main/LICENSE) · Apache-2.0 | `tests/client.py` 可选的离线客户端测试，使用本机已有客户端 / Optional offline interoperability test with an existing local client |
| [MCPB CLI](https://github.com/modelcontextprotocol/mcpb/blob/main/LICENSE) / [MCP Registry publisher](https://github.com/modelcontextprotocol/registry/blob/main/LICENSE) | 可选的清单校验工具。代码许可按版本与贡献分别适用 MIT 或 Apache-2.0 / Optional manifest validators. Code terms vary by version and contribution under MIT or Apache-2.0. |
| Microsoft [WSL](https://learn.microsoft.com/en-us/windows/wsl/about), .NET Framework 4.8, [WPF](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/overview/), [JavaScriptSerializer](https://learn.microsoft.com/en-us/dotnet/api/system.web.script.serialization.javascriptserializer?view=netframework-4.8) | 可选 Windows 界面使用本机组件和[系统字体](https://learn.microsoft.com/en-us/typography/fonts/font-faq)，按各自条款使用 / The optional Windows UI uses host components and fonts under their respective terms. |

¹ systemd 主许可，个别文件另有规定。 / The primary systemd license has file-specific exceptions.

## 锁定的 Python 包 / Pinned Python distributions

下表列出两个锁文件中的直接和间接依赖，链接指向对应版本。许可按 wheel 元数据及其许可文件列示。二进制包内还可能有其他许可，尤其请查阅 NumPy 的 `LICENSE.txt`、ONNX Runtime 的 `ThirdPartyNotices.txt` 和 Psycopg binary 所含库的条款。APT 包的详细声明见 `runtime/usr/share/doc/<package>/copyright`。

These lists cover direct and transitive pins with links to each release. The license column summarizes wheel metadata and license files. Bundled libraries may carry additional terms. See NumPy’s `LICENSE.txt`, ONNX Runtime’s `ThirdPartyNotices.txt` and the libraries shipped in Psycopg binary. Extracted APT package notices are in `runtime/usr/share/doc/<package>/copyright`.

### `requirements-bge.lock` · 24

| 包与版本 / Package and version | 许可 / License |
| --- | --- |
| [certifi 2026.11.20](https://pypi.org/project/certifi/2026.11.20/) | MPL-2.0 |
| [charset-normalizer 3.5.3](https://pypi.org/project/charset-normalizer/3.5.3/) | MIT |
| [coloredlogs 15.0.1](https://pypi.org/project/coloredlogs/15.0.1/) | MIT |
| [filelock 4.7.0](https://pypi.org/project/filelock/4.7.0/) | MIT |
| [flatbuffers 26.12.11](https://pypi.org/project/flatbuffers/26.12.11/) | Apache-2.0 |
| [fsspec 2026.9.0](https://pypi.org/project/fsspec/2026.9.0/) | BSD-3-Clause |
| [hf-xet 1.8.2](https://pypi.org/project/hf-xet/1.8.2/) | Apache-2.0 |
| [huggingface_hub 0.36.2](https://pypi.org/project/huggingface_hub/0.36.2/) | Apache-2.0 |
| [humanfriendly 10.1](https://pypi.org/project/humanfriendly/10.1/) | MIT |
| [idna 3.22](https://pypi.org/project/idna/3.22/) | BSD-3-Clause |
| [mpmath 1.3.0](https://pypi.org/project/mpmath/1.3.0/) | BSD-3-Clause |
| [numpy 1.26.4](https://pypi.org/project/numpy/1.26.4/) | BSD-3-Clause |
| [onnxruntime 1.20.1](https://pypi.org/project/onnxruntime/1.20.1/) | MIT |
| [packaging 26.4](https://pypi.org/project/packaging/26.4/) | Apache-2.0 OR BSD-2-Clause |
| [protobuf 7.37.1](https://pypi.org/project/protobuf/7.37.1/) | BSD-3-Clause |
| [psycopg 3.2.9](https://pypi.org/project/psycopg/3.2.9/) | LGPLv3 |
| [psycopg-binary 3.2.9](https://pypi.org/project/psycopg-binary/3.2.9/) | LGPLv3 |
| [PyYAML 6.0.5](https://pypi.org/project/PyYAML/6.0.5/) | MIT |
| [requests 2.34.2](https://pypi.org/project/requests/2.34.2/) | Apache-2.0 |
| [sympy 1.14.0](https://pypi.org/project/sympy/1.14.0/) | BSD-3-Clause |
| [tokenizers 0.21.2](https://pypi.org/project/tokenizers/0.21.2/) | Apache-2.0 |
| [tqdm 4.70.2](https://pypi.org/project/tqdm/4.70.2/) | MPL-2.0 AND MIT |
| [typing_extensions 4.16.0](https://pypi.org/project/typing_extensions/4.16.0/) | PSF-2.0 |
| [urllib3 2.8.1](https://pypi.org/project/urllib3/2.8.1/) | MIT |

### `requirements-llamaindex.lock` · 51

| 包与版本 / Package and version | 许可 / License |
| --- | --- |
| [Deprecated 3.0.1](https://pypi.org/project/Deprecated/3.0.1/) | MIT |
| [Jinja2 3.1.6](https://pypi.org/project/Jinja2/3.1.6/) | BSD-3-Clause |
| [MarkupSafe 3.0.4](https://pypi.org/project/MarkupSafe/3.0.4/) | BSD-3-Clause |
| [SQLAlchemy 2.1.10](https://pypi.org/project/SQLAlchemy/2.1.10/) | MIT |
| [aiohappyeyeballs 2.7.1](https://pypi.org/project/aiohappyeyeballs/2.7.1/) | PSF-2.0 |
| [aiohttp 3.14.5](https://pypi.org/project/aiohttp/3.14.5/) | Apache-2.0 AND MIT |
| [aiosignal 1.4.0](https://pypi.org/project/aiosignal/1.4.0/) | Apache-2.0 |
| [aiosqlite 0.22.1](https://pypi.org/project/aiosqlite/0.22.1/) | MIT |
| [annotated-types 0.8.0](https://pypi.org/project/annotated-types/0.8.0/) | MIT |
| [anyio 4.16.0](https://pypi.org/project/anyio/4.16.0/) | MIT |
| [attrs 26.1.0](https://pypi.org/project/attrs/26.1.0/) | MIT |
| [banks 2.5.1](https://pypi.org/project/banks/2.5.1/) | MIT |
| [click 8.5.1](https://pypi.org/project/click/8.5.1/) | BSD-3-Clause |
| [cloudpickle 3.1.3](https://pypi.org/project/cloudpickle/3.1.3/) | BSD-3-Clause |
| [colorama 0.4.6](https://pypi.org/project/colorama/0.4.6/) | BSD-3-Clause |
| [dataclasses-json 0.6.7](https://pypi.org/project/dataclasses-json/0.6.7/) | MIT |
| [defusedxml 0.7.1](https://pypi.org/project/defusedxml/0.7.1/) | PSF-2.0 |
| [dirtyjson 1.0.8](https://pypi.org/project/dirtyjson/1.0.8/) | MIT OR AFL-2.1 |
| [filetype 1.2.0](https://pypi.org/project/filetype/1.2.0/) | MIT |
| [frozenlist 1.8.0](https://pypi.org/project/frozenlist/1.8.0/) | Apache-2.0 |
| [greenlet 3.5.6](https://pypi.org/project/greenlet/3.5.6/) | MIT AND PSF-2.0 |
| [griffe 2.4.1](https://pypi.org/project/griffe/2.4.1/) | ISC |
| [griffecli 2.4.1](https://pypi.org/project/griffecli/2.4.1/) | ISC |
| [griffelib 2.4.1](https://pypi.org/project/griffelib/2.4.1/) | ISC |
| [h11 0.16.0](https://pypi.org/project/h11/0.16.0/) | MIT |
| [httpcore 1.0.9](https://pypi.org/project/httpcore/1.0.9/) | BSD-3-Clause |
| [httpx 0.29.0](https://pypi.org/project/httpx/0.29.0/) | BSD-3-Clause |
| [joblib 1.6.0](https://pypi.org/project/joblib/1.6.0/) | BSD-3-Clause |
| [llama-index-core 0.14.26](https://pypi.org/project/llama-index-core/0.14.26/) | MIT |
| [llama-index-instrumentation 0.6.0](https://pypi.org/project/llama-index-instrumentation/0.6.0/) | MIT |
| [llama-index-workflows 2.26.1](https://pypi.org/project/llama-index-workflows/2.26.1/) | MIT |
| [marshmallow 3.26.2](https://pypi.org/project/marshmallow/3.26.2/) | MIT |
| [multidict 7.3.0](https://pypi.org/project/multidict/7.3.0/) | Apache-2.0 |
| [mypy_extensions 1.2.0](https://pypi.org/project/mypy_extensions/1.2.0/) | MIT |
| [nest-asyncio 1.6.0](https://pypi.org/project/nest-asyncio/1.6.0/) | BSD-2-Clause |
| [networkx 3.7](https://pypi.org/project/networkx/3.7/) | BSD-3-Clause |
| [nltk 3.10.4](https://pypi.org/project/nltk/3.10.4/) | Apache-2.0 |
| [pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/) | MIT-CMU |
| [platformdirs 4.16.0](https://pypi.org/project/platformdirs/4.16.0/) | MIT |
| [propcache 0.5.4](https://pypi.org/project/propcache/0.5.4/) | Apache-2.0 |
| [pydantic 2.14.4](https://pypi.org/project/pydantic/2.14.4/) | MIT |
| [pydantic_core 2.50.5](https://pypi.org/project/pydantic_core/2.50.5/) | MIT |
| [regex 2026.12.10](https://pypi.org/project/regex/2026.12.10/) | Apache-2.0 AND CNRI-Python |
| [setuptools 84.2.1](https://pypi.org/project/setuptools/84.2.1/) | MIT |
| [tenacity 9.2.1](https://pypi.org/project/tenacity/9.2.1/) | Apache-2.0 |
| [tiktoken 0.14.0](https://pypi.org/project/tiktoken/0.14.0/) | MIT |
| [tinytag 2.3.3](https://pypi.org/project/tinytag/2.3.3/) | MIT |
| [typing-inspect 0.9.0](https://pypi.org/project/typing-inspect/0.9.0/) | MIT |
| [typing-inspection 0.4.5](https://pypi.org/project/typing-inspection/0.4.5/) | MIT |
| [wrapt 2.5.2](https://pypi.org/project/wrapt/2.5.2/) | BSD-2-Clause |
| [yarl 1.25.1](https://pypi.org/project/yarl/1.25.1/) | Apache-2.0 |
