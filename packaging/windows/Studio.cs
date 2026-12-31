using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("AI 视觉工坊")]
[assembly: AssemblyProduct("AI Retouch Studio")]
[assembly: AssemblyVersion(Build.Version)]
[assembly: AssemblyFileVersion(Build.Version)]

partial class Studio {
    const string Title = "AI 视觉工坊";
    const string RegistryPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\AIRetouchStudio";
    static string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AIRetouchStudio");
    static bool sandbox;
    static string P(string name) { return Path.Combine(root, name); }
    static string Read(string file, string fallback) {
        return File.Exists(P(file)) ? File.ReadAllText(P(file)).Trim() : fallback;
    }
    static void Write(string file, string value) {
        string target = P(file), tmp = target + ".tmp";
        File.WriteAllText(tmp, value, new UTF8Encoding(false));
        if (File.Exists(target)) File.Replace(tmp, target, null);
        else File.Move(tmp, target);
    }
    static string Folder(string id) {
        if (!Regex.IsMatch(id, @"^\d+\.\d+\.\d+-[a-f0-9]{8}$"))
            throw new InvalidDataException("无法识别程序版本，请重新安装。");
        return P(@"versions\" + id);
    }
    static string Launcher(string id) { return Path.Combine(Folder(id), "Studio.exe"); }
    static string Shortcut(bool desktop) {
        string dir = sandbox ? P(desktop ? "Desktop" : "Programs") :
            Environment.GetFolderPath(desktop ? Environment.SpecialFolder.DesktopDirectory : Environment.SpecialFolder.Programs);
        Directory.CreateDirectory(dir);
        return Path.Combine(dir, Title + ".lnk");
    }
    static void Register(string id) {
        string exe = Launcher(id);
        if (!File.Exists(exe)) throw new FileNotFoundException("启动器缺失，请重新安装。");
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        foreach (bool desktop in new[] { true, false }) {
            dynamic link = shell.CreateShortcut(Shortcut(desktop));
            link.TargetPath = exe;
            link.WorkingDirectory = Folder(id);
            link.Description = Title;
            link.Arguments = "";
            link.Save();
        }
        if (!sandbox) using (var key = Registry.CurrentUser.CreateSubKey(RegistryPath)) {
            key.SetValue("DisplayName", Title);
            key.SetValue("DisplayVersion", id.Split('-')[0]);
            key.SetValue("InstallLocation", root);
            key.SetValue("DisplayIcon", exe);
            key.SetValue("UninstallString", "\"" + exe + "\" /remove");
            key.SetValue("NoModify", 1);
            key.SetValue("NoRepair", 1);
        }
    }
    static void Activate(string id) {
        string old = Read("current", ""), previous = Read("previous", "");
        try {
            Register(id);
            Write("previous", old);
            Write("current", id);
        } catch {
            if (old != "" && File.Exists(Launcher(old))) Register(old);
            Write("previous", previous);
            throw;
        }
        if (previous != "" && previous != id && previous != old)
            try { RemoveFiles(previous); } catch (IOException) { }
    }
    // Never recursively delete a directory. Keep unknown files and all user workspaces.
    static void RemoveFiles(string id) {
        string dir = Folder(id);
        string record = Path.Combine(dir, "installed.txt");
        if (!File.Exists(record)) return;
        for (var parent = new DirectoryInfo(dir); parent != null; parent = parent.Parent) {
            if ((parent.Attributes & FileAttributes.ReparsePoint) != 0) return;
            if (parent.FullName == root) break;
        }
        foreach (string entry in File.ReadAllLines(record)) {
            string path = Path.GetFullPath(Path.Combine(dir, entry));
            if (!path.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase)) continue;
            var parent = new DirectoryInfo(Path.GetDirectoryName(path));
            bool safe = true;
            for (var p = parent; p != null && p.FullName != dir; p = p.Parent)
                if ((p.Attributes & FileAttributes.ReparsePoint) != 0) { safe = false; break; }
            if (!safe || !File.Exists(path)) continue;
            if (path.Equals(Application.ExecutablePath, StringComparison.OrdinalIgnoreCase))
                File.Move(path, Path.Combine(Path.GetTempPath(), "Studio-removed-" + Guid.NewGuid() + ".tmp"));
            else File.Delete(path);
            while (parent.FullName != dir) {
                try { parent.Delete(); } catch (IOException) { break; }
                parent = parent.Parent;
            }
        }
        File.Delete(record);
        try { Directory.Delete(dir); } catch (IOException) { }
    }
    static void Uninstall() {
        if (!sandbox && MessageBox.Show("卸载程序并保留照片、订单和设置？", Title,
            MessageBoxButtons.YesNo) != DialogResult.Yes) return;
        File.Delete(Shortcut(true));
        File.Delete(Shortcut(false));
        if (!sandbox) Registry.CurrentUser.DeleteSubKey(RegistryPath, false);
        foreach (var key in new[] { "previous", "current" }) {
            string id = Read(key, "");
            if (id != "") RemoveFiles(id);
            File.Delete(P(key));
        }
        File.Delete(P(@"updates\pending"));
        if (Directory.Exists(P("updates")))
            foreach (string path in Directory.GetFiles(P("updates"), "Setup-*"))
                if (Regex.IsMatch(Path.GetFileName(path), @"^Setup-\d+\.\d+\.\d+\.exe(\.part)?$")) File.Delete(path);
        if (!sandbox) MessageBox.Show("已卸载，工作区已保留。", Title);
    }
    static ProcessStartInfo Python(string dir, bool check) {
        var info = new ProcessStartInfo(Path.Combine(dir, "python.exe"), "-B -u runtime.py" + (check ? " --check" : "")) {
            WorkingDirectory = dir, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardErrorEncoding = Encoding.UTF8, StandardOutputEncoding = Encoding.UTF8
        };
        info.EnvironmentVariables["STUDIO_PORT"] = sandbox ? "0" : "8760";
        info.EnvironmentVariables["STUDIO_WORKSPACE"] = Read("workspace", P("Workspace"));
        return info;
    }
    static void CheckRuntime(string dir, string version) {
        using (var proc = Process.Start(Python(dir, true))) {
            var output = proc.StandardOutput.ReadToEndAsync();
            var error = proc.StandardError.ReadToEndAsync();
            if (!proc.WaitForExit(120000)) {
                proc.Kill();
                throw new Exception("安装自检超时。");
            }
            if (proc.ExitCode != 0 || output.Result.Trim() != "STUDIO_OK " + version)
                throw new Exception("安装自检失败。\n" + error.Result);
        }
    }
    static string next, arguments = "";
    [STAThread]
    static int Main(string[] args) {
        Application.EnableVisualStyles();
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        string command = args.Length == 0 ? "" : args[0];
        string name = @"Local\AIRetouchStudio-" + WindowsIdentity.GetCurrent().User.Value;
        if (args.Length == 2 && args[0] == "/sandbox") {
            sandbox = true;
            name += Guid.Parse(args[1]).ToString("N");
            root = Path.Combine(Path.GetTempPath(), "工坊 test " + Guid.Parse(args[1]).ToString("N"));
        }
        try {
            Directory.CreateDirectory(root);
            using (var mutex = new Mutex(false, name)) {
                bool acquired;
                try { acquired = mutex.WaitOne(command == "/upgrade" ? 10000 : 0); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) {
                    if (command == "") {
#if !SETUP
                        OpenBrowser();
                        return 0;
#endif
                    }
                    throw new Exception("请先从任务栏托盘退出正在运行的工坊，再重试。");
                }
                try {
#if SETUP
                    Install();
#else
                    if (command == "/remove") Uninstall();
                    else Launch();
#endif
                } finally { mutex.ReleaseMutex(); }
            }
            if (next != null && !sandbox) Process.Start(next, arguments);
            return 0;
        } catch (Exception e) {
            if (sandbox) File.WriteAllText(P("error.txt"), e.ToString());
            else {
                MessageBox.Show(e.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                if (command == "/upgrade" && File.Exists(P("current"))) Process.Start(Launcher(Read("current","")), "/recover");
            }
            return 1;
        }
    }
}
