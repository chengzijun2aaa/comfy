#if !SETUP
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

partial class Studio {
    static bool Auto { get { return Read("automatic", "on") == "on"; } }
    static void OpenBrowser() {
        int port;
        if (!sandbox && int.TryParse(Read("port", ""), out port) && port > 0 && port <= 65535)
            Process.Start("http://127.0.0.1:" + port + "/#quick");
    }
    static void Rollback() {
        string old = Read("previous", "");
        if (old == "") throw new Exception("暂无可回退的版本。");
        CheckRuntime(Folder(old), old.Split('-')[0]);
        Write("automatic", "off");
        File.Delete(P(@"updates\pending"));
        Activate(old);
        next = Launcher(old);
    }
    static bool ConfirmRollback() {
        string id = Read("previous", "");
        return !sandbox && id != "" && MessageBox.Show("回退到 " + id.Split('-')[0] +
            " 并暂停自动更新？只切换程序，不还原数据库。", Title, MessageBoxButtons.YesNo) == DialogResult.Yes;
    }
    static void ChooseWorkspace() {
        using (var picker = new FolderBrowserDialog {
            Description = "请先关闭旧版并备份，再选择含 studio.db 的原 data 文件夹。", ShowNewFolderButton = false
        }) {
            if (picker.ShowDialog() != DialogResult.OK) return;
            var dir = new DirectoryInfo(picker.SelectedPath);
            if (dir.Parent == null || !dir.Name.Equals("data", StringComparison.OrdinalIgnoreCase)
                || !File.Exists(Path.Combine(dir.FullName, "studio.db"))) {
                MessageBox.Show("请选择含 studio.db 的 data 文件夹。", Title);
                return;
            }
            if (MessageBox.Show("下次启动将直接使用此目录中的订单、设置和同级自定义模板。请勿移动旧目录。\n"
                + dir.FullName, Title, MessageBoxButtons.OKCancel) == DialogResult.OK)
                Write("workspace", dir.Parent.FullName);
        }
    }
    static bool updating;
    static async void Check(NotifyIcon tray, bool manual) {
        if (updating) {
            if (manual) MessageBox.Show("正在检查更新或下载安装包，请稍后再试。", Title);
            return;
        }
        updating = true;
        string result;
        try {
            string v = await Task.Run(() => CheckUpdate());
            if (v == "") {
                if (!manual) return;
                result = "当前已是最新正式版。";
            } else if (!Auto && !manual) return;
            else {
                if (manual) Write(@"updates\manual", v);
                result = v + " 已验证。请从托盘退出工坊，下次打开时自动安装。";
            }
        } catch (Exception e) {
            if (!manual) return;
            result = "检查或下载失败，可继续使用当前版本。\n" + e.Message;
        } finally { updating = false; }
        if (manual) MessageBox.Show(result, Title);
        else tray.ShowBalloonTip(6000, Title, result, ToolTipIcon.Info);
    }
    static string PreparedUpdate() {
        bool manual = File.Exists(P(@"updates\manual"));
        if (!Auto && !manual) return null;
        try {
            string exe = Pending();
            if (exe != null && !Auto && Path.GetFileName(exe) != "Setup-" + Read(@"updates\manual", "") + ".exe") return null;
            return exe;
        } catch (Exception e) {
            if (!sandbox) MessageBox.Show("更新校验失败，继续使用当前版本。\n" + e.Message, Title);
            return null;
        } finally {
            if (Directory.Exists(P("updates"))) {
                File.Delete(P(@"updates\pending"));
                File.Delete(P(@"updates\manual"));
            }
        }
    }
    static void Launch() {
        string current = Read("current", "");
        if (current != "" && !new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory).Name.Equals(current, StringComparison.OrdinalIgnoreCase)) {
            next = Launcher(current);
            return;
        }
        next = PreparedUpdate();
        if (next != null) { arguments = "/upgrade"; return; }
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string home = Read("workspace", P("Workspace"));
        if (File.Exists(P("workspace")) && !File.Exists(Path.Combine(home, @"data\studio.db"))) {
            if (sandbox || MessageBox.Show("找不到旧工作区。是否切回默认工作区？", Title,
                MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            File.Delete(P("workspace"));
            home = P("Workspace");
        }
        File.Delete(P("port"));
        using (var service = Process.Start(Python(dir, false)))
        using (var menu = new ContextMenuStrip())
        using (var tray = new NotifyIcon { Text = Title + " " + Build.Version, Icon = SystemIcons.Application,
            ContextMenuStrip = menu, Visible = !sandbox })
        using (var timer = new Timer { Interval = 200 }) {
            var errors = service.StandardError.ReadToEndAsync();
            var line = service.StandardOutput.ReadLineAsync();
            bool ready = false, rollback = false, stopping = false;
            Action stop = () => {
                if (stopping || service.HasExited) return;
                service.StandardInput.WriteLine("exit");
                stopping = true;
            };
            tray.DoubleClick += delegate { OpenBrowser(); };
            menu.Items.Add("打开工作台  ·  " + Build.Version, null, delegate { OpenBrowser(); });
            menu.Items.Add("打开工作区", null, delegate { if (Directory.Exists(home)) Process.Start(home); });
            menu.Items.Add("选择旧版 data 文件夹…", null, delegate { ChooseWorkspace(); });
            menu.Items.Add("下次启动使用默认工作区", null, delegate { File.Delete(P("workspace")); });
            menu.Items.Add(new ToolStripSeparator());
            var auto = new ToolStripMenuItem("自动更新") { Checked = Auto, CheckOnClick = true };
            auto.Click += delegate { Write("automatic", auto.Checked ? "on" : "off"); };
            menu.Items.Add(auto);
            menu.Items.Add("检查更新", null, delegate { Check(tray, true); });
            menu.Items.Add("回退到上一版", null, delegate {
                if (!stopping && ConfirmRollback()) { rollback = true; stop(); }
            }).Enabled = Read("previous", "") != "";
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("退出工坊", null, delegate { stop(); });
            timer.Tick += delegate {
                if (service.HasExited) { timer.Stop(); Application.ExitThread(); return; }
                if (sandbox && File.Exists(P("stop"))) stop();
                if (!line.IsCompleted) return;
                string message = line.Result;
                if (message == null) return;
                line = service.StandardOutput.ReadLineAsync();
                if (message.StartsWith("READY ")) {
                    ready = true;
                    Write("port", message.Substring(6));
                    if (!sandbox) {
                        OpenBrowser();
                        if (Auto) Check(tray, false);
                    }
                } else if (message == "BUSY") {
                    rollback = stopping = false;
                    if (!sandbox) MessageBox.Show("还有出片任务，请在完成后退出。", Title);
                }
            };
            timer.Start();
            Application.Run();
            tray.Visible = false;
            File.Delete(P("port"));
            if (!ready || service.ExitCode != 0) {
                Write("startup.log", errors.Result);
                if (ConfirmRollback()) rollback = true;
                else throw new Exception("工作台启动或运行失败，详情见 " + P("startup.log"));
            }
            if (rollback) Rollback();
        }
    }
}
#endif
