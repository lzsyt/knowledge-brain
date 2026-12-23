# Knowledge Brain for Windows · VFull 4.1.1

Windows x64 桌面端使用 .NET Framework 4.8 和 WPF。引擎与数据库在 WSL2 Ubuntu 24.04 x86_64 里运行。安装和连接期间程序会调用 `wsl.exe`，不会修改你的 WSL 配置。

## 从 v4.1.0 升级

请先备份，按[升级说明](https://github.com/lzsyt/knowledge-brain/blob/v4.1.1/docs/guide.zh-CN.md#升级已有安装)更新原 WSL 目录里的引擎，再解压新版 ZIP，打开新版程序并连接原目录。仅替换 EXE 不会升级引擎。「安装引擎」只用于新目录或重试同版安装。

## 使用桌面版

1. 解压到自己可写的目录。用 `Get-FileHash .\knowledge-brain-4.1.1-windows-x64.zip -Algorithm SHA256` 对照[发布页](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.1.1)的 SHA256SUMS。程序未签名，请核对来源。
2. 在 PowerShell 里查看 `wsl -l -v`。确认 Ubuntu 24.04 对应行的版本为 2。在 Ubuntu 中检查 `systemctl --user status`、`python3 --version`、`python3 -m venv --help`、`curl --version` 和 `apt-cache policy postgresql-16 postgresql-16-pgvector`。确保 venv、pip、flock、APT 索引和 PostgreSQL 的系统库可用。需要时查阅 [WSL 基础命令](https://learn.microsoft.com/zh-cn/windows/wsl/basic-commands)和 [systemd 说明](https://learn.microsoft.com/zh-cn/windows/wsl/systemd)。
3. 启动 `KnowledgeBrain.exe`，在「本地服务」填入实际发行版名称和目录。仅支持不含空格的发行版名称。使用普通 Linux 用户的全新目录，如 `~/knowledge-brain-4.1`。路径使用英文字母、数字、下划线、短横线、点和斜杠，展开后不超过 75 字节。安装目录要在 Linux 文件系统中，项目目录则可以是 `/mnt/c/...`。
4. 首次点击「安装引擎」，等待下载依赖和模型。若已有同版安装，填原目录后直接点「启动」。用「检查状态」确认服务就绪和当前实例计数。
5. 左侧填写项目标识和 WSL 绝对目录并点「登记项目」。默认 `@example` 指向只有示例配置的 `examples`。登记不会导入文件。可在「记录知识」保存待审记录，再用「搜索知识」查证。
6. 登记自己的项目后打开「初始化本地知识」。默认只选普通 Markdown。要导入历史和归档，勾选「Codex 历史会话」及「项目归档 Markdown」。归档会读取项目及其子目录的 `.codex/project/` 下的 Markdown，跳过其他隐藏路径。点击「预览导入范围」，确认项目、目录、数量和文档示例后点「确认导入」。换目录、切换来源或资料变化时请重新预览。会话来自当前 WSL 用户。详见[初始化本地知识](https://github.com/lzsyt/knowledge-brain/blob/v4.1.1/docs/guide.zh-CN.md#初始化本地知识)。
7. 关闭窗口不主动停止引擎。需要停止时用「停止」。该操作也会影响指向同一实例的其他本地客户端。窗口关闭后不会保存表单内容，下次如有自定义发行版或路径，请重新填入。

若安装中断，可在原桌面端创建的目录重试安装。若目录已存在但由其他方式创建，程序拒绝覆盖。出现错误时，在对应 Ubuntu 安装目录运行 `./full setup`、`./full start` 或 `./full status` 定位原因。请勿直接发布安装日志。用户目录和备份可能包含明文。

## 从源码编译 / Build from source

Ubuntu 侧从相同版本的源码根目录生成引擎包，再将引擎包和 `windows` 源码目录放到 Windows 普通本地目录。

```bash
python3 -B tools/package.py "$PWD/dist"
```

Windows x64 上用系统自带的 .NET Framework 4.8 C# 编译器，在源码根目录运行以下命令。结果为 `windows\KnowledgeBrain.exe`。

```bat
windows\build.cmd dist\knowledge-brain-4.1.1-ubuntu-x86_64.tar.gz
```

The Chinese WPF desktop client uses the local WSL2 distribution. For the English setup instructions, see the [online guide](https://github.com/lzsyt/knowledge-brain/blob/v4.1.1/README.en.md). Build the source archive from the exact same revision under Ubuntu, copy it to `dist` on Windows and run the command above from a Windows checkout. The executable embeds that source archive. It downloads third-party dependencies only during setup. The executable ships without model weights or user data.
