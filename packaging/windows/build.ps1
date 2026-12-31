param(
    [switch]$InitKey,
    [switch]$Offline,
    [switch]$CompileOnly,
    [switch]$Sign,
    [string]$Python = ".\.venv\Scripts\python.exe"
)
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\..\.."
$dir = "packaging\windows"
$cache = "dist\win-cache"
$csc = "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$version = (& $Python -c 'from app import __version__; print(__version__)')
if ($LASTEXITCODE -or $version -notmatch '^\d+\.\d+\.\d+$') { throw "Invalid app version" }
if (-not $CompileOnly) {
    $options = @()
    if ($Offline) { $options += "--offline" }
    & $Python "$dir\bundle.py" @options
    if ($LASTEXITCODE) { throw "Runtime build failed" }
}
$pubFile = "$dir\update-public.xml"
if ($Sign -or $InitKey) {
    $params = [Security.Cryptography.CspParameters]::new(24)
    $params.KeyContainerName = "AIRetouchStudio-release-v1"
    if ($InitKey) {
        if (Test-Path $pubFile) { throw "The public key is already pinned" }
    } else {
        $params.Flags = [Security.Cryptography.CspProviderFlags]::UseExistingKey
    }
    $rsa = [Security.Cryptography.RSACryptoServiceProvider]::new(3072, $params)
    $rsa.PersistKeyInCsp = $true
    if ($InitKey) { [IO.File]::WriteAllText((Join-Path $PWD $pubFile), $rsa.ToXmlString($false)) }
}
$public = (Get-Content -Raw $pubFile).Trim()
if ($Sign -and ($public -cne $rsa.ToXmlString($false))) { throw "Wrong signing key" }
$class = 'static class Build { public const string Version = "' + $version + '"; public const string PublicKey = "' + $public + '"; }'
Set-Content "$cache\Build.cs" $class -Encoding ascii
$common = @("/nologo","/utf8output","/platform:x64","/target:winexe","/optimize+","/codepage:65001",
    "/win32manifest:$dir\studio.manifest","/r:System.Windows.Forms.dll","/r:System.Drawing.dll",
    "/r:System.IO.Compression.dll","/r:System.IO.Compression.FileSystem.dll","/r:Microsoft.CSharp.dll",
    "$cache\Build.cs","$dir\Studio.cs","$dir\Launcher.cs","$dir\Update.cs","$dir\Installer.cs")
& $csc "/out:$cache\Studio.exe" @common
if ($LASTEXITCODE) { throw "Launcher build failed" }
$exe = "dist\AI-Retouch-Studio-$version-Setup.exe"
& $csc "/define:SETUP" "/out:$exe" "/resource:$cache\payload.zip,payload" "/resource:$cache\Studio.exe,launcher" @common
if ($LASTEXITCODE) { throw "Installer build failed" }
$hash = (Get-FileHash -Algorithm SHA256 $exe).Hash
Write-Output "$exe $hash"
if ($Sign) {
    $body = "$version|$hash"
    $signature = $rsa.SignData([Text.Encoding]::UTF8.GetBytes($body), "SHA256")
    [IO.File]::WriteAllText((Join-Path $PWD "dist\studio-update.txt"), $body + "|" + [Convert]::ToBase64String($signature))
    $rsa.Dispose()
}
