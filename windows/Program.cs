using System;
using System.Windows;

[assembly: System.Reflection.AssemblyTitle("Knowledge Brain")]
[assembly: System.Reflection.AssemblyProduct("Knowledge Brain")]
[assembly: System.Reflection.AssemblyVersion("4.1.1.0")]
[assembly: System.Reflection.AssemblyFileVersion("4.1.1.0")]
[assembly: System.Reflection.AssemblyCopyright("Copyright (c) 2026 liu zeshun")]

namespace KnowledgeBrain
{
    internal static class Program
    {
        /// <summary>启动 Windows 桌面。实例操作均由用户主动触发。</summary>
        [STAThread]
        private static void Main()
        {
            var app = new Application();
            app.Run(Desktop.Create());
        }
    }
}
