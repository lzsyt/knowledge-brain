// 桌面端只负责用户交互。实例绑定、文件核验和项目边界均由本地引擎执行。
using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Shapes;

namespace KnowledgeBrain
{
    internal sealed class Desktop
    {
        private const int PageSize = 8192;
        private readonly Window window;
        private readonly ListBox results;
        private readonly ListBox pending;
        private readonly ComboBox projects;
        private readonly ComboBox roots;
        private bool updatingProjects;
        private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
        private bool busy;
        private bool draftMoved;
        private Revision detail;
        private string previewDigest;
        private long? nextAfter;
        private Revision candidate;
        private bool showingArchived;

        // 与命令行 JSON 使用相同字段名。搜索返回的是命中片段，read 才返回指定修订的正文页。
        private sealed class ServiceInfo
        {
            public bool ready { get; set; }
            public Dictionary<string, long> counts { get; set; }
        }

        private sealed class Matches
        {
            public string mode { get; set; }
            public string degraded { get; set; }
            public Revision[] hits { get; set; }
        }

        private sealed class AutoStatus
        {
            public bool model_ready { get; set; }
            public bool enabled { get; set; }
            public bool archive_enabled { get; set; }
            public string unavailable { get; set; }
            public bool installed { get; set; }
            public int queued { get; set; }
            public int failed { get; set; }
            public int pending { get; set; }
            public string message { get; set; }
        }

        private sealed class PendingPage
        {
            public Revision[] items { get; set; }
            public long? next_after { get; set; }
        }

        private sealed class ProjectList
        {
            public Project[] projects { get; set; }
            public string example_root { get; set; }
        }

        private sealed class Project
        {
            public string project { get; set; }
            public string[] roots { get; set; }
            public long total { get; set; }
            public long pending { get; set; }
            public long archived { get; set; }
            public string mode { get; set; }
            public bool enabled { get; set; }
            public bool connected { get; set; }

            public string Counts
            {
                get { return "知识 " + total + "   ·   待审 " + pending; }
            }

            public string State
            {
                get { return ModeName + "  ·  " + (!connected ? "未接入" : enabled ? "已开启" : "已暂停"); }
            }

            public string ModeName
            {
                get { return mode == "smart" ? "智能归档" : mode == "manual" ? "逐条审核" : "归档方式未知"; }
            }
        }

        private sealed class ImportSummary
        {
            public string project { get; set; }
            public string source { get; set; }
            public int markdown { get; set; }
            public int archive { get; set; }
            public int codex { get; set; }
            public int duplicates { get; set; }
            public int skipped { get; set; }
            public int stored { get; set; }
            public string preview { get; set; }
            public string[] examples { get; set; }
        }

        private sealed class Revision
        {
            public long id { get; set; }
            public string project { get; set; }
            public string topic { get; set; }
            public string title { get; set; }
            public string body { get; set; }
            public string status { get; set; }
            public string source { get; set; }
            public string quote { get; set; }
            public bool automatic { get; set; }
            public int version { get; set; }
            public int offset { get; set; }
            public int? next_offset { get; set; }
            public int total_chars { get; set; }
            public Dictionary<string, object> evidence { get; set; }
            public Dictionary<string, object> verification { get; set; }

            public string Label
            {
                get { return StatusName(status) + "   ·   #" + id; }
            }

            public bool CanRetire
            {
                get { return automatic && (status == "archived" || status == "conflict"); }
            }
        }

        /// <summary>只读取程序内嵌的界面资源，打开窗口不启动 WSL，也不探测任何实例。</summary>
        internal static Window Create()
        {
            using (var stream = typeof(Desktop).Assembly.GetManifestResourceStream("Desktop.xaml"))
            {
                var view = (Window)XamlReader.Load(stream);
                new Desktop(view);
                return view;
            }
        }

        /// <summary>绑定当前窗口的输入和操作，所有草稿及结果只保留在该窗口内。</summary>
        private Desktop(Window view)
        {
            window = view;
            results = Find<ListBox>("ResultsList");
            pending = Find<ListBox>("PendingList");
            projects = Find<ComboBox>("ProjectList");
            roots = Find<ComboBox>("RootList");
            projects.SelectionChanged += ProjectChanged;
            roots.SelectionChanged += ProjectChanged;
            Find<Button>("NewProject").Click += delegate { EditProject(); };
            foreach (var tab in new[] { "SearchTab", "InitTab", "AutoTab", "ReviewTab", "WriteTab", "ServiceTab" })
                Find<RadioButton>(tab).Checked += Navigate;
            Find<Button>("OpenService").Click += delegate { Find<RadioButton>("ServiceTab").IsChecked = true; };
            Find<Button>("OpenInit").Click += delegate { Find<RadioButton>("InitTab").IsChecked = true; };
            Find<CheckBox>("UseMarkdown").Click += delegate { ResetPreview(); };
            Find<CheckBox>("UseArchive").Click += delegate { ResetPreview(); };
            Find<CheckBox>("UseCodex").Click += delegate { ResetPreview(); };
            Find<Button>("OpenWrite").Click += delegate { Find<RadioButton>("WriteTab").IsChecked = true; };
            Find<Button>("OpenReview").Click += delegate { OpenList(false); };
            Find<Button>("OpenArchived").Click += delegate { OpenList(true); };
            Find<ComboBox>("ClientBox").SelectionChanged += delegate { ResetAuto(); };
            Find<ComboBox>("TargetBox").SelectionChanged += delegate { ResetAuto(); };
            pending.SelectionChanged += async delegate
            {
                if (!busy && pending.SelectedItem != null) await RunAsync("read-candidate");
            };

            foreach (var name in new[] { "Install", "Start", "Status", "Stop", "Register", "Preview", "Apply",
                                         "Projects", "Archive", "Legacy", "Mode", "SwitchList", "Retire",
                                         "AutoStatus", "Enable", "Disable", "Model", "Pending", "More", "Confirm", "Reject",
                                         "Search", "Remember", "Next", "Prev" })
            {
                var button = Find<Button>(name + "Button");
                button.Click += async delegate { await RunAsync((string)button.Tag); };
            }
            Find<TextBox>("QueryBox").KeyDown += async (sender, args) =>
            {
                if (args.Key != Key.Enter) return;
                args.Handled = true;
                await RunAsync("search");
            };
            results.SelectionChanged += async delegate
            {
                if (!busy && results.SelectedItem != null) await RunAsync("read");
            };
            foreach (var name in new[] { "DistroBox", "InstallDirBox", "ProjectBox", "RootBox" })
                Find<TextBox>(name).TextChanged += ScopeChanged;
        }

        /// <summary>从根窗口的名称范围取得控件，无需依赖编译生成的 XAML 类。</summary>
        private T Find<T>(string name) where T : FrameworkElement
        {
            return (T)window.FindName(name);
        }

        /// <summary>读取单行输入，正文保留原始缩进和换行。</summary>
        private string Value(string name)
        {
            return Find<TextBox>(name).Text.Trim();
        }

        /// <summary>从自动记忆页打开指定列表，保留同一条记录尚未提交的审核原因。</summary>
        private void OpenList(bool archived)
        {
            if (showingArchived != archived && !ChangeList()) return;
            Find<RadioButton>("ReviewTab").IsChecked = true;
        }

        /// <summary>两个列表共享阅读区，切换前清空对方的原文、原因、修订号及游标。</summary>
        private bool ChangeList()
        {
            if (Value("ReasonBox") != "" && !Confirm("切换记录列表", "切换会清空尚未提交的原因，确认切换吗？"))
                return false;
            showingArchived = !showingArchived;
            ResetPending();
            return true;
        }

        /// <summary>打开审核页时加载当前项目的待审记录，返回已选记录时保留未提交的原因。</summary>
        private async void Navigate(object sender, RoutedEventArgs args)
        {
            foreach (var page in new[] { "Search", "Init", "Auto", "Review", "Write", "Service" })
                Find<FrameworkElement>(page + "Page").Visibility =
                    Find<RadioButton>(page + "Tab").IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
            if (Find<RadioButton>("ReviewTab").IsChecked == true && candidate == null)
                await RunAsync("pending");
        }

        /// <summary>更换目标时清掉旧项目的查询和正文。草稿不丢弃，保存前要求核对新目标。</summary>
        private void ScopeChanged(object sender, TextChangedEventArgs args)
        {
            ResetPreview();
            ResetAuto();
            ResetPending();
            var name = ((TextBox)sender).Name;
            if (name == "RootBox")
                Find<ComboBox>("TargetBox").SelectedIndex = WindowsRoot() ? 0 : 1;
            if (name == "DistroBox" || name == "InstallDirBox")
            {
                SetService("服务未检查", "Muted", null);
                DisplayProjects(null);
            }
            draftMoved = Value("TopicBox") != "" || Value("TitleBox") != "" || Find<TextBox>("BodyBox").Text.Length != 0;
            Find<TextBox>("QueryBox").Clear();
            ResetSearch("在当前项目中查找", "首次使用这个目录，请先登记项目。登记不会自动导入文件。");
            Feedback("已切换目标，请核对项目标识与目录。");
        }

        /// <summary>清空旧修订和分页位置，统一展示初次使用、空结果和出错提示。</summary>
        private void ResetSearch(string title, string hint)
        {
            results.ItemsSource = null;
            detail = null;
            Find<TextBox>("DetailBody").Clear();
            foreach (var name in new[] { "DetailTitle", "DetailMeta", "VerificationText", "EvidencePath" })
            {
                var label = Find<TextBlock>(name);
                label.Text = "";
                label.ToolTip = null;
            }
            Find<FrameworkElement>("ResultsPanel").Visibility = Visibility.Collapsed;
            Find<TextBlock>("WelcomeTitle").Text = title;
            Find<TextBlock>("WelcomeHint").Text = hint;
            Find<FrameworkElement>("Welcome").Visibility = Visibility.Visible;
        }

        /// <summary>状态栏可显示完整错误，长时间操作期间保持可见。</summary>
        private void Feedback(string text, string color = "Muted")
        {
            var line = Find<TextBlock>("FeedbackText");
            line.Foreground = (Brush)window.FindResource(color);
            line.Text = text;
        }

        /// <summary>服务状态仅来自显式操作，状态检查的计数覆盖整个实例。</summary>
        private void SetService(string state, string color, Dictionary<string, long> counts)
        {
            Find<Ellipse>("ServiceDot").Fill = (Brush)window.FindResource(color);
            Find<TextBlock>("ServiceState").Text = state;
            Find<TextBlock>("ProjectCount").Text = counts == null ? "—" : counts["projects"].ToString();
            Find<TextBlock>("RevisionCount").Text = counts == null ? "—" : counts["revisions"].ToString();
            Find<TextBlock>("PendingCount").Text = counts == null ? "—" : counts["pending"].ToString();
        }

        /// <summary>安装、停服、接入变更或草稿目标改变时展示影响范围，默认取消。</summary>
        private bool Confirm(string title, string text)
        {
            return MessageBox.Show(window, text, title, MessageBoxButton.OKCancel, MessageBoxImage.Question,
                                   MessageBoxResult.Cancel) == MessageBoxResult.OK;
        }

        /// <summary>传给 WSL 的正文只走标准输入，安装和停止操作无需解释返回文本。</summary>
        private Task<string> Request(string action, object input = null)
        {
            return Bridge.RunAsync(Value("DistroBox"), Value("InstallDirBox"), action, Value("ProjectBox"),
                                   Value("RootBox"), input == null ? null : json.Serialize(input));
        }

        /// <summary>同一窗口一次只允许一个操作。禁用整个输入区，避免读写过程中项目或实例发生变化。</summary>
        private async Task RunAsync(string action)
        {
            if (busy) return;
            string target = Value("DistroBox") + "  ·  " + Value("InstallDirBox");
            if (action == "install" && !Confirm("安装知识大脑", target +
                "\n\n请先准备启用 systemd 的 WSL2 Ubuntu 24.04。安装会在该目录部署引擎，并联网下载依赖与模型，可能需要较长时间。\n\n确认安装吗？"))
                return;
            if (action == "stop" && !Confirm("停止本地服务", target + "\n\n停止后，使用此实例的客户端将暂时无法搜索。确认停止吗？"))
                return;

            busy = true;
            Find<Grid>("WorkArea").IsEnabled = false;
            Find<ProgressBar>("BusyBar").Visibility = Visibility.Visible;
            try
            {
                switch (action)
                {
                    case "install":
                        Feedback("正在安装引擎并下载模型，请保持网络连接和窗口开启。");
                        await Request(action);
                        SetService("已安装", "Muted", null);
                        Feedback("安装完成。请点击“启动”，再登记左侧项目。", "Good");
                        break;
                    case "stop":
                        Feedback("正在停止本地服务…");
                        await Request(action);
                        SetService("服务已停止", "Muted", null);
                        DisplayProjects(null);
                        ResetAuto();
                        ResetPending();
                        ResetSearch("本地服务已停止", "重新启动服务后即可搜索已登记的项目。");
                        Feedback("已停止此实例，磁盘上的知识仍然保留。");
                        break;
                    case "start":
                    case "status":
                        Feedback(action == "start" ? "正在启动服务并加载模型…" : "正在检查服务状态…");
                        var info = json.Deserialize<ServiceInfo>(await Request(action));
                        SetService(info.ready ? "服务就绪" : "服务未就绪", info.ready ? "Good" : "Warn", info.counts);
                        if (info.ready) await RefreshProjectsAsync();
                        if (info.ready && results.Items.Count == 0)
                            ResetSearch("在当前项目中查找", "第一次使用请先登记项目，再从本地资料初始化知识。");
                        Feedback(info.ready ? "服务已就绪。新项目请先在左侧登记。" : "服务尚未就绪，请稍后再检查状态。");
                        break;
                    case "register":
                        Feedback("正在登记项目目录…");
                        var registration = json.Deserialize<Revision>(await Request(action));
                        ResetPreview();
                        ResetSearch("项目已登记", "可从项目文档和 Codex 历史初始化知识，也可以手动记录。");
                        Feedback("已登记项目 " + registration.project + "，可点击“初始化本地知识”预览。", "Good");
                        await RefreshProjectsAsync();
                        break;
                    case "projects":
                        Feedback("正在读取本机已登记项目…");
                        await RefreshProjectsAsync(true);
                        break;
                    case "mode":
                        await ModeAsync(target);
                        break;
                    case "archive":
                    case "legacy":
                        await ArchiveAsync(target, action == "legacy");
                        break;
                    case "preview":
                    case "apply":
                        await InitializeAsync(action == "apply");
                        break;
                    case "remember":
                        await RememberAsync(target);
                        break;
                    case "auto-status":
                    case "enable":
                    case "disable":
                        await ConnectionAsync(action == "auto-status" ? "status" : action, target);
                        break;
                    case "summary-model":
                        if (!Confirm("下载本地摘要模型", target + "\n\n" + Find<TextBlock>("ModelHint").Text +
                            "\n\n下载仅用于本实例，不会启用任何助手。确认下载吗？"))
                            break;
                        Feedback("正在下载并校验本地摘要模型，请保持网络连接和窗口开启。");
                        await Request(action);
                        ResetAuto();
                        ShowModel(true);
                        Feedback("摘要模型已下载，请检查接入状态。", "Good");
                        break;
                    case "pending":
                    case "more":
                        await PendingAsync(action == "more");
                        break;
                    case "switch-list":
                        if (ChangeList()) await PendingAsync(false);
                        break;
                    case "read-candidate":
                        await CandidateAsync();
                        break;
                    case "confirm":
                    case "reject":
                    case "retire":
                        await ReviewAsync(action);
                        break;
                    case "search":
                        await SearchAsync();
                        break;
                    case "read":
                    case "next":
                    case "prev":
                        int offset = action == "next" ? detail.next_offset.Value :
                                     action == "prev" ? Math.Max(0, detail.offset - PageSize) : 0;
                        await ReadAsync(offset);
                        Feedback("已读取修订 #" + detail.id + "。");
                        break;
                }
            }
            catch (Exception error)
            {
                if (action == "install" || action == "start" || action == "status" || action == "stop")
                    SetService("状态未知", "Warn", null);
                if (action == "search" && results.Items.Count == 0)
                    ResetSearch("未能完成搜索", "请检查本地服务状态，核对项目标识和已登记的目录。");
                Feedback(error.Message, "Error");
            }
            finally
            {
                Find<ProgressBar>("BusyBar").Visibility = Visibility.Collapsed;
                Find<Grid>("WorkArea").IsEnabled = true;
                busy = false;
            }
        }

        /// <summary>只把 WSL 的本地盘符映射路径作为 Windows 原生助手的默认目标。</summary>
        private bool WindowsRoot()
        {
            return Regex.IsMatch(Value("RootBox"), @"\A/mnt/[a-z](/|$)");
        }

        /// <summary>只在项目标识和目录均匹配时回选。示例别名仅使用当前引擎返回的真实目录。</summary>
        private void DisplayProjects(Project[] items, string exampleRoot = null)
        {
            updatingProjects = true;
            try
            {
                projects.ItemsSource = items;
                string root = Value("RootBox");
                if (root == "@example" && !String.IsNullOrEmpty(exampleRoot)) root = exampleRoot;
                var match = items == null ? null : Array.Find(items, entry =>
                    entry.project == Value("ProjectBox") && Array.IndexOf(entry.roots, root) >= 0);
                if (match != null && Value("RootBox") == "@example")
                {
                    // 回显别名不代表用户切换项目，保留当前草稿和操作回执。
                    var box = Find<TextBox>("RootBox");
                    box.TextChanged -= ScopeChanged;
                    box.Text = root;
                    box.TextChanged += ScopeChanged;
                }
                projects.SelectedItem = match;
                DisplayRoots(match, root);
            }
            finally
            {
                updatingProjects = false;
            }
        }

        /// <summary>整个项目共享开关，单个目录只决定当前读写和客户端接入范围。</summary>
        private void DisplayRoots(Project entry, string root)
        {
            Find<StackPanel>("ProjectControls").Visibility = entry == null ? Visibility.Collapsed : Visibility.Visible;
            Find<StackPanel>("ProjectEditor").Visibility = entry == null ? Visibility.Visible : Visibility.Collapsed;
            Find<TextBlock>("ProjectHint").Visibility = entry == null ? Visibility.Visible : Visibility.Collapsed;
            roots.ItemsSource = entry == null ? null : entry.roots;
            roots.SelectedItem = root;
            ShowMode(entry);
            Find<Border>("LegacyPanel").Visibility = entry != null && !entry.connected ? Visibility.Visible : Visibility.Collapsed;
            if (entry == null) return;
            Find<Button>("LegacyButton").Content = entry.enabled ? "暂停旧版采集" : "允许旧版采集";
            Find<TextBlock>("LegacyState").Text = entry.enabled ? "旧版采集权限  ·  已允许" : "旧版采集权限  ·  已暂停";
            var button = Find<Button>("ArchiveButton");
            button.Content = !entry.connected ? "前往接入助手" : entry.enabled ? "关闭自动归档" : "开启自动归档";
            button.ToolTip = !entry.connected ? "请先在自动记忆页为项目目录接入至少一个助手。" :
                "影响本项目的全部目录和已接入助手，已归档和已确认的知识仍可召回。";
        }

        /// <summary>显示项目级归档方式。未登记和旧引擎没有可用的模式信息，不能猜测或写入。</summary>
        private void ShowMode(Project entry)
        {
            bool ready = entry != null && (entry.mode == "smart" || entry.mode == "manual");
            Find<StackPanel>("ModeActions").Visibility = ready ? Visibility.Visible : Visibility.Collapsed;
            var title = Find<TextBlock>("ModeTitle");
            var hint = Find<TextBlock>("ModeHint");
            if (!ready)
            {
                title.Text = "项目归档方式";
                hint.Text = entry == null ? "请在左侧登记项目，或点「刷新」选择已登记项目。" : "请升级到 4.2.1 引擎后刷新项目。";
                return;
            }
            bool smart = entry.mode == "smart";
            title.Text = entry.ModeName + "   ·   自动归档 " + entry.archived + " 条    待审 " + entry.pending + " 条";
            hint.Text = smart ? "新对话中明确的用户决定、纠正和实测经验可直接归档并召回。提议、疑问、含糊或冲突的内容仍需审核。"
                              : "新对话提炼出的记录均先待审，确认后才能召回。切换方式不改变已有记录。";
            Find<Button>("ModeButton").Content = smart ? "切换为逐条审核" : "切换为智能归档";
        }

        /// <summary>只为当前已登记项目切换提炼结果的处理方式，不联动暂停开关或助手配置。</summary>
        private async Task ModeAsync(string instance)
        {
            var entry = (Project)projects.SelectedItem;
            if (entry == null || entry.project != Value("ProjectBox") || (string)roots.SelectedItem != Value("RootBox") ||
                (entry.mode != "smart" && entry.mode != "manual"))
                return;
            string mode = entry.mode == "smart" ? "manual" : "smart";
            string effect = mode == "smart" ?
                "明确的用户决定、纠正和实测经验可直接归档，无需事先审核。助手可能将相关原句发给模型提供方。" :
                "新对话提炼出的内容将逐条待审，确认前不会自动召回。";
            if (!Confirm((string)Find<Button>("ModeButton").Content, instance + "\n\n项目 " + entry.project +
                " 的全部 " + entry.roots.Length + " 个目录\n" + effect +
                "\n\n保留已有记录、接入和暂停状态，不影响其他项目。确认切换吗？"))
                return;
            Feedback("正在更新项目归档方式…");
            var response = await Request("auto", new { action = "mode", mode });
            DisplayProjects(json.Deserialize<ProjectList>(response).projects);
            var updated = (Project)projects.SelectedItem;
            if (updated == null || updated.project != entry.project || updated.mode != mode)
                throw new InvalidOperationException("无法核实归档方式，请刷新项目列表。");
            Feedback("项目 " + entry.project + " 已切换为" + updated.ModeName + "，采集开关保持不变。", "Good");
        }

        /// <summary>提交写操作后顺带更新统计。列表刷新失败时保留原操作的成功回执。</summary>
        private async Task RefreshProjectsAsync(bool explicitRequest = false)
        {
            try
            {
                var result = await Request("projects", new { action = "projects" });
                var data = json.Deserialize<ProjectList>(result);
                var items = data.projects;
                DisplayProjects(items, data.example_root);
                if (explicitRequest)
                    Feedback(items.Length == 0 ? "尚无已登记项目，请先在左侧登记。" :
                        "已加载 " + items.Length + " 个项目。知识总数包含已确认、智能归档和待审记录。");
            }
            catch
            {
                DisplayProjects(null);
                if (explicitRequest) throw;
                Feedback(Find<TextBlock>("FeedbackText").Text + " 项目统计未更新，请刷新。", "Warn");
            }
        }

        /// <summary>主动切换前先保护未保存内容，同意后清空旧项目草稿，避免误写到新项目。</summary>
        private bool LeaveProject()
        {
            if ((Value("TopicBox") != "" || Value("TitleBox") != "" || Value("BodyBox") != "" || Value("ReasonBox") != "") &&
                !Confirm("切换项目或目录", "切换将清空未保存的知识草稿和审核原因。确认切换吗？"))
                return false;
            // 清除撤销历史，防止在另一项目中按 Ctrl+Z 找回旧项目输入。
            foreach (var name in new[] { "TopicBox", "TitleBox", "BodyBox", "ReasonBox", "QueryBox" })
            {
                var box = Find<TextBox>(name);
                box.IsUndoEnabled = false;
                box.Clear();
                box.IsUndoEnabled = true;
            }
            return true;
        }

        /// <summary>选择项目时默认使用该项目第一个登记目录，选择其他目录时保留项目标识。</summary>
        private void ProjectChanged(object sender, SelectionChangedEventArgs args)
        {
            var entry = (Project)projects.SelectedItem;
            if (updatingProjects || entry == null || entry.roots.Length == 0) return;
            var root = sender == projects ? entry.roots[0] : (string)roots.SelectedItem;
            if (root == null) return;
            if (!LeaveProject())
            {
                DisplayProjects((Project[])projects.ItemsSource);
                return;
            }
            updatingProjects = true;
            try
            {
                Find<TextBox>("ProjectBox").Text = entry.project;
                Find<TextBox>("RootBox").Text = root;
                DisplayRoots(entry, root);
                Feedback("当前项目 " + entry.project + "  ·  " + root);
            }
            finally
            {
                updatingProjects = false;
            }
        }

        /// <summary>返回登记表单，可为同一项目追加目录或输入新的项目标识。</summary>
        private void EditProject()
        {
            if (!LeaveProject()) return;
            projects.SelectedItem = null;
            DisplayRoots(null, null);
            Find<TextBox>("RootBox").Clear();
            Feedback("为当前项目添加目录，或修改标识登记新项目。");
        }

        /// <summary>旧版手动钩子与新版助手共用项目开关。未接入新版的用户仍可单独暂停或恢复旧版入口。</summary>
        private async Task ArchiveAsync(string instance, bool legacy)
        {
            var entry = (Project)projects.SelectedItem;
            if (entry == null || entry.project != Value("ProjectBox") || (string)roots.SelectedItem != Value("RootBox"))
                return;
            if (!entry.connected && !legacy)
            {
                Find<RadioButton>("AutoTab").IsChecked = true;
                Feedback("请选择助手检查接入状态。仅使用旧版钩子时，可在本页管理旧版采集权限。");
                return;
            }
            if (legacy && entry.connected) return;
            string name = (string)Find<Button>(legacy ? "LegacyButton" : "ArchiveButton").Content;
            string effect = entry.enabled ? "将停止采集与提炼，清除本项目所有目录中未提炼的对话。已有候选和已确认知识保留。" :
                "已接入的助手将采集新对话，按项目设置处理。自动归档内容可随上下文发给模型提供方。未安装模型时将在本机排队。";
            if (legacy)
                effect = (entry.enabled ? "暂停项目采集，清除未提炼的对话，保留已有候选和知识。" :
                    "允许已手动配置的 KB_LEARN 钩子提交用户原句。没有旧版钩子就不会采集。") +
                    "此设置也适用于以后接入的新版助手，不会安装或移除钩子。";
            if (!Confirm(name, instance + "\n\n" + entry.project + " 的全部 " + entry.roots.Length + " 个目录\n" +
                effect + "已有知识仍可召回，其他项目不受影响。\n\n确认" + name + "吗？"))
                return;
            Feedback("正在更新项目归档设置…");
            var response = await Request("auto", new { action = "archive", enabled = !entry.enabled });
            DisplayProjects(json.Deserialize<ProjectList>(response).projects);
            ResetAuto();
            Feedback("项目 " + entry.project + " 已" + name + "。", "Good");
        }

        /// <summary>接入状态属于当前项目、助手和环境组合。目标变更后须重新核对才能操作。</summary>
        private void ResetAuto()
        {
            Find<TextBlock>("AutoState").Text = "尚未检查接入状态";
            Find<TextBlock>("AutoDetails").Text = Find<ComboBox>("TargetBox").SelectedIndex == 0 && !WindowsRoot()
                ? "Windows 原生助手需要 /mnt/c/... 等盘符路径。请选 WSL，或检查并撤销旧接入。"
                : "检查会读取当前项目与助手配置，不修改设置。";
            Find<TextBlock>("ModelState").Text = "本地摘要模型";
            Find<Button>("ModelButton").IsEnabled = true;
            Find<Button>("EnableButton").IsEnabled = false;
            Find<Button>("DisableButton").IsEnabled = false;
        }

        /// <summary>下载与启用接入相互独立，明确提示没有本地模型时的处理方式。</summary>
        private void ShowModel(bool ready)
        {
            Find<TextBlock>("ModelState").Text = ready ? "本地摘要模型已就绪" : "模型未就绪，待处理的对话将继续排队";
            Find<Button>("ModelButton").IsEnabled = !ready;
        }

        /// <summary>用户确认后才修改当前助手的用户级配置，项目范围和全局影响分别说明。</summary>
        private async Task ConnectionAsync(string action, string instance)
        {
            var client = (ComboBoxItem)Find<ComboBox>("ClientBox").SelectedItem;
            var target = (ComboBoxItem)Find<ComboBox>("TargetBox").SelectedItem;
            string scope = client.Content + "  ·  " + target.Content + "\n" + instance +
                           "\n" + Value("ProjectBox") + "  ·  " + Value("RootBox");
            string config = (string)client.Tag == "dsh" ? "插件（.dsh/cordis.patch.yml）" :
                (string)client.Tag == "codex" ? "钩子（.codex/hooks.json）" : "钩子（.claude/settings.json）";
            if (action == "enable" && !Confirm("安装并启用自动记忆", scope +
                "\n\n将为所选助手添加用户级" + config + "，保留原配置。仅接入选定项目目录。" +
                "项目开启自动归档后，会采集用户与助手的新对话，在本机提炼。智能归档方式下，明确的用户原句可直接归档。" +
                "\n\n请仅在可信项目中使用。敏感信息过滤可能遗漏，助手可能将自动归档和人工确认的内容发给模型提供方。" +
                "\n\n重启助手后，请亲自核对并信任接入项。确认启用吗？"))
                return;
            if (action == "disable" && !Confirm("关闭并撤销自动记忆", scope +
                "\n\n关闭此助手在当前目录的接入，清除对应的未提炼事件，保留候选和已有知识。" +
                "若这是该助手最后一个接入项目，还将移除知识大脑添加的用户级接入项。其他助手配置保留。确认关闭吗？"))
                return;

            ResetAuto();
            Feedback(action == "status" ? "正在检查接入状态…" : "正在更新助手配置…");
            var request = new { action, client = (string)client.Tag, target = (string)target.Tag };
            var state = json.Deserialize<AutoStatus>(await Request("auto", request));
            bool unavailable = !String.IsNullOrEmpty(state.unavailable) || (string)target.Tag == "windows" && !WindowsRoot();
            string installed = state.installed ? "已安装" : "未安装";
            string binding = unavailable ? "此目录不可用" : state.enabled ? "此目录已接入" : "此目录未接入";
            Find<TextBlock>("AutoState").Text = installed + "  ·  " + binding +
                "     待处理 " + state.queued + "    失败 " + state.failed + "    待审 " + state.pending;
            Find<TextBlock>("AutoDetails").Text = state.message;
            Find<Button>("EnableButton").IsEnabled = !unavailable && (!state.enabled || !state.installed);
            Find<Button>("DisableButton").IsEnabled = state.enabled;
            ShowModel(state.model_ready);
            bool warn = unavailable || state.failed > 0 || state.enabled && state.archive_enabled && !state.model_ready;
            Feedback(state.message, warn ? "Warn" : "Muted");
            if (action != "status") await RefreshProjectsAsync();
        }

        /// <summary>选择变化或读取异常时隐藏旧依据，清除审核原因，避免误审其他条目。</summary>
        private void ResetCandidate(string hint)
        {
            candidate = null;
            Find<FrameworkElement>("ReviewDetail").Visibility = Visibility.Collapsed;
            Find<TextBlock>("ReviewHint").Text = hint;
            Find<TextBox>("ReasonBox").Clear();
            Find<TextBox>("ReviewBody").Clear();
            Find<TextBox>("ReviewQuote").Clear();
            Find<TextBlock>("ReviewSource").Text = "";
            Find<TextBlock>("ReviewTitle").Text = "";
        }

        /// <summary>清空列表和翻页位置，防止跨实例使用相同的修订号。</summary>
        private void ResetPending()
        {
            pending.Items.Clear();
            nextAfter = null;
            Find<Button>("MoreButton").Visibility = Visibility.Collapsed;
            Find<TextBlock>("ReviewHeading").Text = showingArchived ? "自动归档记录" : "审核候选";
            Find<TextBlock>("ReviewCaption").Text = showingArchived ? "核对原句与来源，发现不适用的内容可撤销归档。" : "仅显示当前项目。请先核对来源和原文。";
            Find<Button>("SwitchListButton").Content = showingArchived ? "返回待审" : "查看自动归档";
            Find<TextBlock>("ReasonLabel").Text = showingArchived ? "撤销原因（必填）" : "审核原因（必填）";
            Find<Button>("RetireButton").Visibility = showingArchived ? Visibility.Visible : Visibility.Collapsed;
            Find<Button>("ConfirmButton").Visibility = showingArchived ? Visibility.Collapsed : Visibility.Visible;
            Find<Button>("RejectButton").Visibility = showingArchived ? Visibility.Collapsed : Visibility.Visible;
            Find<TextBlock>("PendingTotal").Text = showingArchived ? "自动归档" : "待审记录";
            ResetCandidate("刷新列表，选择要核对的记录。");
        }

        /// <summary>列表数量按已加载记录计算，存在下一页时用加号说明。</summary>
        private void UpdateListCount()
        {
            string name = showingArchived ? "自动归档" : "待审记录";
            Find<TextBlock>("PendingTotal").Text = name + "  " + pending.Items.Count + (nextAfter.HasValue ? "+" : "");
        }

        /// <summary>按引擎返回的游标加载下一批记录，加载更多时保留当前选择。</summary>
        private async Task PendingAsync(bool more)
        {
            if (more && !nextAfter.HasValue) return;
            if (!more) ResetPending();
            string name = showingArchived ? "自动归档记录" : "待审记录";
            Feedback("正在读取当前项目的" + name + "…");
            var request = new { action = showingArchived ? "archived" : "pending", after = nextAfter ?? 0 };
            var page = json.Deserialize<PendingPage>(await Request("auto", request));
            foreach (var item in page.items)
                pending.Items.Add(item);
            nextAfter = page.next_after;
            Find<Button>("MoreButton").Visibility = nextAfter.HasValue ? Visibility.Visible : Visibility.Collapsed;
            UpdateListCount();
            if (candidate == null)
                ResetCandidate(pending.Items.Count == 0 ? "当前项目没有" + name + "。" : "选择左侧记录，查看正文和原文依据。");
            Feedback("已加载 " + pending.Items.Count + " 条" + name + "。");
        }

        /// <summary>逐条回读完整依据。来源变化等异常状态不得直接确认。</summary>
        private async Task CandidateAsync()
        {
            var selected = (Revision)pending.SelectedItem;
            ResetCandidate("正在核对记录…");
            Feedback("正在读取修订 #" + selected.id + "…");
            try
            {
                var request = new { action = "read", selected.id };
                var entry = json.Deserialize<Revision>(await Request("auto", request));
                // 以详情中的当前状态判定能否撤销，禁止把已人工确认或已撤销的记录当作自动归档。
                if (entry.id != selected.id || entry.status == "confirmed" || entry.status == "rejected" ||
                    entry.status == "retired" || showingArchived != entry.CanRetire ||
                    !showingArchived && entry.status == "archived")
                    throw new InvalidOperationException("记录状态已变化，请刷新列表。");
                bool valid = entry.status == "candidate";
                Find<TextBlock>("ReviewMeta").Text = entry.Label + (valid || showingArchived ? "" : "    来源需复核，暂不能确认");
                Find<TextBlock>("ReviewTitle").Text = entry.title;
                Find<TextBox>("ReviewBody").Text = entry.body;
                Find<TextBlock>("ReviewSource").Text = entry.source == "manual" ? "手动记录" : entry.source;
                Find<TextBox>("ReviewQuote").Text = String.IsNullOrWhiteSpace(entry.quote) ? "此记录没有原文摘录。" : entry.quote;
                Find<Button>("ConfirmButton").IsEnabled = valid;
                Find<TextBlock>("ReviewHint").Text = "";
                Find<FrameworkElement>("ReviewDetail").Visibility = Visibility.Visible;
                Find<ScrollViewer>("ReviewScroll").ScrollToTop();
                candidate = entry;
                Feedback(showingArchived ? "请核对来源与原句。如需撤销，请填写原因。" : "请核对来源、原文和适用范围，再填写审核原因。");
            }
            catch
            {
                pending.SelectedIndex = -1;
                ResetCandidate("未能读取该记录，请重新选择或刷新列表。");
                throw;
            }
        }

        /// <summary>仅针对已回读的同一条记录提交审核。成功后移除该行，使下一条必须重新选择。</summary>
        private async Task ReviewAsync(string action)
        {
            var selected = (Revision)pending.SelectedItem;
            bool retire = action == "retire";
            if (candidate == null || selected == null || selected.id != candidate.id || retire != showingArchived ||
                retire && !candidate.CanRetire ||
                action == "confirm" && candidate.status != "candidate")
                return;
            var reason = Value("ReasonBox");
            if (reason == "")
            {
                Feedback(retire ? "请填写撤销原因。" : "请填写审核原因。", "Warn");
                return;
            }
            if (retire && !Confirm("撤销自动归档", "项目 " + Value("ProjectBox") + "  ·  #" + selected.id +
                "\n" + candidate.title + "\n\n撤销后将停止自动召回此条记录，保留历史与撤销原因。已发送给助手或模型提供方的内容无法收回。确认撤销吗？"))
                return;
            Feedback(retire ? "正在撤销自动归档…" : "正在保存审核结果…");
            var response = await Request("auto", new { action, selected.id, reason });
            var result = json.Deserialize<Dictionary<string, bool>>(response);
            if (!result["ok"]) throw new InvalidOperationException("审核未保存，请核对状态和依据。");
            pending.Items.Remove(selected);
            // 旧引擎仅返回 ok。新版若仍有竞争结论，明确提示审核已经保存但尚不能召回。
            bool conflict = result.ContainsKey("conflict") && result["conflict"];
            string outcome = (retire ? "已撤销自动归档" : action == "confirm" ? "已确认" : "已拒绝") + "修订 #" + selected.id + "。";
            if (conflict) outcome += "同一主题仍有冲突，暂不自动召回。请核对同主题的其他修订。";
            UpdateListCount();
            ResetCandidate(outcome + (pending.Items.Count > 0 ? "请选择下一条。" : nextAfter.HasValue ? "请加载更多。" : "列表已处理完毕。"));
            ResetSearch("重新查找项目知识", "审核结果已变化，请重新搜索。");
            ResetAuto();
            Feedback(outcome, conflict ? "Warn" : "Good");
            await RefreshProjectsAsync();
        }

        /// <summary>目标或来源一旦变化，旧摘要立即失效，必须重新预览。</summary>
        private void ResetPreview()
        {
            previewDigest = null;
            Find<Button>("ApplyButton").IsEnabled = false;
            Find<Button>("PreviewButton").IsEnabled = Find<CheckBox>("UseMarkdown").IsChecked == true ||
                                                     Find<CheckBox>("UseArchive").IsChecked == true ||
                                                     Find<CheckBox>("UseCodex").IsChecked == true;
            Find<TextBlock>("InitSummary").Text = "预览不会写入知识库";
            Find<TextBlock>("InitDetails").Text = "只在本机检查所选来源。确认前请核对项目和目录。";
        }

        /// <summary>向当前 WSL 引擎提交来源和一次预览摘要，核对返回目标后展示数量和文档路径。</summary>
        private async Task InitializeAsync(bool apply)
        {
            bool markdown = Find<CheckBox>("UseMarkdown").IsChecked == true;
            bool archive = Find<CheckBox>("UseArchive").IsChecked == true;
            bool codex = Find<CheckBox>("UseCodex").IsChecked == true;
            if ((!markdown && !codex && !archive) || (apply && String.IsNullOrEmpty(previewDigest))) return;
            var sources = new List<string>();
            if (markdown) sources.Add("markdown");
            if (codex) sources.Add("codex");
            if (archive) sources.Add("archive");
            string source = String.Join(",", sources);
            string input = source + (apply ? " " + previewDigest : "") + "\n";
            ResetPreview();
            Feedback(apply ? "正在核对来源并建立本地索引…" : "正在检查所选来源，尚未写入…");
            string result = await Bridge.RunAsync(Value("DistroBox"), Value("InstallDirBox"), "init",
                                                  Value("ProjectBox"), Value("RootBox"), input);
            var data = json.Deserialize<ImportSummary>(result);
            if (data.project != Value("ProjectBox") || data.source != source)
                throw new InvalidOperationException("返回的项目或来源不匹配，请重新预览。");
            if (apply)
            {
                ResetSearch("已导入 " + data.stored + " 条待审知识", "输入项目中的关键词，核对搜索结果和来源。");
                Find<RadioButton>("SearchTab").IsChecked = true;
                Feedback("已写入 " + data.stored + " 条，跳过 " + data.duplicates + " 条重复记录。", "Good");
                await RefreshProjectsAsync();
                return;
            }
            int total = data.markdown + data.archive + data.codex;
            Find<TextBlock>("InitSummary").Text = "预计新增 " + total + " 条    ·    普通文档 " + data.markdown +
                                                 " 份    ·    归档 " + data.archive + " 份    ·    用户原句 " + data.codex + " 条";
            string details = "重复 " + data.duplicates + " 条，跳过 " + data.skipped + " 个文件或目录。";
            if (data.examples != null && data.examples.Length > 0)
                details += "\n文档示例    " + String.Join("、", data.examples);
            if (total == 0)
                details += Value("RootBox") == "@example" ? "\n示例目录只有配置文件，请在左侧登记自己的项目目录。" :
                           "\n请检查所选目录和资料来源，或确认资料是否已全部导入。";
            Find<TextBlock>("InitDetails").Text = details;
            previewDigest = data.preview;
            Find<Button>("ApplyButton").IsEnabled = total > 0 && !String.IsNullOrEmpty(previewDigest);
            Feedback("预览完成，尚未写入。");
        }

        /// <summary>手动记录不带文件证据。写入成功后才清空草稿，失败时保留正文方便修改。</summary>
        private async Task RememberAsync(string target)
        {
            string topic = Value("TopicBox"), title = Value("TitleBox"), body = Find<TextBox>("BodyBox").Text;
            if (topic == "" || title == "" || String.IsNullOrWhiteSpace(body))
            {
                Feedback("请填写主题、标题和正文。", "Warn");
                return;
            }
            if (draftMoved && !Confirm("核对草稿的保存位置", "编辑草稿后修改了目标。确认保存到以下项目吗？\n\n" +
                target + "\n" + Value("ProjectBox") + "  ·  " + Value("RootBox")))
                return;

            Feedback("正在保存待审记录…");
            var item = json.Deserialize<Revision>(await Request("remember", new { topic, title, body }));
            Find<TextBox>("TopicBox").Clear();
            Find<TextBox>("TitleBox").Clear();
            Find<TextBox>("BodyBox").Clear();
            draftMoved = false;
            ResetSearch("新记录已保存", "可用标题或正文中的关键词查找这条待审记录。");
            Feedback("已保存到 " + Value("ProjectBox") + "，修订 #" + item.id + " 待审。", "Good");
            await RefreshProjectsAsync();
        }

        /// <summary>只在用户发起搜索时访问引擎，自动展开首条。无结果时不扩大项目范围。</summary>
        private async Task SearchAsync()
        {
            string query = Value("QueryBox");
            if (query == "")
            {
                Feedback("请先输入问题或关键词。", "Warn");
                return;
            }
            ResetSearch("正在搜索…", "正在查找当前项目内的相关修订。");
            Feedback("正在搜索 " + Value("ProjectBox") + "…");
            var response = json.Deserialize<Matches>(await Request("search", new { query, limit = 12 }));
            if (response.hits.Length == 0)
            {
                ResetSearch("没有匹配的记录", "请尝试更短的关键词，或检查当前项目是否已有知识。");
                Feedback("当前项目没有匹配项。");
                return;
            }

            string mode = response.mode == "keyword" ? "关键词" : response.mode == "rerank" ? "混合精排" : "混合检索";
            Find<TextBlock>("ModeText").Text = mode;
            Find<TextBlock>("ResultCount").Text = "搜索结果  " + response.hits.Length;
            Find<FrameworkElement>("Welcome").Visibility = Visibility.Collapsed;
            Find<FrameworkElement>("ResultsPanel").Visibility = Visibility.Visible;
            results.ItemsSource = response.hits;
            results.SelectedIndex = 0;
            await ReadAsync(0);
            if (!String.IsNullOrEmpty(response.degraded))
                Feedback("部分检索能力不可用，本次使用" + mode + "。", "Warn");
            else
                Feedback("已找到 " + response.hits.Length + " 条记录，可点击结果查看原文。");
        }

        /// <summary>按后端字符游标读取正文，不用 UTF-16 字符串长度推算下一页。</summary>
        private async Task ReadAsync(int offset)
        {
            var selected = (Revision)results.SelectedItem;
            Feedback("正在读取修订 #" + selected.id + "…");
            var panel = Find<Grid>("DetailPanel");
            panel.Visibility = Visibility.Hidden;
            try
            {
                var request = new { selected.id, offset, limit = PageSize };
                detail = json.Deserialize<Revision>(await Request("read", request));
                if (detail.id != selected.id || detail.project != Value("ProjectBox"))
                    throw new InvalidOperationException("返回的项目或修订号不匹配，请重新搜索。");

                var title = Find<TextBlock>("DetailTitle");
                title.Text = detail.title;
                title.ToolTip = detail.title;
                var status = Find<TextBlock>("DetailStatus");
                status.Text = StatusName(detail.status);
                status.Foreground = (Brush)window.FindResource(detail.status == "confirmed" ? "Good" : "Warn");
                Find<TextBlock>("DetailMeta").Text = "#" + detail.id + "   ·   v" + detail.version + "   ·   " + detail.topic;
                ShowEvidence();
                var body = Find<TextBox>("DetailBody");
                body.Text = detail.body;
                body.ScrollToHome();
                Find<Button>("PrevButton").IsEnabled = detail.offset > 0;
                Find<Button>("NextButton").IsEnabled = detail.next_offset.HasValue;
                Find<TextBlock>("PageNumber").Text = (detail.offset / PageSize + 1) + " / " +
                                                     ((detail.total_chars + PageSize - 1) / PageSize);
                Find<FrameworkElement>("Pager").Visibility = detail.offset > 0 || detail.next_offset.HasValue
                    ? Visibility.Visible : Visibility.Collapsed;
                panel.Visibility = Visibility.Visible;
            }
            catch
            {
                // 允许用户再次选择同一行重试，避免把上一条正文误认成新结果。
                results.SelectedIndex = -1;
                throw;
            }
        }

        /// <summary>审阅状态和当前文件核验分开显示，文件一致并不能证明业务结论仍适用。</summary>
        private void ShowEvidence()
        {
            var proof = detail.verification;
            string code = (string)proof["status"];
            var line = Find<TextBlock>("VerificationText");
            line.Text = code == "match" ? "文件依据一致" : code == "changed" ? "文件依据已变更" :
                        code == "missing" ? "依据文件缺失" : code == "not_applicable" ? "无关联文件依据" : "依据无法核验";
            if (proof.ContainsKey("reason") && code != "not_applicable")
                line.Text += "  ·  " + proof["reason"];
            line.ToolTip = line.Text;
            line.Foreground = (Brush)window.FindResource(code == "match" ? "Good" : code == "not_applicable" ? "Muted" : "Warn");

            var path = Find<TextBlock>("EvidencePath");
            var source = detail.evidence;
            if (source.ContainsKey("origin") && (string)source["origin"] == "codex")
            {
                path.Visibility = Visibility.Visible;
                path.Text = "Codex 会话 " + source["file_id"] + "   ·   事件行 " + source["event_line"] +
                            "   ·   发言第 " + source["line"] + " 行";
                path.ToolTip = path.Text;
                return;
            }
            path.Visibility = source.ContainsKey("path") ? Visibility.Visible : Visibility.Collapsed;
            if (path.Visibility == Visibility.Visible)
            {
                path.Text = (string)source["path"];
                if (source.ContainsKey("start") && source["start"] != null)
                {
                    string lines = source["start"].ToString();
                    if (source.ContainsKey("end") && source["end"] != null && source["end"].ToString() != lines)
                        lines += "–" + source["end"];
                    path.Text += "   ·   第 " + lines + " 行";
                }
                path.ToolTip = path.Text;
            }
        }

        /// <summary>按引擎综合状态展示警示，绝不把未知状态当成已确认。</summary>
        private static string StatusName(string code)
        {
            switch (code)
            {
                case "candidate": return "待审";
                case "archived": return "智能归档";
                case "confirmed": return "已确认";
                case "rejected": return "已拒绝";
                case "retired": return "已退役";
                case "superseded": return "已替代";
                case "changed": return "依据已变更";
                case "missing": return "依据缺失";
                case "unavailable": return "依据不可用";
                case "conflict": return "结论冲突";
                case "scope_changed": return "适用范围变化";
                case "invalid_review": return "复核失效";
                case "invalid_declaration": return "声明无效";
                case "comparison_limited": return "核验受限";
                default: return "需复核";
            }
        }
    }
}
