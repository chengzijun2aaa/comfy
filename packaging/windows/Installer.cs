#if SETUP
using System;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Forms;

partial class Studio {
    static void Extract(string id) {
        var assembly = Assembly.GetExecutingAssembly();
        string dir = Folder(id);
        Directory.CreateDirectory(dir);
        using (var input = assembly.GetManifestResourceStream("payload"))
        using (var archive = new ZipArchive(input)) {
            using (var files = File.CreateText(Path.Combine(dir, "installed.txt"))) {
                files.WriteLine("Studio.exe");
                foreach (var entry in archive.Entries) files.WriteLine(entry.FullName);
            }
            archive.ExtractToDirectory(dir);
        }
        using (var input = assembly.GetManifestResourceStream("launcher"))
        using (var output = File.Create(Launcher(id))) input.CopyTo(output);
        CheckRuntime(dir, Build.Version);
    }
    static void Install() {
        string id = Build.Version + "-" + Guid.NewGuid().ToString("N").Substring(0,8);
        try {
            if (sandbox) Extract(id);
            else using (var form = new Form {
                Text = Title + "  " + Build.Version, StartPosition = FormStartPosition.CenterScreen,
                FormBorderStyle = FormBorderStyle.FixedDialog, ControlBox = false,
                ClientSize = new Size(412, 114), Font = SystemFonts.MessageBoxFont
            }) {
                var label = new Label { Text = "正在安装并检查运行环境，完成后将自动打开工作台…",
                    AutoSize = true, Location = new Point(22, 24) };
                form.Controls.Add(label);
                form.Controls.Add(new ProgressBar { Style = ProgressBarStyle.Marquee,
                    Location = new Point(24, 65), Size = new Size(364, 14) });
                Exception failed = null;
                form.Shown += async delegate {
                    try { await Task.Run(() => Extract(id)); }
                    catch (Exception error) { failed = error; }
                    form.Close();
                };
                form.ShowDialog();
                if (failed != null) throw failed;
            }
            Activate(id);
            next = Launcher(id);
        } catch {
            RemoveFiles(id);
            throw;
        }
    }
}
#endif
