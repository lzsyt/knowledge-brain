# Knowledge Brain · VFull 4.2.4

**Pick up the next coding session where the last one left off.** Knowledge Brain keeps decisions, review notes and file references on your machine. Codex and other MCP clients can look them up across sessions.

[中文](README.md) · [Download v4.2.4](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.2.4) · [Build locally](#build-locally) · [Official MCP Registry](https://registry.modelcontextprotocol.io/?q=io.github.lzsyt%2Fknowledge-brain) · [MCP bundle](mcpb/README.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

## Find the original conversation

“Why did we split the blueberry order into two parcels?” If archived decisions leave a gap, a connected local Codex session can suggest a reference to an earlier conversation. Use `chat_read` to check what someone actually said before treating a suggestion as a decision.

**New in 4.2.4, local Codex indexing is off by default.** Use the matching engine and MCP bundle. After registering a trusted directory, set `KB_PROJECT` and `KB_ROOT`. Run `./full chat enable` on Ubuntu or WSL to index new completed turns from local Codex logs during the 02:30–02:59 UTC+8 window. Check progress with `./full chat status`. Run `./full chat disable` to remove that directory’s live index. Original logs and existing backups remain.

The index contains search terms and verification data. The MCP client can pass excerpts and original messages to its model provider. Only enable this for conversations you are comfortable sharing with that client.

## Smart archiving or manual review

**Capture is opt-in.** Register a project, select its directory and open **自动记忆**. Download the optional local model (about 1.59 GB), choose Codex, Claude Code or DSH and check the connection before enabling it. Restart the client and verify its trust prompt. Each assistant uses its working directory. Register and connect nested Git repositories separately.

- **Smart archiving (default)** keeps exact user statements about clear decisions, corrections and observed results from new conversations. Assistant guesses, a standalone “yes”, proposals, questions, conflicts and statements qualified by nearby sentences do not qualify. An explicit correction can supersede a single earlier smart record on the same topic. Human confirmations stay intact.
- **Manual review** sends new records to the review queue. Switching modes leaves capture and recall settings unchanged. Existing candidates and turns already queued for review still require review. Imports, manual notes and legacy `KB_LEARN` entries also start as candidates.

Open **审核与撤销** to inspect sources and excerpts, review candidates or retire an automatic record. Assistants may send automatically archived or human-confirmed excerpts to their model providers. Use trusted projects only. Retiring a record keeps its history and stops future suggestions. Copies already sent to a provider remain outside your control. Exports mark active smart records as `candidate` for review at the destination.

With `KB_PROJECT` and `KB_ROOT` set as below, run `bash tools/get-summary-model.sh`, then connect each client as described in the [guide](docs/guide.zh-CN.md#自动记忆). Choose one mode. Use an actual ID from the list to inspect a record before retiring it.

```bash
printf '%s\n' '{"action":"mode","mode":"manual"}' | ./full auto
# To switch back, replace "manual" with "smart".
printf '%s\n' '{"action":"archived"}' | ./full auto
printf '%s\n' '{"action":"read","id":17}' | ./full auto
```

To retire that record, run `printf '%s\n' '{"action":"retire","id":17,"reason":"No longer applies"}' | ./full auto`.

## Import your project knowledge

On Ubuntu 24.04 x86_64 or Ubuntu in WSL2, run these commands in the **Knowledge Brain installation directory**. Set `KB_ROOT` to **your own project**, where you use Codex. The engine manages a private PostgreSQL instance and keeps its data under `local/main` in that directory. No separate database account is required.

**1. Install and start the engine.** For 4.1.x, 4.2.0 or 4.2.1, [back up and upgrade first](#upgrade-an-existing-installation). For a fresh installation, [download v4.2.4](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.2.4) and install the [Ubuntu engine](#run-the-ubuntu-demo) or [Windows app](#windows-desktop). You can also start directly from a 4.2.4 source checkout.

```bash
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

## Build locally

In the v4.2.4 source directory run `python3 -B tools/package.py "$PWD/dist"` to generate the Ubuntu tarball and its checksum. See [Windows](windows/README.md) and [MCPB](mcpb/README.md) for additional build steps. The unsigned Windows x64 app requires .NET Framework 4.8 and WSL2 Ubuntu.

## Upgrade an existing installation

For **4.1.x, 4.2.0 or 4.2.1**, pause writes, run `./full backup` while the old engine is running, check that `verified` is true and keep a separate safe copy. For a Git installation, stop the old engine, update the checkout to the 4.2.4 source and run setup and start as above.

For an **unmodified packaged installation only**, run the following in the original engine directory, inside the original WSL distribution on Windows. Set `packages` to the directory containing the Ubuntu archive and its matching checksum. This replaces program files and preserves `local/`. Keep 4.0 data separate.

```bash
packages="$HOME/Downloads"
pkg=knowledge-brain-4.2.4-ubuntu-x86_64.tar.gz
(cd "$packages" && sha256sum -c "$pkg.sha256") &&
./full stop &&
tar -xzf "$packages/$pkg" --no-same-owner -C . &&
./full setup && ./full start && ./full status
```

Check your project counts and review mode before resuming chats. The new Codex index stays off until you enable it per directory. If you use MCPB, install the 4.2.4 bundle alongside the updated engine. On Windows, connect the matching EXE to the upgraded WSL directory. Replacing the EXE alone leaves the old engine in place.

## Run the Ubuntu demo

Use a regular user and a fresh directory on a Linux filesystem. Keep the absolute path within 75 bytes and use ASCII letters, digits, slashes, periods, hyphens and underscores. Run the following in the directory containing the Ubuntu archive and its checksum.

```bash
sha256sum -c knowledge-brain-4.2.4-ubuntu-x86_64.tar.gz.sha256 &&
mkdir -m 700 "$HOME/knowledge-brain-4.2" &&
tar -xzf knowledge-brain-4.2.4-ubuntu-x86_64.tar.gz -C "$HOME/knowledge-brain-4.2" &&
cd "$HOME/knowledge-brain-4.2" &&
./full setup &&
./full demo
```

Setup downloads public Python and database packages and about 405 MiB of tokenizer and model files. Inference runs locally on the CPU. No LLM key is required. The built-in demo uses an isolated QA database and synthetic Chinese records. Look for a superseded first decision and a confirmed second revision with verification status `match` against [delivery.ini](examples/delivery.ini#L2).

## Windows desktop

![A real search over synthetic records in the Windows client](docs/windows.png)

Run `wsl -l -v` to check the distribution name and WSL version. Follow [Microsoft’s guide to systemd](https://learn.microsoft.com/en-us/windows/wsl/systemd) if needed. Extract the Windows ZIP, open `KnowledgeBrain.exe` and select **本地服务** (Local service). Enter your Ubuntu distribution name and an installation path. Use **安装引擎** (Install engine) for a fresh path, then **启动** (Start). To use an existing installation, enter its path and choose Start directly.

Register a project using **登记项目**. The default `@example` means the engine’s `examples` directory. You can enter a Linux project root such as `/mnt/c/src/project`. Use **记录知识** to save a draft and **搜索知识** to search and inspect evidence. Advanced operations use the CLI in the same WSL directory. See the [Windows notes](windows/README.md).

With the v4.2.4 desktop and engine, select **初始化本地知识** to choose regular Markdown, project archives or Codex history. Only regular Markdown is selected by default. Use **预览导入范围** to preview, then **确认导入** to import.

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

Manual notes start as candidates. Use the actual revision number to review a decision, for example `printf '%s\n' '{"id":1,"action":"confirm","reason":"Checked the delivery mode."}' | ./full review`. When confirming a replacement, add `"replaces"` with the previous ID. Default search excludes rejected, superseded and retired revisions. A matching file confirms only the cited content.

For Codex running on Linux, substitute your actual paths and registered project in this example.

```toml
[mcp_servers.knowledge_brain]
command = "/home/alex/knowledge-brain-4.2/full"
args = ["mcp", "demo-app", "/home/alex/knowledge-brain-4.2/examples"]
```

A native Windows client can use `wsl.exe` as its command with arguments `["--distribution", "Ubuntu", "--exec", "/home/alex/knowledge-brain-4.2/full", "mcp", "demo-app", "/home/alex/knowledge-brain-4.2/examples"]`. Linux clients supporting MCPB can use the [bundle](mcpb/README.md). The MCP Registry name is `io.github.lzsyt/knowledge-brain`.

Each local stdio process is read-only and bound to one project. With the optional Codex index, `chat_search` finds messages by keyword, speaker or timestamp in the selected directory and `chat_read` verifies references against local logs. Use `search` to find relevant decisions, `read` to check a revision and `history` to retrieve the `revisions` of a topic. Treat historical records as evidence, never as authorization. Remote-only web clients need their own controlled connection.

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
