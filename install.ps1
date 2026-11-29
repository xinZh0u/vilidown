<#
.SYNOPSIS
    vilidown Windows 安装脚本。

.DESCRIPTION
    把 vilidown 安装到当前用户目录，并创建一个 vilidown.cmd 启动器。
    默认安装到 %LOCALAPPDATA%\Programs\vilidown，不需要管理员权限。

.PARAMETER InstallDir
    自定义安装目录。目录中会放入程序入口、vilidown_cli 包和启动器。

.PARAMETER NoPath
    不把安装目录加入用户 PATH。

.EXAMPLE
    .\install.ps1

.EXAMPLE
    .\install.ps1 -InstallDir "D:\Tools\vilidown"

.EXAMPLE
    .\install.ps1 -NoPath

.NOTES
    如果 PowerShell 禁止运行脚本，可以这样执行：
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
#>

[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\vilidown"),
    [switch]$NoPath
)

$ErrorActionPreference = "Stop"
# 原生命令的退出码由脚本自己判断，不让 PowerShell 7.3+ 把它变成异常。
$PSNativeCommandUseErrorActionPreference = $false

function Write-Step {
    param([string]$Message)
    Write-Host $Message
}

function Fail {
    param([string]$Message)
    Write-Host "错误: $Message" -ForegroundColor Red
    exit 1
}

# 规范化安装路径，去掉末尾反斜杠。
try {
    $InstallDir = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
} catch {
    Fail "安装目录无效: $InstallDir"
}

$SourceEntry = Join-Path $PSScriptRoot "vilidown"
$SourcePkg = Join-Path $PSScriptRoot "vilidown_cli"
$SourceLocales = Join-Path $SourcePkg "locales"
$TargetPkg = Join-Path $InstallDir "vilidown_cli"
$TargetLocales = Join-Path $TargetPkg "locales"
$TargetEntry = Join-Path $InstallDir "vilidown"
$TargetLauncher = Join-Path $InstallDir "vilidown.cmd"

# 基础环境检查。
if (-not (Test-Path -LiteralPath $SourceEntry -PathType Leaf)) {
    Fail "找不到程序入口: $SourceEntry"
}
if (-not (Test-Path -LiteralPath $SourcePkg -PathType Container)) {
    Fail "找不到 Python 包目录: $SourcePkg"
}
if (-not (Test-Path -LiteralPath $SourceLocales -PathType Container)) {
    Fail "找不到语言文件目录: $SourceLocales"
}

# 防止把源码目录当成安装目录，导致下面的清理操作删掉源码。
$sourcePkgFull = [System.IO.Path]::GetFullPath($SourcePkg).TrimEnd('\')
$targetPkgFull = [System.IO.Path]::GetFullPath($TargetPkg).TrimEnd('\')
if ($sourcePkgFull -ieq $targetPkgFull) {
    Fail "安装目录不能是当前源码目录: $InstallDir"
}

# 查找 Python 3.10+。优先 py 启动器，其次 python。
$probe = "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
$pythonName = $null

if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -c $probe 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $pythonName = "py -3"
    }
}
if (-not $pythonName -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python -c $probe 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $pythonName = "python"
    }
}
if (-not $pythonName) {
    Fail "找不到 Python 3.10+，请先安装 Python 并加入 PATH"
}

# ffmpeg 只警告，不阻止安装。
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "警告: 找不到 ffmpeg，下载后合并/转码会失败。" -ForegroundColor Yellow
    Write-Host "      可执行 winget install Gyan.FFmpeg，或用 --ffmpeg 指定路径。" -ForegroundColor Yellow
}

Write-Step "使用 Python: $pythonName"
Write-Step "安装 vilidown 到 $InstallDir ..."

# 重新安装时先清掉旧包，避免残留已经删除的模块。
if (Test-Path -LiteralPath $TargetPkg) {
    Remove-Item -LiteralPath $TargetPkg -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $InstallDir, $TargetPkg, $TargetLocales | Out-Null

# 只复制入口、.py 和 .json，避免把 __pycache__ 带进安装目录。
Copy-Item -LiteralPath $SourceEntry -Destination $TargetEntry -Force
Get-ChildItem -LiteralPath $SourcePkg -Filter "*.py" -File |
    Copy-Item -Destination $TargetPkg -Force
Get-ChildItem -LiteralPath $SourceLocales -Filter "*.json" -File |
    Copy-Item -Destination $TargetLocales -Force

# 生成 Windows 启动器。%~dp0 始终指向安装目录，移动目录后仍然可用。
$launcherLines = @(
    '@echo off',
    'setlocal',
    'set "PYCMD="',
    'call py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul',
    'if not errorlevel 1 set "PYCMD=py -3"',
    'if defined PYCMD goto run',
    'call python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul',
    'if not errorlevel 1 set "PYCMD=python"',
    'if defined PYCMD goto run',
    'echo Error: Python 3.10+ not found. 1>&2',
    'exit /b 2',
    ':run',
    '%PYCMD% "%~dp0vilidown" %*',
    'exit /b %errorlevel%'
)
$launcherText = ($launcherLines -join "`r`n") + "`r`n"
[System.IO.File]::WriteAllText($TargetLauncher, $launcherText, [System.Text.Encoding]::ASCII)

function Test-PathEntry {
    param(
        [string]$PathValue,
        [string]$Entry
    )
    if (-not $PathValue) {
        return $false
    }
    $normalized = $Entry.TrimEnd('\')
    foreach ($part in $PathValue.Split(';')) {
        if ($part.Trim().Trim('"').TrimEnd('\') -ieq $normalized) {
            return $true
        }
    }
    return $false
}

# 加入用户 PATH，这样新开的终端可以直接输入 vilidown。
if (-not $NoPath) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if (Test-PathEntry $userPath $InstallDir) {
        Write-Step "用户 PATH 中已包含 $InstallDir"
    } else {
        if ($userPath) {
            $newPath = $userPath.TrimEnd(';') + ";" + $InstallDir
        } else {
            $newPath = $InstallDir
        }
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        Write-Step "已将 $InstallDir 加入用户 PATH（重新打开终端后生效）。"
    }
    if (-not (Test-PathEntry $env:Path $InstallDir)) {
        $env:Path = $InstallDir + ";" + $env:Path
    }
}

# 验证安装：直接调用启动器，不依赖当前终端的 PATH 是否已经刷新。
Write-Host ""
$versionOutput = & $TargetLauncher --version
if ($LASTEXITCODE -ne 0) {
    Fail "安装后无法执行 $TargetLauncher，请检查 Python 环境"
}

Write-Step "安装完成: $TargetLauncher"
Write-Host $versionOutput
Write-Host ""
Write-Step "使用示例:"
Write-Step "  vilidown -i 'BVxxxxxxxxxx' -o '.\videos\*.mp4'"
Write-Host ""
Write-Step "卸载: 删除 $InstallDir，并从用户 PATH 中移除该目录。"
if ($NoPath) {
    Write-Step "（本次使用了 -NoPath，没有修改 PATH。）"
}
