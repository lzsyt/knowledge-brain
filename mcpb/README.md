# Knowledge Brain MCP bundle

Connect an MCPB client to a running [Knowledge Brain Full 4.2.4](../README.en.md) installation. Use Ubuntu 24.04 x86_64 with Python 3.12. Under WSL, run the client and Full inside the same Linux distribution as the same non-root user.

## Connect a project

1. Install Full separately. In its installation directory, run `./full status` and confirm that the main instance is ready. Register the project in Full before connecting.
2. Install [`knowledge-brain-4.2.4.mcpb`](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.4/knowledge-brain-4.2.4.mcpb) in a client that supports local Python MCP bundles.
3. Set the three required values in that client. Use real absolute Linux directories without symlinks.

| Setting | Example | Meaning |
| --- | --- | --- |
| `full_dir` | `/home/alex/brain` | Trusted Full installation containing the executable `full`. Your account must own it and the directory must have mode 700. |
| `project_id` | `demo-app` | ID already registered in Full. |
| `project_root` | `/home/alex/src/demo` | Existing directory registered with this ID. |

The client launches the equivalent of `./full mcp demo-app /home/alex/src/demo`. Check that it lists `search`, `read`, `history`, `chat_search` and `chat_read`. The last two tools use the optional local Codex index. Enable it per registered directory with `./full chat enable` in Ubuntu or WSL. Update the bundle and engine together when upgrading. Run a search for a known topic to verify the project binding. Configure a separate connection for each project.

The launcher checks the installed entry files against the bundled digests and uses the existing main instance. Choose an installation you trust, including its Python environment. It performs no downloads, installation or project registration. Your MCP client receives the returned project data and may share it with its model provider. Only connect a client you trust with that project.

## Rebuild and verify

From a clean checkout of the same tag, run these commands with Python 3.12. They only require the standard library.

```bash
python3 tools/build_mcpb.py --output-dir dist --server-json dist/server.json
python3 tools/build_mcpb.py --output-dir dist --server-json server.json --check
```

The second command compares the rebuilt bundle and the repository's `server.json` with the expected bytes. To check a downloaded bundle, put it in the output directory and run only the second command. The bundle includes generated entry file digests, so use the extracted bundle when testing its launcher.

If the [MCPB CLI](https://github.com/modelcontextprotocol/mcpb/blob/main/CLI.md) and [Registry publisher](https://github.com/modelcontextprotocol/registry) are already available, validate the two manifests separately.

```bash
mcpb validate mcpb/manifest.json
mcp-publisher validate server.json
```
