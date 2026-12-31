# Windows x64 发布

使用 Windows PowerShell、.NET Framework 4.8 和 Python 3.13 x64。在仓库根目录运行。构建从 Git 索引读取应用文件，请先暂存发布内容。

- 普通构建运行 `./packaging/windows/build.ps1`。可指定 -Python。已缓存全部 wheel 时可传 -Offline。
- 正式发布加 -Sign。签名密钥保存在发布账户的 Windows CSP 容器 AIRetouchStudio-release-v1。请安全备份该密钥，勿提交私钥。-InitKey 只用于首次建立信任，旧客户端仅接受原公钥。
- 测试签名后，将 dist 中的 Setup.exe 和 studio-update.txt 一起上传到对应 v版本号 的 GitHub 正式版，设置为 latest。清单签名与 Windows Authenticode 独立。
- 隔离安装测试用 Setup.exe /sandbox 后接一个新 GUID，临时目录下生成独立工作区及快捷方式，不写卸载注册表。以相同参数运行该目录当前版本的 Studio.exe，读取 port 文件检查 /api/health，创建 stop 文件退出。

```powershell
& "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /utf8output /codepage:65001 /out:dist\test.exe /main:Studio.Tests dist\win-cache\Build.cs packaging\windows\Studio.cs packaging\windows\Update.cs packaging\windows\Launcher.cs packaging\windows\TestUpdate.cs; if(!$LASTEXITCODE){.\dist\test.exe}
```
