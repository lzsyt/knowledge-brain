// Windows 桌面客户端经 wsl.exe 调用同一套本地命令，不需要网络服务或管理员权限。
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace KnowledgeBrain
{
    internal static class Bridge
    {
        private static readonly Encoding Utf8 = new UTF8Encoding(false);

        /// <summary>按 Windows 命令行规则保护一个参数。特别处理双引号前、参数末尾的反斜线。</summary>
        private static string Quote(string value)
        {
            var result = new StringBuilder("\"");
            int slashes = 0;
            foreach (char c in value)
            {
                if (c == '\\')
                {
                    slashes++;
                    continue;
                }
                result.Append('\\', c == '"' ? 2 * slashes + 1 : slashes);
                result.Append(c);
                slashes = 0;
            }
            return result.Append('\\', 2 * slashes).Append('"').ToString();
        }

        /// <summary>从可执行文件读取本次构建的静态脚本和发行包，不执行旁边同名的文件。</summary>
        private static Stream Resource(string name)
        {
            return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        }

        /// <summary>限制桌面可调用的动作，后台等待子进程，界面线程保持响应。</summary>
        internal static Task<string> RunAsync(string distro, string installDir, string action,
                                              string project, string root, string input)
        {
            return Task.Run(() =>
            {
                if (!Regex.IsMatch(distro, @"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\z"))
                    throw new ArgumentException("请填写 wsl -l -v 中的 Ubuntu 发行版名称（不含空格）。");
                if (!Regex.IsMatch(installDir, @"\A~?/[A-Za-z0-9_./-]+\z"))
                    throw new ArgumentException("请使用普通 Linux 绝对目录或 ~/ 下的目录，安装路径不要带空格。");
                if (!Regex.IsMatch(action, @"\A(install|start|stop|status|register|init|search|read|remember|auto|projects|summary-model)\z"))
                    throw new ArgumentException("未知操作。");
                if (action == "register" || action == "init" || action == "search" || action == "read" ||
                    action == "remember" || action == "auto")
                {
                    if (!Regex.IsMatch(project ?? "", @"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\z"))
                        throw new ArgumentException("项目 ID 应以字母或数字开头，可含点、下划线和短横线，最长 64 位。");
                    if (String.IsNullOrWhiteSpace(root) || root.Length > 2048 || Regex.IsMatch(root, @"[\x00-\x1F]"))
                        throw new ArgumentException("请填写项目在 WSL 中的绝对路径，或使用 @example。");
                }
                else
                {
                    project = root = "-";
                }
                string script;
                using (var reader = new StreamReader(Resource("bridge.sh"), Utf8))
                    script = reader.ReadToEnd().Replace("\r\n", "\n");
                // WSL 自己解析发行版名。这里只传上面限定的单个名称，--exec 后再逐项转义。
                string arguments = "--distribution " + distro + " --cd ~ --exec /bin/bash --noprofile --norc -c " +
                    Quote(script) + " kb " + Quote(action) + " " + Quote(installDir) + " " + Quote(project) + " " + Quote(root);
                return Execute(action, arguments, input);
            });
        }

        /// <summary>同时排空标准输出和错误流，避免下载进度填满管道。秘密和用户正文均不进入命令行或日志。</summary>
        private static string Execute(string action, string arguments, string input)
        {
            string wsl = Path.Combine(Environment.SystemDirectory, "wsl.exe");
            if (!File.Exists(wsl))
                throw new InvalidOperationException("请先安装 WSL2 和 Ubuntu 24.04，并启用 systemd。");
            var info = new ProcessStartInfo(wsl, arguments)
            {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Environment.SystemDirectory,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Utf8, StandardErrorEncoding = Utf8
            };
            using (var process = Process.Start(info))
            {
                var output = process.StandardOutput.ReadToEndAsync();
                var errors = process.StandardError.ReadToEndAsync();
                bool sent = false;
                try
                {
                    using (var source = action == "install" ? Resource("engine.tar.gz") :
                           new MemoryStream(Utf8.GetBytes(input ?? "")))
                    using (var sink = process.StandardInput.BaseStream)
                        source.CopyTo(sink);
                    sent = true;
                }
                catch (IOException)
                {
                    // WSL 启动失败或目录被拒时可能先关闭输入端。等进程退出后再按退出码提示。
                }
                bool download = action == "install" || action == "summary-model";
                if (!process.WaitForExit(download ? 5400000 : action == "init" ? 1800000 : 180000))
                {
                    process.Kill();
                    throw new TimeoutException("操作超时，请刷新服务状态后再试。");
                }
                Task.WaitAll(output, errors);
                if (process.ExitCode == 0 && sent)
                    return output.Result.Trim();
                switch (process.ExitCode)
                {
                    case 61: throw new InvalidOperationException("请用普通用户的 WSL 目录，权限 700，真实路径不超过 75 字节。安装前请先创建父目录。");
                    case 62: throw new InvalidOperationException("安装目录已经存在。连接已有实例请点启动，首次安装请换一个新目录。");
                    case 63: throw new InvalidOperationException("没有找到完整的引擎，请检查安装目录。");
                    case 64: throw new InvalidOperationException("请核对项目路径，安装时请确认系统是 Ubuntu 24.04 x64、Python 3.12。");
                    case 66:
                        if (action == "init") throw new InvalidOperationException("资料已变化，本次没有写入。请重新预览。");
                        break;
                }
                string hint = action == "install" ? "请核对 WSL2、Ubuntu 24.04、Python venv 和网络。可在安装目录运行 ./full setup 查看详情。" :
                    action == "summary-model" ? "请检查网络和可用空间，确认已升级至 4.2.1 引擎。" :
                    action == "auto" || action == "projects" ? "请核对 4.2.1 引擎、项目登记和客户端配置，刷新后再试。" :
                    action == "start" || action == "stop" || action == "status" ?
                    "请检查发行版、安装目录及 systemd 用户服务。已安装的引擎可点击启动。" :
                    "请检查引擎状态、项目登记和输入内容。";
                throw new InvalidOperationException("操作未完成（" + process.ExitCode + "）。" + hint);
            }
        }
    }
}
