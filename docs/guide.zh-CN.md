# VFull 4.2.4 操作手册

[返回首页](../README.md) · [English](../README.en.md)

## 安装边界

[下载 4.2.4 安装包和校验文件](https://github.com/lzsyt/knowledge-brain/releases/tag/v4.2.4)，也可以[本地构建](../README.md#本地构建)。安装和登记项目不会自动连接助手。升级沿用原库的项目、知识、审核结果和索引。4.0 数据目录不能直接使用，请先在独立目录验证单项目交换。

## 升级已有安装

从 4.1.x、4.2.0 或 4.2.1 升级时，在原引擎目录中操作。Windows 用户请在原 WSL 发行版中执行。暂停客户端写入，在旧引擎运行时执行 `./full backup`，确认返回的 `verified` 为 `true` 并将备份另存到安全位置。停机会中断连接，请选好时间。

- Git 安装请先运行 `./full stop`，再更新到 v4.2.4 标签对应的源码，执行 `./full setup && ./full start && ./full status`。不要向克隆目录解压安装包。
- 以下命令仅适用于**未自行改动的 4.1.x、4.2.0 或 4.2.1 安装包**，包括通过桌面程序安装的引擎。将 `packages` 改为存放同版 Ubuntu 包及其 `.sha256` 文件的实际目录。解包会替换程序文件，保留 `local/` 和项目登记。

```bash
packages="$HOME/Downloads"
pkg=knowledge-brain-4.2.4-ubuntu-x86_64.tar.gz
(cd "$packages" && sha256sum -c "$pkg.sha256") &&
./full stop &&
tar -xzf "$packages/$pkg" --no-same-owner -C . &&
./full setup && ./full start && ./full status
```

确认服务就绪后，核对项目、知识数量及归档方式。Windows 用户请用同版 `KnowledgeBrain.exe` 连接原发行版和目录。仅更换 EXE 不会更新 WSL 引擎。使用 MCPB 的客户端请更换为 4.2.4 连接包。**Codex 夜间索引默认关闭**，升级后可按目录开启。恢复聊天前请核对智能归档或逐条审核设置。升级前已有的待审项和排队消息不会自动转为已归档记录。

## 先跑一次演示

验证环境为 Ubuntu 24.04 x86_64、Python 3.12、venv、pip、curl、可用的 APT 软件源清单、systemd 用户服务、flock 和 PostgreSQL 所需系统运行库。WSL 需要启用 systemd。选择普通用户独占的空目录，使用 Linux 文件系统，绝对路径只含英文字母、数字、下划线、点、短横线和斜杠，建议不超过 75 字节。

```bash
# 进入解包目录后执行。目录应为当前用户所有。
chmod 700 .
./full setup
./full demo
./full check
```

- `setup` 在本目录解包 PostgreSQL、创建 Python 虚拟环境、安装 LlamaIndex Core 并校验三套模型。首次安装需要联网获取公开依赖，运行时模型离线加载。不会安装系统服务。
- `demo` 只写独立 qa 库。查看消息投递决策由同步调用改为事务发件箱、前后修订指针和文件依据。重复运行复用示例。
- `check` 也只写 qa 库，每次生成独立报告。包含单测、独立中英文检索、来源撤回与重放、并发写入、三个 MCP 进程、长文、过期检测、检索对照和真实备份恢复。已安装独立 Codex 二进制时，在禁止 IP 联网的临时用户环境验证 search 和 read，不登录或发起模型回合。缺少该二进制时明确显示跳过。合成记录在专用 qa 库中积累，两个命令会关闭本次自行启动的测试实例。
- `./full check /已存在的报告父目录` 指定报告位置。再现 64 题研发校准时先用 `VFULL_PROFILE=qa ./full start`，再用 `VFULL_PROFILE=qa ./full qa tests.compare`。结束后用 `VFULL_PROFILE=qa ./full stop`。

## 登记自己的项目

```bash
./full start
./full status
export KB_PROJECT=demo-app
export KB_ROOT=/absolute/path/to/your/repo
./full register
```

可在命令上用 `--project` 和 `--root` 替代环境变量。多个仓库属于同一项目时，用相同项目名逐个登记。批量登记用 `./full catalog /absolute/path/to/projects.json`，只追加绑定，不遍历文件，不搬运聊天记录。文件须是普通文件，示例结构如下。

```json
{"schema_version":1,"projects":[
  {"id":"demo-app","roots":["/absolute/path/to/ui","/absolute/path/to/api"]},
  {"id":"engine","roots":["/absolute/path/to/api/engine"]}
]}
```

精确同根不能分属两个项目，嵌套目录按最深登记根匹配。只在项目内检索，不自动扩大范围。目录迁移、撤销或更换所有者需要核对原登记，重复导入清单不会删除旧根。用户目录、应用账户和数据库均按单个可信本机用户设计，同一系统用户仍然有权访问自己的数据。

## 自动记忆

### 选项目和客户端

Windows 用户可直接按[桌面说明](../windows/README.md)操作。左侧下拉菜单仅选择正在管理的项目和目录。总数统计本项目待审、智能归档和已确认的修订，拒绝、被替代和已退役的记录不计入。多个目录共用一个项目的知识，按总项目统计一次。聊天时引擎用客户端报告的实际工作目录匹配最深登记根。遇到未登记的独立 Git 子仓库（含 .git 文件形式的工作树）、目录链接、归属不明或该根没有接入当前客户端时，均不采集、不提示。要使用子仓库，请单独登记并接入该目录。管理界面的选择不会改变这个判断。

以下命令在已启动的 4.2.4 引擎目录执行。先按上节设置并登记 `KB_PROJECT` 和 `KB_ROOT`。每次启用只针对当前根、客户端与平台，其他根或助手需分别接入。示例会改动当前 Linux 用户的 Codex 配置，请先核对目录和隐私范围。

```bash
printf '%s\n' '{"action":"projects"}' | ./full auto
printf '%s\n' '{"action":"status","client":"codex","target":"wsl"}' | ./full auto
bash tools/get-summary-model.sh
printf '%s\n' '{"action":"enable","client":"codex","target":"wsl"}' | ./full auto
```

- `client` 选 `codex`、`claude` 或 `dsh`。`target` 选 `wsl`（含原生 Ubuntu）或 `windows`。使用用户默认配置目录。Windows 客户端需在目标 WSL 发行版中配置，客户端项目用盘符绝对路径，例如 `D:\work\app` 对应登记的 `/mnt/d/work/app`。网络共享、自定义挂载路径和重定向的客户端配置目录不在此例范围。
- 配置写到所选用户的 `.codex/hooks.json`、`.claude/settings.json` 或 `.dsh/cordis.patch.yml`。Windows 版 DSH 还需在该目录放置接入插件。程序保留其他配置，遇到冲突时拒绝覆盖。重新启动助手，按客户端要求核对和信任入口。Codex CLI 可用 `/hooks`。检查状态能核对配置，无法代替宿主的信任步骤。
- [Codex](https://developers.openai.com/codex/hooks/) 和 [Claude Code](https://code.claude.com/docs/en/hooks) 使用 `UserPromptSubmit` 与 `Stop`。DSH 需要支持 Cordis 插件、`agent/pre-step` 和 `session/event`。接入后可在新问题提交时自动提示智能归档或人工确认的相关内容，无需另外安装 MCP。MCP 按需查原文，仍为独立的只读接入。
- 模型由用户选装。脚本通过 HTTPS 下载固定版本的 Qwen2.5-1.5B-Instruct INT8 与词表，合计约 1.59 GB，校验后只在本机推理。本地样例中模型进程首次加载的内存峰值约 4.1 GiB，此外还要为检索、数据库和操作系统留出内存。已有 BGE 负责检索。没装摘要模型时已接收的轮次留在本机等待，其他查询仍可用。

### 归档方式与事后撤销

在 Windows「自动记忆」页查看或切换当前项目的归档方式。命令行先用 `projects` 核对项目，再按需选择以下一种方式。设置适用于当前项目所有目录，独立于 `archive` 采集开关。切换不会安装钩子、恢复暂停或改变其他项目。

- **智能归档（默认）** 使用 `printf '%s\n' '{"action":"mode","mode":"smart"}' | ./full auto`。只允许直接归档能在用户发言中定位的明确决定、纠正和实测经验。原句必须保留完整含义。助手推测、单独的“同意”、提议、疑问、指代不清或旁句另有限制的内容不会直接归档，可提炼的部分先待审。
- **逐条审核** 使用 `printf '%s\n' '{"action":"mode","mode":"manual"}' | ./full auto`。新提炼的记录和未处理完的对话均须人工审核。切回智能归档不会追认旧候选或已按逐条审核排队的对话。历史导入、手动记录与旧版 `KB_LEARN` 仍先待审。

用不含敏感信息的项目试验。告诉已接入的助手“我们决定界面通知采用独立消息队列。”并等它回复。通常在最后一次回复约 30 秒后开始提炼。连续聊天时最早一轮等待约两分钟后即可进入处理，排队和推理另计。每批处理同一会话、同一登记根最多 8 轮。多个独立决定可分别处理。

同一句中能区分的多项决定会分别保存。例如“订单通知走消息队列，支付校验保持同步。”会形成两条记录。之后说“更正，支付校验改为异步队列。”只替代支付规则，订单通知不受影响。每条记录都可查看原始引文。

明确更正能够替代同一主题下唯一的旧智能记录，旧记录标为 `superseded` 并保留历史。再次明确改回曾经用过的方案会生成新修订。逐条审核期间，确认更正后才替代旧智能记录。人工结论不会被自动替代，仍有冲突时桌面端会提示暂停召回该主题。

在「审核与撤销」点「查看自动归档」可查看原句和来源。命令行先列出记录，下面示例中的 17、18 请换成实际修订号。`archived` 和 `pending` 支持把返回的 `next_after` 作为下次请求的 `after`。

```bash
printf '%s\n' '{"action":"archived"}' | ./full auto
printf '%s\n' '{"action":"read","id":17}' | ./full auto
printf '%s\n' '{"action":"pending"}' | ./full auto
printf '%s\n' '{"action":"read","id":18}' | ./full auto
```

- 如需撤销自动归档，核对 `automatic`、`source` 和 `quote` 后执行 `printf '%s\n' '{"action":"retire","id":17,"reason":"适用范围已变"}' | ./full auto`。记录转为 `retired`，退出后续自动召回，保留历史与原因。已发送给助手或模型提供方的内容无法收回。
- 只对核实过的待审项执行 `printf '%s\n' '{"action":"confirm","id":18,"reason":"已核对适用范围和原句"}' | ./full auto`。拒绝时改用 `reject` 并填写原因。

在同一项目的另一已接入助手中提问“界面通知之前采用哪种队列？”。命中时，自动提示最多包含 3 条仍适用的智能归档或人工确认记录，每条正文最多 420 字符。待审项可手动查证。独立的旧版 `full hook` 只提示引用。

### 停用和隐私

```bash
printf '%s\n' '{"action":"archive","enabled":false}' | ./full auto
printf '%s\n' '{"action":"disable","client":"codex","target":"wsl"}' | ./full auto
```

第一条关闭当前项目全部目录的归档、移除未提炼轮次，保留候选、审核记录，以及智能归档和人工确认知识的召回。用 `true` 恢复。第二条解除单个目录与助手的连接，停止采集和召回。最后一处解除后会移除本程序创建的接入项。若配置被改过，先停止采集，再提示人工核对。两条命令可以单独使用。旧备份不会随之删除。

目录已移走时，仍可在原登记项目和路径上检查状态、暂停归档或撤销接入。开启前须核对真实目录。旧版手动配置的 `KB_LEARN=1` 也受本项目的归档开关控制。没有新版接入项时，可在 Windows「自动记忆」页单独暂停和允许旧版采集。恢复只允许已有钩子工作，不会替你安装钩子。旧钩子和新入口同时开启可能产生重复候选，迁移后请核对自己手动配置的入口。

### 提炼范围与隐私

- 仅处理接入后能配对的用户发言和最终可见回复，单条限 32 KiB。不会读取隐藏推理、工具输出或会话文件。超过限制、缺少最终回复、客户端未授信、服务未启动或超时均可能导致遗漏。无轮号的客户端在同一会话和登记根内只保留最近一条未配对输入。
- 程序逐句检查双方发言，跳过代码块和简单寒暄。长段落会围绕决定、经验和纠正等线索截取原句。每批优先保留最近 16 条明确结论，本地模型在最多 22 个片段中选择相关答复和依据。无明确决定的讨论最多生成一条讨论候选。简短的“同意”最多形成待审候选，需要同批紧邻的上一轮有唯一、明确的建议。多选、跨批次或指代不清时，请在回复中写明采纳的内容。
- 审核页按发言人展示原文。超过 600 字的发言以入选原句为中心摘录，并显示原文位置。短文保留上下文。切换项目、停用、纠正或撤销决定后，请核对已有待审项和已确认知识，系统不会擅自推翻先前的人工复核。
- 未配对输入约一天后清理。生成失败可在接入页看到失败轮数，约五分钟后重试。完整轮次在本机排队，提炼完成后移除。候选附带原句摘录、来源和校验值。不要在不可信项目或涉及密钥的会话中开启。“请勿收集本轮对话”“请不要保留本次对话”“这次聊天不要留档”等表达会拦截当前轮次的采集。自然语言过滤可能遗漏，敏感对话前请直接暂停项目归档。本机库和备份可能包含明文。助手可能把智能归档的用户原句和人工确认片段发送给模型提供方。历史讨论不构成执行授权。

## Codex 夜间索引与原话核对

4.2.4 新增的夜间索引默认关闭。请使用同版引擎和 MCP，连接包会核对引擎文件。先在 Ubuntu 或 WSL 里按上文登记项目并设置 `KB_PROJECT` 和 `KB_ROOT`。每个登记目录单独选择是否启用。

```bash
./full chat enable
./full chat status
```

启用时确定本机的 `$CODEX_HOME/sessions`，未设置时使用 `~/.codex/sessions`。主实例在北京时间每天 02:30 至 02:59 处理当天零点前已完成的问答。只收启用后的新问答，跨午夜的问答按最终答复归入下一批。错过整个窗口会等到下一晚补录。`status` 中的 `through_at` 表示已处理到哪个零点，`messages` 是已索引的发言条数。

比如昨天讨论过蓝莓订单的分箱原因，今天想确认是谁提到冷链限重。可让助手调用 `chat_search`，也可在本地查询。

```bash
printf '%s\n' '{"query":"蓝莓订单","role":"assistant"}' | ./full chat search
```

- 用 `role` 区分 `user` 和 `assistant`。若要限定发言时间，传入带时区的 `chat_from` 和 `chat_to`。例如 `2026-06-01T00:00:00+08:00` 至 `2026-06-02T00:00:00+08:00` 只查北京时间 6 月 1 日。可只给一端。只有指定时间范围时，`query` 才能留空。
- 将结果中的 `reference` 交给 `chat_read`。命令行可用 `printf '%s\n' '{"reference":"替换为返回的完整引用"}' | ./full chat read`。继续阅读时把 `next_offset` 作为下次的 `offset`。原文件缺失、问答内容变化或目录归属不符时返回 `UNAVAILABLE`。历史发言未经审核，核对决定还要查项目记录。
- 已接入自动记忆的本机 Codex 在明确追问以往聊天、可用项目记录少于三条时，最多补一条其他会话的引用。聊天原文不会自动拼进提示。手动查询无需启用自动记忆。

**隐私和停用。** 夜间索引读取符合目录归属的主会话问答，跳过工具输出、被中断的问答和识别出的拒绝记录内容。索引表保存检索词、发言时间、定位与校验信息，正文取自本机日志。检索词也可能包含业务信息，过滤无法识别所有敏感内容。客户端拿到的摘录和原文可能发给模型提供方。

项目暂停归档时，聊天索引和查询一起暂停，恢复后跳过暂停期间的问答。解除单个助手的接入不会删除夜间索引。要停止索引并清除这个目录的在线索引，运行 `./full chat disable`。原始日志和已有备份保留。

## 初始化本地知识

从 v4.1.1 起，Windows 和 Ubuntu 安装包都支持将已有资料导入已登记的项目。登记、启动和连接 MCP 都不会触发导入。一个项目有多个根目录时，按上节设置目标 `KB_ROOT`，每次处理一个根。

### 在终端预览并导入

在克隆的知识大脑目录里完成[安装和项目登记](../README.md)后，留在同一终端。用 `KB_PROJECT` 指定项目标识，`KB_ROOT` 指向平时写代码的项目根。请勿将它设为整个用户主目录或 Codex 会话目录。

```bash
./full import --source codex,archive --interactive
```

命令会列出目标项目、目录、预计新增数量和最多 5 个文档相对路径。输入 `y` 确认写入，按回车或输入 `n` 取消。确认前资料变化会中止本次导入，请重新预览。第一次创建向量索引可能耗时较长。

| `--source` 取值 | 读取范围 |
| --- | --- |
| `codex` | 当前 Linux 或 WSL 用户在该项目里的 Codex 历史用户原句 |
| `archive` | 项目及其子目录里 `.codex/project/` 下的 Markdown 文件 |
| `markdown` | 普通 Markdown，包括 `README.md`、`AGENTS.md` 和 `docs/` 下的文档 |
| `codex,archive` | 会话与项目归档。也可以用逗号任选两种来源 |
| `all` | 上述三种资料 |
| `both` | 沿用旧版行为，只含普通 Markdown 和会话，跳过隐藏归档 |

导入后用 `./full pending` 查看待审记录，用 `./full search` 检查能否搜到项目里的关键词。默认主实例将原文和索引保存在本机 `local/main` 对应的 PostgreSQL 数据库 `kb_full_main` 中。引擎管理独立实例，不读取系统 PostgreSQL 的连接变量。`./full demo` 和 `./full check` 使用另一套测试库。

如果归档位于项目外的独立目录，或曾将 `.codex/project` 单独登记成另一根，可用同一项目标识登记该目录，并针对该目录选择 `markdown`。例如在下面的子 Shell 内操作，执行结束后原来的 `KB_ROOT` 仍有效。

```bash
(
  export KB_ROOT="$HOME/notes/my-app"
  ./full register &&
  ./full import --source markdown --interactive
)
```

### 在脚本里分两次执行

省略 `--interactive` 时只输出 JSON 预览，不写入知识。确认后使用相同的项目、根目录和来源，把 `<preview>` 换成返回的 `preview` 值。不能将 `--interactive` 和 `--confirm` 混用。

```bash
./full import --source codex,archive
./full import --source codex,archive --confirm '<preview>'
```

`markdown`、`archive` 和 `codex` 分别表示普通文档、归档文档和用户原句的新增数量。`examples` 最多展示 5 个新增文档的相对路径。`duplicates` 包含已有记录和重复发言，`skipped` 统计因归属、权限或格式等原因跳过的文件或目录，不统计每一句未提取的聊天。预览不显示聊天正文。

`stored` 是本次实际新增的记录数。正文和索引在同一事务内提交，失败后可重新预览再试。记录都是待审，历史发言不能当作现行指令。重复导入相同资料不会增加记录，也不会改变审核结果。交换文件仍用 `./full import --file /absolute/path/to/new.jsonl`，不能同时指定 `--source`。

### 读取范围和隐私

- 普通文档和归档都只读取 UTF-8 的 `.md` 或 `.markdown` 文件，每份最多 1 MiB。默认跳过隐藏路径。显式选中归档后才会进入 `.codex/project/`，例如 `api/.codex/project/decisions/说明.md`。不会进入 `.codex/output/` 或读取 `.codex` 本层文件。两种来源都跳过链接、嵌套登记根、`node_modules`、`vendor`、`dist`、`build`、`target`、`venv`、`__pycache__` 和疑似凭据。文档全文保存，关联相对路径和内容摘要。同一文件的内容改变后再次导入，会在原主题下增加待审修订。删除文件不会删除历史记录。
- 仅在显式选择会话时读取当前 Linux 或 WSL 用户 `$CODEX_HOME` 下的 `sessions`、`archived_sessions` 中的 JSONL，未设置时用 `~/.codex`。首行 `session_meta` 和后续工作目录都必须属于本次登记根。跨根、目录不存在、损坏或单行超过 8 MiB 的会话整份跳过。Windows 桌面端读取 WSL 内的会话，无法自动归属 Windows 原生路径。
- 采用 `capture` 规则提取决定、修正、经验和建议等用户原句。跳过助手回答、工具输出、宿主指令和明确要求不记录的发言。按项目对规范化原句去重。保留输入摘要、事件行号和发言内行号。`file_id` 是会话文件相对 `CODEX_HOME` 的路径按 UTF-8 计算 SHA-256 的前 16 位十六进制字符。记录不含原始会话文件名和完整会话标识。

过滤只能识别部分敏感信息。确认前请检查所选来源，留意本地备份、导出和助手检索都可能包含导入内容。若结果为零，先核对是否指向真实项目目录、会话中记录的工作目录是否仍存在，以及资料是否已经导入。默认的 `@example` 只有示例配置文件。

## 保存和复核

控制台从标准输入读取 JSON。以下示例假设项目有 `policy.ini` 文件，其中第 2 行是补发次数的依据。每次审阅须使用本机实际返回的修订号。

```bash
printf '%s\n' '{"topic":"delivery","title":"补发上限","body":"下游离线后最多补发三次。","path":"policy.ini","start":2,"end":2}' | ./full remember
./full pending
printf '%s\n' '{"id":1,"action":"confirm","reason":"核对策略文件和离线回放测试。"}' | ./full review
printf '%s\n' '{"query":"当时为什么限制补发次数？"}' | ./full search
printf '%s\n' '{"id":1,"offset":0,"limit":4096}' | ./full read
printf '%s\n' '{"topic":"delivery"}' | ./full history
./full audit
```

例如，可以在登记的项目内按资料类别查验旧依据。

```bash
printf '%s\n' '{"query":"投递失败如何补发","category":"workflow"}' | ./full search
printf '%s\n' '{"query":"投递次数","category":"document","include_history":true}' | ./full search
printf '%s\n' '{"query":"投递失败如何补发","category":"candidate","mode":"auto"}' | ./full search
```

`category` 在取候选之前限制检索范围。`workflow` 和 `document` 对应写入时的同名 `kind`，其他类型如决策、经验都归入 `candidate` 知识类，默认 `all` 混合检索。只有确知目标资料类别时才传入该条件。类别与审阅状态彼此独立。

### LlamaIndex 双路检索

默认使用 LlamaIndex Core 0.14.26。PostgreSQL 先在同一个只读快照里检查项目、类别、历史范围和模型版本，返回全文与向量两路候选。LlamaIndex 的 `QueryFusionRetriever` 对两路倒数名次分做相对分数融合。全文一侧还考虑查询词覆盖率。未命中的通道按零分计，各路按实际分差加权，最终分数保留 4.1 原有的倒数名次尺度。每个修订保留得分最高的片段和原文坐标，随后按需使用本地 BGE 精排。

框架节点只含修订号和片段起点，框架不接收原问题或证据正文。每次只融合本地查询的结果，不生成改写，不连接外部 LLM，不另建索引。已有 4.1 数据可直接沿用，启用融合无需重建向量。框架新增依赖和哈希记录在 `requirements-llamaindex.lock` 中，安装到本目录的 `.llamaindex`，复用 BGE 环境的 NumPy。

用 `./full status` 检查服务启动时的 `fusion` 和 `llamaindex_version`，用实际 `search` 响应确认这次查询使用的路径。分数只在同次查询中用于排序。

- `fusion=llamaindex` 表示混合检索交给 LlamaIndex。单路检索或无有效查询词时为 `none`。
- `fusion=postgresql` 表示使用内置的 SQL 融合。框架导入失败时 `fusion_fallback` 为 `llamaindex_unavailable`，执行异常时为 `llamaindex_failed`。两种情况都保留原过滤条件。数据库出错仍会报告失败。
- 在实例尚未启动时，可用 `KB_FUSION=postgresql ./full start` 主动选择原 SQL 排序，`fusion_fallback` 为空。该选项在创建常驻服务时生效。下次不带该变量启动即可恢复默认模式。

### 状态和证据

手动记录先待审。`pending` 一页 50 条，使用 `--after` 传递下一页游标。`review` 的 action 支持 `confirm`、`reject` 和 `retire`。例如撤销已停用但没有替代版本的决策时，向 `review` 提交 `{"id":1,"action":"retire","reason":"该投递渠道已停用"}`。新版本确认时可传 `"replaces":1`，保留旧版与双方审核理由。同主题并存多个已确认结论会显示冲突。默认检索排除已替代、退役和拒绝的记录。需要回查时，用 `history`、`read`，或在 `search` 传 `"include_history":true`。

- `state` 表示本地人工审阅状态，`evidence.state` 记录导入来源的声明，`status` 综合两者的失效状态。`verification` 表示现在能核实的文件内容，`status` 提示冲突、依据变化或缺失。其他行变更不会把引用行判成过期。缺少文件依据会标记无法自动验证。文件内容相同无法证明部署状态或结论仍适用。
- 正文最长 1,048,576 个字符，搜索返回约 300 字的命中片段与字符坐标。沿 `next_offset` 读至 null，每页上限 16,384 个字符。证据限项目内可安全读取的普通 UTF-8 文件，最大 1 MiB。隐藏路径、链接、疑似凭证和越界引用会被拒绝。敏感内容检查是启发式的，仍需避免提交秘密或私人资料。
- `search` 默认 `auto`，先用 768 维 BGE-base-zh-v1.5 和全文检索。候选竞争接近时，对最多 20 条候选的相关短片段使用 BGE-reranker-base 精排。只有一项或领先明显时跳过精排，`rank_reason` 给出选择原因。`keyword` 仅查词项，`vector` 仅查向量，`hybrid` 固定初排，`rerank` 强制对命中片段精排。向量模型不可用或模型不匹配时混合检索回退到关键词，精排故障时保留混合排序。检查 `mode`、`encoder`、`degraded`。切换编码器后按项目执行 `./full reindex`，写入端与常驻服务需选择同一编码器。
- `capture` 接收 `{"topic":"delivery","text":"我们决定对同一事件只投递一次。"}`。`ingest` 接收逐行 JSON，每行含 project、role、text，可选 topic。只采纳对应项目的 user 消息，只保留匹配规则的待审核句子、行号及输入摘要。不会自动认定新指令或读取过往会话。

### 本机归档集成的核验边界

已退役、拒绝或替代的本地修订默认不参与长文补查。来源无法定位、内容变化、复核无效或适用范围变更时，须先重新核验，不能直接确认。健康报告的 `total_sources` 包含已进入路径核验的 `checked` 和缺少可用定位的 `unlocated`。待核查总数 `issues` 等于已定位文件中的 `file_issues` 加上 `unlocated`。未能匹配的文件计入待核查项，后台不会放宽读取权限。

## 独立接入 MCP

宿主启动 `/absolute/path/to/brain/full mcp demo-app /absolute/path/to/your/repo`，通过标准输入输出传递 JSON-RPC。工程知识使用 `search`、`read` 和 `history`。4.2.4 还提供只读的 `chat_search` 和 `chat_read`。工具参数不能切换项目或目录。以下为可选的独立客户端示例，安装程序不会修改任何现有客户端。

```toml
[mcp_servers.knowledge_brain_full]
command = "/absolute/path/to/brain/full"
args = ["mcp", "demo-app", "/absolute/path/to/your/repo"]
```

也可仅运行 `full mcp`，由宿主明确传入 `KB_CATALOG` 清单绝对路径，并从对应项目目录启动。共用常驻服务时，各 MCP 进程的绑定相互独立。仅在服务端已登记、目录仍存在时允许查询。

两个 UserPromptSubmit 入口默认关闭，接收含 `hook_event_name`、`cwd`、`prompt` 的单个 JSON 对象。可用同一清单解析目录，或由宿主固定 `KB_PROJECT` 和 `KB_ROOT`。输入只交给当前用户的本地进程。

| 入口 | 开关 | 行为 |
|---|---|---|
| `./full hook` | `KB_HOOK=1` | 识别相关工程问题，仅注入至多三个修订号、版本和状态，按编号核对原文 |
| `./full learn` | `KB_LEARN=1` | 只对明确提交的用户事件提取待审记录，按项目去重，未启用时不采集 |

主动提示接受自然中文、英文、混合工程问句和代码标识，先排除明显的指令、恢复会话、隐私、明确拒绝检索和通用问题，再按相关性筛选。历史问法可出现标明已退役或已替代的引用，拒绝记录不主动展示。相关性和意图判断都可能出错。需要精确查证时，请直接用 `search` 或 `history` 再 `read`。

超时、禁用、归属不明或异常时输出空对象。每个入口内部等待上限 1.4 秒。采集是尽力处理，超时不代表后台一定未写入，请查 `pending`。不提供从现有宿主捕获全量聊天的默认配置。

## 运行与数据边界

`./full start` 创建本次用户环境内常驻的临时单元。数据库和服务仅开放当前账户的 Unix 套接字，系统单元限制为 AF_UNIX。`./full stop` 仅关闭此目录、此实例的单元。WSL 关闭后需再次启动，磁盘数据仍在。运行目录分别为 `local/main` 和 `local/qa`，请勿把运行目录提交到代码仓。

主实例每 5 分钟复核现有文件证据，读取时也会即时复核。`status` 报告模型、请求、登记、待审计数和上次扫描快照。`audit` 即时列出项目内异常引用与冲突。主实例有知识后，每天生成一份可解码的本地备份。`./full backup` 可立即备份。默认保留最近 7 个备份日期，每个日期一份，文件位于 `local/main/dumps`，文件名带 SHA-256。归档与数据库在同一磁盘，未加密，整盘损坏时需另有独立副本。自动恢复演练只在 qa 专用集群临时库进行。

```bash
./full export --file /absolute/path/to/new.jsonl
./full import --file /absolute/path/to/new.jsonl
```

`knowledge-brain/1` 交换文件限同一项目，64 MiB 以内，保留原始修订和相对依据。导入前校验完整文件，逐条写为候选，可幂等重试。摘要不能证明发送方身份，导入不授予历史权限或本地文件验证状态。导出包含知识正文，外发前需人工审查。

对于外部导入的 Codex 归档投影，只交换已索引的文本与修订引用。接收端需支持 `codex` 来源，不能直接确认导入的摘要。自动投影和本地初始化记录中包含绝对路径的条目整条跳过，回执会给出 `complete=false` 和 `skipped_restricted` 数量。本地会话的文件指纹、事件行号不进入交换包。请核对回执，完整恢复使用数据库备份。手工记录的敏感内容和绝对路径仍会导致整次导出失败。

智能归档记录导出时将 `source.state` 标为 `candidate`，接收方需重新审核。其他来源保留原状态。来源已被替代、拒绝或退役时，读回与 `pending` 会提示相应状态，禁止直接确认。重复导入相同来源、内容和定位的记录时，首次新增的失效声明会写入 `source_update` 事件，并在回执返回 `updated` 数目。更早的有效快照不能使失效记录复活，后续更正应放在新修订中。同一来源换了正文或定位会被拒绝。只导入可信的交换文件，文件摘要不能认证撤回声明。

只复制标题和正文会丢失原始来源、退役和替代标记。跨实例交换不会迁移本地审核历史、替代指针或继承本地复核结果。需要复核的依据请在目标项目重新采集。4.0 不能接收包含 `retired` 的交换文件。

## 打包

在安装目录执行 `python3 -B tools/package.py /absolute/output/path`。只收录显式清单内的源码、示例、测试和说明，排除数据库、模型、客户配置、日志与报告。用同目录的 `.sha256` 文件校验。模型按 `kb/model.py` 固定修订和摘要获取。第三方材料见[来源与许可](../THIRD_PARTY_NOTICES.md)。
