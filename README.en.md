# Knowledge Brain · VFull 4.2

**Pick up the next coding session where the last one left off.** Knowledge Brain keeps decisions, review notes and file references on your machine. Codex and other MCP clients can look them up across sessions.

[中文](README.md) · [Download v4.2.0](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.2.0) · [Official MCP Registry](https://registry.modelcontextprotocol.io/?q=io.github.lzsyt%2Fknowledge-brain) · [MCP bundle](mcpb/README.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

## Automatic memory in 4.2.0

Register a project, choose its directory, open **自动记忆**, download the optional local model (about 1.59 GB), select Codex, Claude Code or DSH and check the connection before enabling it. Restart the client and review any trust prompt. On Ubuntu, run `bash tools/get-summary-model.sh` after setup. With the registered project and root exported as shown below, run `printf '%s\n' '{"action":"enable","client":"codex","target":"wsl"}' | ./full auto`. Replace `enable` with `disable` to disconnect. See the [guide](docs/guide.zh-CN.md#自动记忆).

New user prompts and final replies are paired locally. Review each proposed decision and its supporting excerpts separately in **审核候选**. Register and connect nested Git repositories individually. Other connected assistants can receive relevant confirmed excerpts. Connect trusted projects only. Clients may send these excerpts to their providers. Capture starts only after opt-in. The project picker shows active and pending counts. You can pause capture for an entire project while keeping recall. Each assistant uses its actual working directory regardless of your selection in the management window.

## Import your project knowledge

On Ubuntu 24.04 x86_64 or Ubuntu in WSL2, run these commands in the **Knowledge Brain installation directory**. Set `KB_ROOT` to **your own project**, where you use Codex. The engine manages a private PostgreSQL instance and keeps its data under `local/main` in that directory. No separate database account is required.

**1. Update and start the engine.** Choose your installation method.

- **Windows** users can use the [desktop interface](#windows-desktop). If you have v4.1.x, [upgrade the WSL engine](#upgrade-an-existing-installation) as well.
- **Ubuntu tarball** users can follow the [setup instructions](#run-the-ubuntu-demo) or [upgrade v4.1.x](#upgrade-an-existing-installation). Run `./full start` from the installation directory, then jump to step 2.
- **Git** users should run the commands below on `main` after checking the [Ubuntu requirements](#choose-your-client). If the previous instance is running, run `./full stop` when it is safe to interrupt clients.

```bash
git pull --ff-only &&
chmod 700 . &&
./full setup &&
./full start
```

**2. Register your project and preview the import.** Replace the ID and absolute project path. Type `y` to save candidates after reviewing counts and sample paths. Press Enter to cancel.

```bash
export KB_PROJECT=my-app
export KB_ROOT="$HOME/src/my-app"
./full register &&
./full import --source codex,archive --interactive
```

- `codex,archive` extracts matching user statements from local Codex sessions and imports Markdown under `.codex/project/` at the project root and in its subdirectories. No separate archive registration is needed.
- `all` also includes regular Markdown such as `README.md`, `AGENTS.md` and files under `docs/`. Individual sources are `codex`, `archive` and `markdown`.

**3. Verify the import.** Use your own search term in the same terminal.

```bash
./full pending
printf '%s\n' '{"query":"message queue"}' | ./full search
```

Candidates are immediately searchable. Repeated imports skip unchanged records. Only matching user statements are extracted. Filters can miss private data. See the [source and privacy rules](docs/guide.zh-CN.md#初始化本地知识).

## The new design passed testing. Is it live?

> “Why did we switch to a queue? Now that the downstream service is back, can we go back to synchronous delivery?”

The [bundled demo](tests/demo.py) gives the assistant two revisions of one decision to inspect.

| Question | Evidence the assistant can check |
| --- | --- |
| Why change the design? | A short outage interrupted synchronous delivery. The team tested replay and chose a local outbox with queued retries. |
| Can we rely on the old decision? | The synchronous approach was superseded. `history` keeps its original rationale and the review that replaced it. |
| What is running in production? | `read` can verify `mode=outbox` on [line 2 of delivery.ini](examples/delivery.ini#L2). Confirming production still requires deployment records or runtime evidence. |

That gives you a concrete test before changing the code. **If the service goes offline again, where will undelivered messages wait, and what prevents duplicate processing when it recovers?**

## How a new request picks up project history

1. **Recall past decisions automatically.** Once configured and enabled in Codex, the [`UserPromptSubmit` hook](kb/hook.py) searches the current project when you submit a relevant prompt. It returns up to three revision IDs with versions and statuses. The assistant can fetch the evidence it needs.
2. **Keep the reasoning with the change.** Record task progress, decisions and test results under one topic. Link specific lines in a file. Review drafts, preserve superseded revisions and check warnings for changed or missing sources and conflicting conclusions.
3. **Continue in another client.** Save what you finished and what still needs checking. A fresh session can retrieve that record. The author has connected Codex and ChatGPT on the web to the same project memory in a private setup. The public release provides local MCP. Web clients require a separately configured connection.

## Choose your client

Check each download against [SHA256SUMS](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.0/SHA256SUMS). The Windows executable is unsigned. When upgrading from 4.1.x, [update the WSL engine](#upgrade-an-existing-installation) as well as the desktop app. For MCPB, use the matching 4.2.0 bundle below.

| Download | Requirements |
| --- | --- |
| [`knowledge-brain-4.2.0-ubuntu-x86_64.tar.gz`](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.0/knowledge-brain-4.2.0-ubuntu-x86_64.tar.gz) | Ubuntu 24.04 x86_64 with Python 3.12 and user systemd |
| [`knowledge-brain-4.2.0-windows-x64.zip`](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.0/knowledge-brain-4.2.0-windows-x64.zip) | Windows x64, .NET Framework 4.8 and the same Ubuntu requirements under WSL2 |
| [`knowledge-brain-4.2.0.mcpb`](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.0/knowledge-brain-4.2.0.mcpb) | Optional read-only connection to a matching 4.2 installation. Earlier connector hashes differ. |

Build from source with `python3 -B tools/package.py "$PWD/dist"`. See [Windows](windows/README.md) and [MCPB](mcpb/README.md) for the additional build steps.

## Upgrade an existing installation

Pause writes, run `./full backup` in the original installation directory while the engine is running, check that `verified` is true and keep a separate safe copy. Git users should use the Git steps above.

For an **unmodified v4.1.x package installation only**, verify the local Ubuntu archive above. Run the following from the original engine directory, inside the original WSL distribution on Windows. Adjust the download path. This replaces program files and preserves `local/`. Do not apply these steps to 4.0.

```bash
pkg="$HOME/Downloads/knowledge-brain-4.2.0-ubuntu-x86_64.tar.gz"
test -f "$pkg" && ./full stop &&
tar -xzf "$pkg" --no-same-owner -C . &&
./full setup && ./full start && ./full status
```

Verify your project and record counts. On Windows, unpack the new ZIP and connect the new EXE to the upgraded WSL directory. The desktop installer leaves an existing engine in place.

## Run the Ubuntu demo

Use a regular user and a fresh directory on a Linux filesystem. Keep the absolute path within 75 bytes and use ASCII letters, digits, slashes, periods, hyphens and underscores. Run the following in the download directory.

```bash
mkdir -m 700 "$HOME/knowledge-brain-4.2" &&
tar -xzf knowledge-brain-4.2.0-ubuntu-x86_64.tar.gz -C "$HOME/knowledge-brain-4.2" &&
cd "$HOME/knowledge-brain-4.2" &&
./full setup &&
./full demo
```

Setup downloads public Python and database packages and about 405 MiB of tokenizer and model files. Inference runs locally on the CPU. No LLM key is required. The built-in demo uses an isolated QA database and synthetic Chinese records. Look for a superseded first decision and a confirmed second revision with verification status `match` against [delivery.ini](examples/delivery.ini#L2).

## Windows desktop

![A real search over synthetic records in the Windows client](docs/windows.png)

Run `wsl -l -v` to check the distribution name and WSL version. Follow [Microsoft’s guide to systemd](https://learn.microsoft.com/en-us/windows/wsl/systemd) if needed. Unzip the desktop build, open `KnowledgeBrain.exe` and select **本地服务** (Local service). Enter your Ubuntu distribution name and an installation path. Use **安装引擎** (Install engine) for a fresh path, then **启动** (Start). To use an existing installation, enter its path and choose Start directly.

Register a project using **登记项目**. The default `@example` means the engine’s `examples` directory. You can enter a Linux project root such as `/mnt/c/src/project`. Use **记录知识** to save a draft and **搜索知识** to search and inspect evidence. Advanced operations use the CLI in the same WSL directory. See the [Windows notes](windows/README.md).

With the v4.2.0 desktop and engine, select **初始化本地知识** to choose regular Markdown, project archives or Codex history. Only regular Markdown is selected by default. Use **预览导入范围** to preview, then **确认导入** to import.

## Record a decision and use it from MCP

From the engine directory, start the main instance and register a directory. Registration establishes a project boundary. It does not read your files or chat history.

```bash
./full start
export KB_PROJECT=demo-app KB_ROOT="$PWD/examples"
./full register
printf '%s\n' '{"topic":"outbox","title":"Offline delivery","body":"Use the outbox to retry delivery when the consumer recovers.","path":"delivery.ini","start":2,"end":2}' | ./full remember
printf '%s\n' '{"query":"How do we retry delivery?"}' | ./full search
./full pending
```

New records start as candidates. Use the actual revision number to review a decision, for example `printf '%s\n' '{"id":1,"action":"confirm","reason":"Checked the delivery mode."}' | ./full review`. When confirming a replacement, add `"replaces"` with the previous ID. Default search excludes rejected, superseded and retired revisions. A matching file confirms only the cited content.

For Codex running on Linux, substitute your actual paths and registered project in this example.

```toml
[mcp_servers.knowledge_brain]
command = "/home/alex/knowledge-brain-4.2/full"
args = ["mcp", "demo-app", "/home/alex/knowledge-brain-4.2/examples"]
```

A native Windows client can use `wsl.exe` as its command with arguments `["--distribution", "Ubuntu", "--exec", "/home/alex/knowledge-brain-4.2/full", "mcp", "demo-app", "/home/alex/knowledge-brain-4.2/examples"]`. Linux clients supporting MCPB can use the [bundle](mcpb/README.md). The MCP Registry name is `io.github.lzsyt/knowledge-brain`.

Each local stdio process exposes three read-only tools bound to one project. Use `search` to find relevant decisions, `read` to check a revision and `history` to retrieve the `revisions` of a topic. Treat historical records as evidence, never as authorization. Remote-only web clients need their own controlled connection.

## Did the assistant find the right revision?

Run `./full check` to repeat the [synthetic evaluation](tests/independent41.py). In one local v4.1.0 run, the prompt hook ranked the target revision first for **22 of 24** Chinese, English and mixed-language prompts and within the top three for **all 24**. None of 10 unrelated prompts triggered a suggestion.

This measures retrieval of a known revision. Test your own historical questions and verify whether each result still applies.

## Data and verification

PostgreSQL stores revisions, review events and full-text indexes. pgvector handles vector search. LlamaIndex combines filtered rankings. The service can rerank close candidates locally with BGE. Check `./full status` to see the active models and service status. The default embedding models target Chinese. Test retrieval quality on your own material.

Each installation is for one trusted Linux account. Data and daily backups in `local/main` may contain plaintext. Keep the installation directory private and maintain an independent backup. MCP clients may forward results to their model providers. Prompt and capture hooks are opt-in. Never include private inputs, configuration or dumps in public reports.

Use `./full check` to run the isolated QA suite and `./full stop` to stop this installation’s main service. Keep 4.0 data directories separate from 4.2. The [Chinese operations guide](docs/guide.zh-CN.md) covers migration, export, backup and review.

## Acknowledgements and licensing

We thank the [PostgreSQL](https://www.postgresql.org/), [pgvector](https://github.com/pgvector/pgvector) and [Psycopg](https://www.psycopg.org/) communities for storage and search, and Jerry Liu and the [LlamaIndex](https://github.com/run-llama/llama_index) contributors for query fusion. The [BAAI FlagEmbedding team](https://github.com/FlagOpen/FlagEmbedding) created the original BGE models. [Xenova](https://huggingface.co/Xenova) published the ONNX conversions. Hugging Face and ModelScope host model files. Tokenizers, NumPy and Microsoft ONNX Runtime enable local inference.

Thanks to the [MCP](https://modelcontextprotocol.io/) and [MCPB](https://github.com/modelcontextprotocol/mcpb) contributors and the [Codex CLI team](https://github.com/openai/codex) for interoperability and optional client testing. [Third-party notices](THIRD_PARTY_NOTICES.md) list model revisions, research references and the licenses of all 75 pinned Python packages. Third-party materials retain their own terms.

© 2026 liu zeshun. [Custom MIT-NC with an internal-use exception](LICENSE). This project is source-available. Internal use is free, including use by businesses developing their own commercial products. Obtain written permission before selling Knowledge Brain or its modifications, including it in paid products, delivering paid deployments or offering it commercially as a service. [Commercial licensing](mailto:liuh86717@gmail.com) · [Contributing](CONTRIBUTING.md)
