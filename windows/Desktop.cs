// 桌面端只负责用户交互。实例绑定、文件核验和项目边界均由本地引擎执行。
using System;
using System.Collections.Generic;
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
        private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
        private bool busy;
        private bool draftMoved;
        private Revision detail;
        private string previewDigest;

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
            foreach (var tab in new[] { "SearchTab", "InitTab", "WriteTab", "ServiceTab" })
                Find<RadioButton>(tab).Checked += Navigate;
            Find<Button>("OpenService").Click += delegate { Find<RadioButton>("ServiceTab").IsChecked = true; };
            Find<Button>("OpenInit").Click += delegate { Find<RadioButton>("InitTab").IsChecked = true; };
            Find<CheckBox>("UseMarkdown").Click += delegate { ResetPreview(); };
            Find<CheckBox>("UseArchive").Click += delegate { ResetPreview(); };
            Find<CheckBox>("UseCodex").Click += delegate { ResetPreview(); };
            Find<Button>("OpenWrite").Click += delegate { Find<RadioButton>("WriteTab").IsChecked = true; };

            foreach (var name in new[] { "Install", "Start", "Status", "Stop", "Register", "Preview", "Apply",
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

        /// <summary>只切换本地视图，保留同一项目下正在编辑的内容和搜索结果。</summary>
        private void Navigate(object sender, RoutedEventArgs args)
        {
            foreach (var page in new[] { "Search", "Init", "Write", "Service" })
                Find<FrameworkElement>(page + "Page").Visibility =
                    Find<RadioButton>(page + "Tab").IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        }

        /// <summary>更换目标时清掉旧项目的查询和正文。草稿不丢弃，保存前要求核对新目标。</summary>
        private void ScopeChanged(object sender, TextChangedEventArgs args)
        {
            ResetPreview();
            var name = ((TextBox)sender).Name;
            if (name == "DistroBox" || name == "InstallDirBox")
                SetService("服务未检查", "Muted", null);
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

        /// <summary>仅在需要确认安装、停服或草稿目标改变时弹窗，默认取消。</summary>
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
                        ResetSearch("本地服务已停止", "重新启动服务后即可搜索已登记的项目。");
                        Feedback("已停止此实例，磁盘上的知识仍然保留。");
                        break;
                    case "start":
                    case "status":
                        Feedback(action == "start" ? "正在启动服务并加载模型…" : "正在检查服务状态…");
                        var info = json.Deserialize<ServiceInfo>(await Request(action));
                        SetService(info.ready ? "服务就绪" : "服务未就绪", info.ready ? "Good" : "Warn", info.counts);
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
                        break;
                    case "preview":
                    case "apply":
                        await InitializeAsync(action == "apply");
                        break;
                    case "remember":
                        await RememberAsync(target);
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
