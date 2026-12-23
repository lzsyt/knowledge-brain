# Knowledge Brain for Windows · VFull 4.2.0

下载 [Windows x64 压缩包](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.0/knowledge-brain-4.2.0-windows-x64.zip)，核对 [SHA256SUMS](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.0/SHA256SUMS) 后解压并打开 `KnowledgeBrain.exe`，或使用同一版源码[编译桌面端](#从源码编译)。Windows x64 界面使用 .NET Framework 4.8 和 WPF，通过 `wsl.exe` 连接 WSL2 Ubuntu 24.04 x86_64 中的引擎与数据库。

## 安装与升级

1. 在 PowerShell 运行 `wsl -l -v`，确认 Ubuntu 使用 WSL2。在 Ubuntu 运行 `systemctl --user status`，确认用户服务可用。还需 Python 3.12、venv、pip、curl、flock、可用的 APT 索引和 PostgreSQL 系统运行库。
2. 打开 `KnowledgeBrain.exe` →「本地服务」，填写无空格的发行版名称和安装目录。首次安装使用普通用户的全新 Linux 路径，如 `~/knowledge-brain-4.2`，展开后不超过 75 字节，仅含英文字母、数字、点、下划线、短横线和斜杠。点「安装引擎」联网下载依赖与检索模型。
3. 点「启动」和「检查状态」。关闭窗口会清空表单，服务继续运行。停止服务会影响同一实例的所有助手，WSL 关闭后需重新启动服务。

**从 4.1.x 升级**时，先暂停写入，在原 WSL 目录运行 `./full backup`，确认 `verified` 为 `true` 并另存备份。按[升级说明](https://github.com/lzsyt/knowledge-brain/blob/v4.2.0/docs/guide.zh-CN.md#升级已有安装)用[同版 Ubuntu 引擎包](https://github.com/lzsyt/knowledge-brain/releases/download/v4.2.0/knowledge-brain-4.2.0-ubuntu-x86_64.tar.gz)更新原目录中的引擎，再用新版 EXE 连接原发行版和目录，核对项目及知识数量。仅更换 EXE 不会升级引擎。「安装引擎」只用于新目录或重试同版安装。

## 管理项目

- 在左侧填写标识和 WSL 绝对目录，点「登记项目」。例如 Windows 的 `D:\work\app` 填 `/mnt/d/work/app`。使用 `@example` 时，登记后会自动选中本实例的示例目录。登记只建立项目与目录的对应关系。
- 点「刷新」后从下拉列表选择项目，再选择目录。用「登记新项目或目录」可为同一标识追加目录。切换前请保存草稿。知识总数包含已确认和待审记录，待审数另列，同一项目的多个目录共用统计。
- 「初始化本地知识」默认只选普通 Markdown，也可勾选项目内 `.codex/project/` 归档和当前 WSL 用户的 Codex 历史原句。先预览，再确认导入。也可用「记录知识」手动保存待审内容。

## 自动记忆与审核

**新安装默认不接入助手，不采集对话。** 仅为可信项目启用。详细命令见同版 Ubuntu 引擎包中的 `docs/guide.zh-CN.md`「自动记忆」。

1. 选择已登记目录，打开「自动记忆」，选择 Codex、Claude Code 或 DSH。按助手实际运行位置核对默认选项。`/mnt/d/...` 等盘符目录默认「Windows 原生」，也可选「WSL」。`/home/...` 等 Linux 目录只支持「WSL」。点「检查接入状态」，再点「安装并启用」。每个助手和目录需分别接入。
2. 程序会在对应用户目录添加 Codex 或 Claude Code 钩子，或添加 DSH 插件。重启助手，按提示亲自核对并信任接入项。首次接入默认开启项目归档，后续新对话由助手事件触发，无需 Windows 计划任务。
3. 点「下载免费模型」单独下载 Qwen2.5-1.5B-Instruct INT8，约 1.59 GB。模型在本机从对话中选取原句组成摘要，无需付费 API。模型未就绪时，已采集的对话在本机排队。可在「检查接入状态」查看待处理、失败和待审数量。
4. 在「审核候选」核对正文、来源和原文摘录，填写原因后确认或拒绝。已确认的相关摘要可进入已接入助手的上下文，助手可能将其发送给所用模型。敏感信息过滤可能遗漏，对话、候选和备份可能包含明文。

| 操作 | 影响范围 |
| --- | --- |
| 左侧「关闭自动归档」 | 暂停本项目所有目录的采集和提炼，清除未提炼的对话。保留已有候选、知识和已确认知识的召回。其他项目不受影响。可用「开启自动归档」恢复。 |
| 「自动记忆」→「关闭并撤销」 | 断开当前目录与所选助手的接入并清除对应队列。最后一个目录断开时移除该助手中由知识大脑添加的接入项。若配置已被改动，请按提示人工核查。 |

目录改名、移动或删除后，仍可在下拉列表选择原登记路径，检查状态、关闭项目归档或撤销旧接入。旧接入选错运行位置时，请先选原来的位置进行撤销。要恢复采集，请先恢复目录或登记新路径，再按实际运行位置接入。

只配置过 4.1.x 的 `KB_LEARN` 时，列表会显示「未接入」。选择已登记项目，点「前往接入助手」，可直接在「自动记忆」页点「暂停旧版采集」或「允许旧版采集」。默认允许手动配置的旧钩子采集用户原句。没有旧钩子就不会采集，也不会自动安装钩子。恢复前须确认目录仍有效。此权限与新版自动归档共用，接入新版后改用左侧开关管理。

## 从源码编译

在 Ubuntu 源码根目录生成引擎包。

```bash
python3 -B tools/package.py "$PWD/dist"
```

将 `dist` 和同一版本的 `windows` 目录复制到 Windows 本地，在两者的父目录用命令提示符运行以下命令。

```bat
windows\build.cmd dist\knowledge-brain-4.2.0-ubuntu-x86_64.tar.gz
```

生成的 `windows\KnowledgeBrain.exe` 内嵌引擎包，不含模型权重和用户数据。程序未签名，请核对来源。
