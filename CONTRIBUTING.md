# 参与贡献 / Contributing

欢迎提供可复现的问题、文档修正和小范围补丁。请先阅读[定制 MIT-NC 许可](LICENSE)。提交补丁时，请确认你有权按项目许可提供该部分。第三方代码、改写片段、模型或资料应在提交说明中列出原始链接和适用许可，按要求保留原声明并更新[第三方清单](THIRD_PARTY_NOTICES.md)。

请用合成项目复现问题，注明版本、Ubuntu 或 Windows 环境、复现步骤、期望和实际行为。不要提交真实项目记忆、令牌、私有路径、日志、聊天记录、模型文件、运行目录或备份。涉及隐私或安全的问题请先通过 [liuh86717@gmail.com](mailto:liuh86717@gmail.com) 联系维护者，邮件中也请避免放入凭据。

在 Ubuntu 的独立目录执行 `chmod 700 .`、`./full setup` 和 `./full check`。如调整打包清单，执行 `python3 -B tools/package.py "$PWD/dist"`。修改入口或 MCPB 文件时，按 [MCPB 说明](mcpb/README.md)重建并核对摘要。修改 Windows 版时请说明验证过的操作。仅提交本次修改的文件。

We welcome focused patches, documentation improvements and reproducible bug reports. Confirm you can contribute under the [project license](LICENSE). Attribute third-party material, identify its license and preserve required notices. Use synthetic projects, explain the expected behavior and include your test results. Never post private data, credentials or runtime files. Report sensitive problems privately to the maintainer.

Use a separate Ubuntu directory, run `chmod 700 .`, `./full setup` and `./full check`, then describe the relevant checks in the pull request. See the [bundle instructions](mcpb/README.md) and [Windows build notes](windows/README.md) for packaging changes.
