<#
.SYNOPSIS
    Builds PyC2MC Viewer (Qt UI files, PyInstaller executable, HTML docs) and checks that the executable really starts.

.DESCRIPTION
    The new executable is built in build\stage, started once to make sure its main window appears and stays up,
    and only then replaces dist\PyC2MC_Viewer. If anything fails, dist\ is left untouched.
    The full log is written to build\compile.log.

.PARAMETER Python
    python.exe of the build environment. Default: automatic search ($env:PYC2MC_PYTHON, the active conda
    environment, then the usual conda locations for the environment named in environment.yaml).

.PARAMETER SkipUi
    Do not regenerate the Qt UI / resource modules.

.PARAMETER SkipDocs
    Do not build the HTML documentation.

.PARAMETER TestOnly
    Build nothing: only run the launch test on an existing executable (see -ExePath).

.PARAMETER ExePath
    Executable checked by -TestOnly. Default: dist\PyC2MC_Viewer\PyC2MC_Viewer.exe

.PARAMETER TimeoutSeconds
    Maximum time to wait for the main window of the executable. Default: 180

.EXAMPLE
    .\Compile.ps1 -SkipDocs

.EXAMPLE
    .\Compile.ps1 -TestOnly
#>
[CmdletBinding()]
param(
    [string]$Python,
    [switch]$SkipUi,
    [switch]$SkipDocs,
    [switch]$TestOnly,
    [string]$ExePath,
    [ValidateRange(10, 1800)][int]$TimeoutSeconds = 180
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$CallerDir = (Get-Location).Path
$Root = if ($PSScriptRoot) { $PSScriptRoot } else { $CallerDir }
Set-Location -LiteralPath $Root

$AppName = 'PyC2MC_Viewer'
$DistDir = Join-Path $Root 'dist'
$BuildDir = Join-Path $Root 'build'
$StageDir = Join-Path $BuildDir 'stage'
$StageDist = Join-Path $StageDir 'dist'
$StageWork = Join-Path $StageDir 'work'
$StageGen = Join-Path $StageDir 'gen'
$LogPath = Join-Path $BuildDir 'compile.log'

# Libraries imported when the application starts: if one is missing the executable crashes at launch.
$RequiredModules = @('PyInstaller', 'PyQt5.QtWidgets', 'PyQt5.uic', 'numpy', 'pandas', 'scipy', 'sklearn',
    'matplotlib', 'mplcursors', 'chemparse', 'openpyxl', 'PIL')

$script:Log = $null
$script:Step = 'start'
$script:Child = $null
$script:PythonExe = $null
$script:Published = $false
$script:Warnings = New-Object System.Collections.Generic.List[string]
$script:Clock = [System.Diagnostics.Stopwatch]::StartNew()
$script:SavedEnv = @{}
foreach ($name in 'PATH', 'CONDA_PREFIX', 'CONDA_DEFAULT_ENV', 'PYTHONIOENCODING') {
    $script:SavedEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

$WindowProbeSource = @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public static class PyC2MCWindowProbe
{
    private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumWindowsProc callback, IntPtr lParam);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr hWnd, StringBuilder text, int maxCount);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int maxCount);

    // Returns "class|title" for every visible top-level window owned by the process.
    public static string[] VisibleWindows(int processId)
    {
        List<string> found = new List<string>();
        EnumWindows(delegate (IntPtr hWnd, IntPtr lParam)
        {
            uint pid;
            GetWindowThreadProcessId(hWnd, out pid);
            if (pid == (uint)processId && IsWindowVisible(hWnd))
            {
                StringBuilder cls = new StringBuilder(256);
                StringBuilder title = new StringBuilder(256);
                GetClassName(hWnd, cls, cls.Capacity);
                GetWindowText(hWnd, title, title.Capacity);
                found.Add(cls.ToString() + "|" + title.ToString());
            }
            return true;
        }, IntPtr.Zero);
        return found.ToArray();
    }
}
'@

# ---------------------------------------------------------------------------------------------------------------
# Logging and error helpers
# ---------------------------------------------------------------------------------------------------------------

function Write-Log {
    param([string]$Text = '', [string]$Color = '', [switch]$NoConsole)
    if ($script:Log) { $script:Log.WriteLine(('{0:HH:mm:ss} {1}' -f (Get-Date), $Text)) }
    if ($NoConsole) { return }
    if ($Color) { Write-Host $Text -ForegroundColor $Color } else { Write-Host $Text }
}

function Start-Step([string]$Title) {
    $script:Step = $Title
    Write-Log ''
    Write-Log ('== ' + $Title) -Color Cyan
}

# Expected failure: reported as a clean message (no stack trace) by the main handler.
function Fail([string]$Message) {
    $ex = New-Object System.Exception($Message)
    $ex.Data['Expected'] = $true
    throw $ex
}

function Warn([string]$Message) {
    $script:Warnings.Add($Message)
    Write-Log ('WARNING: ' + $Message) -Color Yellow
}

function Format-Duration([TimeSpan]$Span) {
    '{0}m{1:00}s' -f [int][math]::Floor($Span.TotalMinutes), $Span.Seconds
}

function Get-DisplayPath([string]$Path) {
    if ($Path.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase)) { return $Path.Substring($Root.Length).TrimStart('\') }
    return $Path
}

function Resolve-UserPath([string]$Path) {
    [System.IO.Path]::GetFullPath([System.IO.Path]::Combine($CallerDir, $Path))
}

function Write-Banner([string]$Title, [string[]]$Lines, [string]$Color) {
    $bar = '=' * 72
    Write-Log ''
    Write-Log $bar -Color $Color
    Write-Log (' ' + $Title) -Color $Color
    foreach ($line in $Lines) {
        foreach ($part in ($line -split "`n")) { Write-Log ('   ' + $part) }
    }
    Write-Log $bar -Color $Color
}

# ---------------------------------------------------------------------------------------------------------------
# Running external programs (no PowerShell stderr quirks, UTF-8 output, never waits for input)
# ---------------------------------------------------------------------------------------------------------------

function ConvertTo-ArgString([string]$Arg) {
    if ($Arg.Length -gt 0 -and $Arg -notmatch '[\s"]') { return $Arg }
    $escaped = $Arg -replace '(\\*)"', '$1$1\"'
    $escaped = $escaped -replace '(\\+)$', '$1$1'
    return '"' + $escaped + '"'
}

function Invoke-Tool {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [string]$WorkingDirectory = $Root,
        [scriptblock]$Show,
        [int]$HeartbeatSeconds = 0
    )

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.Arguments = (@($Arguments | ForEach-Object { ConvertTo-ArgString $_ }) -join ' ')
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8

    $shortArgs = $psi.Arguments
    if ($shortArgs.Length -gt 300) { $shortArgs = $shortArgs.Substring(0, 300) + ' ...' }
    Write-Log ('> {0} {1}' -f $FilePath, ($shortArgs -replace '\s+', ' ')) -NoConsole
    try { $proc = [System.Diagnostics.Process]::Start($psi) }
    catch { Fail ('Cannot start {0}: {1}' -f $FilePath, $_.Exception.Message) }
    $script:Child = $proc
    $proc.StandardInput.Close()

    $lines = New-Object System.Collections.Generic.List[string]
    $readers = @($proc.StandardOutput, $proc.StandardError)
    $pending = @($readers[0].ReadLineAsync(), $readers[1].ReadLineAsync())
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $nextBeat = $HeartbeatSeconds
    while ($null -ne $pending[0] -or $null -ne $pending[1]) {
        $idle = $true
        for ($i = 0; $i -lt 2; $i++) {
            if ($null -eq $pending[$i] -or -not $pending[$i].IsCompleted) { continue }
            $idle = $false
            $line = $null
            try { $line = $pending[$i].Result } catch { $line = $null }
            if ($null -eq $line) { $pending[$i] = $null; continue }
            $pending[$i] = $readers[$i].ReadLineAsync()
            $lines.Add($line)
            Write-Log ('  ' + $line) -NoConsole
            if ($Show -and (& $Show $line)) { Write-Host ('    ' + $line) }
        }
        if ($idle) {
            Start-Sleep -Milliseconds 50
            if ($HeartbeatSeconds -gt 0 -and $clock.Elapsed.TotalSeconds -ge $nextBeat) {
                Write-Host ('    ... still running ({0})' -f (Format-Duration $clock.Elapsed))
                $nextBeat += $HeartbeatSeconds
            }
        }
    }
    $proc.WaitForExit()
    $code = $proc.ExitCode
    $script:Child = $null
    Write-Log ('  (exit code {0})' -f $code) -NoConsole
    return [pscustomobject]@{ ExitCode = $code; Output = $lines.ToArray() }
}

function Stop-ProcessTree([System.Diagnostics.Process]$Proc) {
    if ($null -eq $Proc) { return }
    try {
        if (-not $Proc.HasExited) {
            Start-Process -FilePath 'taskkill.exe' -ArgumentList @('/PID', $Proc.Id, '/T', '/F') -WindowStyle Hidden -Wait
            if (-not $Proc.WaitForExit(5000)) { $Proc.Kill(); [void]$Proc.WaitForExit(5000) }
        }
    }
    catch { }
}

function Remove-Tree([string]$Path, [switch]$Required) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    # rd with a \\?\ path copes with very long paths; retries cover transient locks (OneDrive, antivirus).
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        [void](Invoke-Tool -FilePath $env:ComSpec -Arguments @('/d', '/c', 'rd', '/s', '/q', ('\\?\' + $Path)))
        if (-not (Test-Path -LiteralPath $Path)) { return }
        Start-Sleep -Seconds 2
    }
    if ($Required) { Fail "Cannot delete $Path (files in use? close the application and any Explorer window showing it, then retry)." }
    Warn "Could not delete $Path completely (files in use?). It can be deleted by hand."
}

function Move-WithRetry([string]$From, [string]$To) {
    for ($attempt = 1; ; $attempt++) {
        try { Move-Item -LiteralPath $From -Destination $To -ErrorAction Stop; return }
        catch {
            if ($attempt -ge 5) { Fail ('Cannot move {0} to {1}: {2}' -f (Get-DisplayPath $From), (Get-DisplayPath $To), $_.Exception.Message) }
            Start-Sleep -Seconds 2
        }
    }
}

# ---------------------------------------------------------------------------------------------------------------
# Build environment
# ---------------------------------------------------------------------------------------------------------------

function Get-EnvName {
    $yaml = Join-Path $Root 'environment.yaml'
    if (Test-Path -LiteralPath $yaml) {
        foreach ($line in (Get-Content -LiteralPath $yaml -TotalCount 5)) {
            if ($line -match '^\s*name\s*:\s*(\S+)\s*$') { return $Matches[1] }
        }
    }
    return 'PyC2MC_Viewer'
}

function Find-BuildPython([string]$EnvName) {
    $explicit = if ($Python) { $Python } else { $env:PYC2MC_PYTHON }
    if ($explicit) {
        $explicit = Resolve-UserPath $explicit
        if (-not (Test-Path -LiteralPath $explicit -PathType Leaf)) { Fail "The Python interpreter given with -Python / PYC2MC_PYTHON does not exist: $explicit" }
        return $explicit
    }

    $candidates = New-Object System.Collections.Generic.List[string]
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' -ArgumentList ([StringComparer]::OrdinalIgnoreCase)

    if ($env:CONDA_PREFIX -and (Split-Path -Leaf $env:CONDA_PREFIX.TrimEnd('\')) -eq $EnvName) {
        $candidate = Join-Path $env:CONDA_PREFIX 'python.exe'
        if ($seen.Add($candidate)) { $candidates.Add($candidate) }
    }

    $condaRoots = New-Object System.Collections.Generic.List[string]
    if ($env:CONDA_EXE) { $condaRoots.Add([System.IO.Path]::GetDirectoryName([System.IO.Path]::GetDirectoryName($env:CONDA_EXE))) }
    foreach ($cmd in @(Get-Command conda, conda.bat, conda.exe -CommandType Application -ErrorAction SilentlyContinue)) {
        $dir = [System.IO.Path]::GetDirectoryName($cmd.Source)
        for ($level = 0; $level -lt 3 -and $dir; $level++) {
            $condaRoots.Add($dir)
            $dir = [System.IO.Path]::GetDirectoryName($dir)
        }
    }
    foreach ($base in @($env:LOCALAPPDATA, $env:USERPROFILE, $env:ProgramData, ($env:SystemDrive + '\')) | Where-Object { $_ }) {
        foreach ($distribution in 'anaconda3', 'miniconda3', 'miniforge3', 'mambaforge') { $condaRoots.Add((Join-Path $base $distribution)) }
    }
    $condaRoots.Add((Join-Path $env:USERPROFILE '.conda'))

    foreach ($condaRoot in $condaRoots) {
        if (-not $condaRoot) { continue }
        $candidate = Join-Path (Join-Path (Join-Path $condaRoot 'envs') $EnvName) 'python.exe'
        if ($seen.Add($candidate)) { $candidates.Add($candidate) }
    }

    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    $searched = (@($candidates | Select-Object -First 8 | ForEach-Object { '  - ' + $_ })) -join "`n"
    $message = "Build environment '{0}' not found. Looked for:`n{1}" -f $EnvName, $searched
    $message += "`nCreate it with 'conda env create -f environment.yaml', or point to it with -Python <path>\python.exe (or the PYC2MC_PYTHON variable)."
    Fail $message
}

# Same effect as 'conda activate' for the processes started below (the original environment is restored at the end).
function Enter-BuildEnvironment([string]$PythonExe) {
    $envRoot = [System.IO.Path]::GetDirectoryName($PythonExe)
    if ((Split-Path -Leaf $envRoot) -eq 'Scripts') { $envRoot = [System.IO.Path]::GetDirectoryName($envRoot) }
    $dirs = @()
    foreach ($relative in '', 'Library\mingw-w64\bin', 'Library\usr\bin', 'Library\bin', 'Scripts') {
        $dir = if ($relative) { Join-Path $envRoot $relative } else { $envRoot }
        if (Test-Path -LiteralPath $dir -PathType Container) { $dirs += $dir }
    }
    $env:PATH = ($dirs + $env:PATH) -join ';'
    if (Test-Path -LiteralPath (Join-Path $envRoot 'conda-meta') -PathType Container) {
        $env:CONDA_PREFIX = $envRoot
        $env:CONDA_DEFAULT_ENV = Split-Path -Leaf $envRoot
    }
    $env:PYTHONIOENCODING = 'utf-8'
}

function Test-BuildEnvironment {
    Start-Step 'Checking the build environment'
    Write-Log ('    interpreter : ' + $script:PythonExe)
    $code = @'
import importlib
import sys

print('python ' + sys.version.split()[0])
for name in sys.argv[1:]:
    try:
        module = importlib.import_module(name)
    except Exception as exc:
        print('FAIL %s | %s: %s' % (name, type(exc).__name__, exc))
    else:
        print('OK %s | %s' % (name, getattr(module, '__version__', '')))
'@
    $r = Invoke-Tool -FilePath $script:PythonExe -Arguments (@('-c', $code) + $RequiredModules)
    $failed = @($r.Output | Where-Object { $_ -match '^FAIL ' })
    $good = @($r.Output | Where-Object { $_ -match '^OK ' })
    if ($r.ExitCode -ne 0 -or ($failed.Count + $good.Count) -ne $RequiredModules.Count) {
        Fail ("The Python interpreter could not run the environment check (exit code {0}):`n{1}" -f $r.ExitCode, ((@($r.Output) | Select-Object -Last 10) -join "`n"))
    }
    if ($failed.Count -gt 0) {
        $details = (@($failed | ForEach-Object { '  - ' + ($_ -replace '^FAIL ', '' -replace ' \| ', ': ') })) -join "`n"
        Fail ("These libraries cannot be imported by {0}:`n{1}`nInstall them in that environment (conda install / pip install), or use another one with -Python." -f $script:PythonExe, $details)
    }
    $versions = @{}
    foreach ($line in $good) { if ($line -match '^OK (\S+) \| (.*)$') { $versions[$Matches[1]] = $Matches[2] } }
    $pythonLine = @($r.Output | Where-Object { $_ -like 'python *' } | Select-Object -First 1)
    Write-Log ('    {0}, PyInstaller {1}, {2} libraries OK' -f ($pythonLine -join ''), $versions['PyInstaller'], $good.Count)
}

function Assert-AppNotRunning {
    $running = @()
    foreach ($proc in @(Get-Process -Name $AppName -ErrorAction SilentlyContinue)) {
        $path = $null
        try { $path = $proc.MainModule.FileName } catch { }
        if (-not $path -or $path.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase)) { $running += $proc }
    }
    if ($running.Count -gt 0) {
        Fail ('{0}.exe is running (PID {1}). Close it first: it locks the files of dist\.' -f $AppName, (($running | ForEach-Object { $_.Id }) -join ', '))
    }
}

# ---------------------------------------------------------------------------------------------------------------
# Build steps
# ---------------------------------------------------------------------------------------------------------------

function Update-GeneratedFiles {
    Start-Step 'Regenerating the Qt UI and resource modules'
    $jobs = @(
        @{ Module = 'PyQt5.uic.pyuic'; Source = 'PyC2MC.ui'; Target = 'modules\pyc2mc_ui.py'; Flags = @('-x') },
        @{ Module = 'PyQt5.pyrcc_main'; Source = 'resources.qrc'; Target = 'resources_rc.py'; Flags = @() },
        @{ Module = 'PyQt5.uic.pyuic'; Source = 'splitFinder.ui'; Target = 'src\splitFinder\splitfinder_ui.py'; Flags = @('-x') }
    )
    foreach ($job in $jobs) {
        $temp = Join-Path $StageGen (Split-Path -Leaf $job.Target)
        $target = Join-Path $Root $job.Target
        $r = Invoke-Tool -FilePath $script:PythonExe -Arguments (@('-m', $job.Module, $job.Source, '-o', $temp) + $job.Flags)
        $generated = Test-Path -LiteralPath $temp -PathType Leaf
        if ($r.ExitCode -ne 0 -or -not $generated -or (Get-Item -LiteralPath $temp).Length -eq 0) {
            $details = (@($r.Output | Select-Object -Last 10) | ForEach-Object { '    ' + $_ }) -join "`n"
            Fail ("Generating {0} from {1} failed (exit code {2}); the previous file was kept.`n{3}" -f $job.Target, $job.Source, $r.ExitCode, $details)
        }
        # Only touch the target when the content changed (resources_rc.py is 28 MB and lives in OneDrive).
        $unchanged = (Test-Path -LiteralPath $target -PathType Leaf) -and
            ((Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash)
        if ($unchanged) {
            Write-Log ('    {0} -> {1}: unchanged' -f $job.Source, $job.Target)
        }
        else {
            Copy-Item -LiteralPath $temp -Destination $target -Force
            Write-Log ('    {0} -> {1}: updated' -f $job.Source, $job.Target) -Color Green
        }
    }
}

function Build-Exe {
    Start-Step 'Building the executable with PyInstaller (5 to 10 minutes)'
    $show = {
        param($l)
        if ($l -match "Hidden import '[^']+' not found") { return $false }
        return ($l -match '\b(ERROR|CRITICAL)\b|Traceback|INFO: Building (Analysis|Splash|PYZ|PKG|EXE|COLLECT) because')
    }
    $r = Invoke-Tool -FilePath $script:PythonExe -HeartbeatSeconds 30 -Show $show -Arguments @(
        '-m', 'PyInstaller', 'main.spec', '--noconfirm', '--clean', '--workpath', $StageWork, '--distpath', $StageDist)
    $warnings = @($r.Output | Where-Object { $_ -match '\bWARNING\b' }).Count
    if ($r.ExitCode -ne 0) {
        $details = (@($r.Output | Select-Object -Last 15) | ForEach-Object { '    ' + $_ }) -join "`n"
        Fail ("PyInstaller failed (exit code {0}). Last lines:`n{1}" -f $r.ExitCode, $details)
    }
    $exe = Join-Path $StageDist "$AppName\$AppName.exe"
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { Fail "PyInstaller finished but did not produce $(Get-DisplayPath $exe)." }
    Write-Log ('    PyInstaller finished ({0} warnings, see the log)' -f $warnings)
    foreach ($line in @($r.Output)) {
        if ($line -match "Hidden import '([^']+)' not found") {
            Warn ("main.spec lists the hidden import '{0}' but PyInstaller cannot find it (harmless, it can be removed from hiddenimports)." -f $Matches[1])
        }
    }
    $warnFile = Join-Path $StageWork 'main\warn-main.txt'
    if (Test-Path -LiteralPath $warnFile) { Copy-Item -LiteralPath $warnFile -Destination (Join-Path $BuildDir 'warn-main.txt') -Force }
}

# The application opens its data files relative to the working directory, i.e. the folder of the executable.
# Every file listed in the datas of main.spec is therefore copied next to the executable (main.spec keeps them out
# of the _internal folder, where they would never be read).
function Copy-DataFiles([string]$AppDir) {
    Start-Step 'Copying the data files next to the executable'
    $code = @'
import ast

tree = ast.parse(open('main.spec', encoding='utf-8').read())
for node in ast.walk(tree):
    if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'Analysis':
        for keyword in node.keywords:
            if keyword.arg == 'datas':
                for source, dest in ast.literal_eval(keyword.value):
                    print(source + ' | ' + dest)
'@
    $r = Invoke-Tool -FilePath $script:PythonExe -Arguments @('-W', 'ignore', '-c', $code)
    $count = 0
    foreach ($line in $r.Output) {
        if ($line -match '^(?<src>.+) \| (?<dest>.*)$') {
            $source = $Matches['src']
            $destDir = [System.IO.Path]::GetFullPath((Join-Path $AppDir $Matches['dest']))
            New-Item -ItemType Directory -Force -Path $destDir | Out-Null
            foreach ($item in @(Get-ChildItem -Path $source -Force)) {
                if ($item.PSIsContainer) { Copy-Item -Path (Join-Path $item.FullName '*') -Destination $destDir -Recurse -Force }
                else { Copy-Item -LiteralPath $item.FullName -Destination $destDir -Force }
                Write-Log ('    {0} -> {1}' -f $source, (Get-DisplayPath $destDir))
                $count++
            }
        }
    }
    if ($r.ExitCode -ne 0 -or $count -eq 0) {
        Warn 'The datas of main.spec could not be read, no data file was copied next to the executable.'
    }
}

function Initialize-WindowProbe {
    if ('PyC2MCWindowProbe' -as [type]) { return $true }
    try { Add-Type -TypeDefinition $WindowProbeSource -ErrorAction Stop; return $true }
    catch {
        Warn ('Window detection is unavailable ({0}), using a basic check instead.' -f $_.Exception.Message)
        return $false
    }
}

# Title of the visible Qt main window of the process, or $null. The Tk splash screen (class TkTopLevel) does not count.
function Get-MainWindowTitle([System.Diagnostics.Process]$Proc, [bool]$UseProbe) {
    if ($UseProbe) {
        foreach ($entry in [PyC2MCWindowProbe]::VisibleWindows($Proc.Id)) {
            $windowClass, $title = $entry -split '\|', 2
            if ($windowClass -match '^Qt\d*QWindow') { if ($title) { return $title } else { return '(untitled)' } }
        }
        return $null
    }
    $Proc.Refresh()
    if ($Proc.MainWindowHandle -ne [IntPtr]::Zero -and $Proc.MainWindowTitle -ne 'tk') { return $Proc.MainWindowTitle }
    return $null
}

function Get-TaskText($Task) {
    try { if ($Task.Wait(3000)) { return [string]$Task.Result } } catch { }
    return ''
}

function Get-LaunchHints([string]$Text) {
    $hints = New-Object System.Collections.Generic.List[string]
    if ($Text -match "No such file or directory: '([^']+)'") {
        $hints.Add("The application opens '$($Matches[1])' relative to its own folder but the file is not there. Make sure it is listed in datas in main.spec: Compile.ps1 then copies it next to the executable.")
    }
    if ($Text -match "No module named '([^']+)'") {
        $hints.Add("Python module '$($Matches[1])' is missing from the executable: install it in the build environment, add it to hiddenimports in main.spec, or remove it from excluded_modules in main.spec.")
    }
    if ($Text -match 'DLL load failed') {
        $hints.Add('A DLL cannot be loaded: it is probably found only through the PATH of the build machine (bundle it with binaries= in main.spec), or it was filtered out by the slimming rules of main.spec.')
    }
    return $hints
}

function Test-AppLaunch([string]$Exe) {
    Start-Step ('Launch test: ' + (Get-DisplayPath $Exe))
    if (-not (Test-Path -LiteralPath $Exe -PathType Leaf)) { Fail "Executable not found: $Exe" }
    $settleSeconds = 4
    $useProbe = Initialize-WindowProbe

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.WorkingDirectory = [System.IO.Path]::GetDirectoryName($Exe)
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    # Started like on a machine without Python/conda: the executable must be self-contained, so no build tools on PATH.
    $system32 = Join-Path $env:SystemRoot 'System32'
    $psi.EnvironmentVariables['PATH'] = $system32 + ';' + $env:SystemRoot + ';' + (Join-Path $system32 'Wbem')
    foreach ($name in 'PYTHONHOME', 'PYTHONPATH', 'CONDA_PREFIX', 'CONDA_DEFAULT_ENV', 'VIRTUAL_ENV') {
        if ($psi.EnvironmentVariables.ContainsKey($name)) { $psi.EnvironmentVariables.Remove($name) }
    }
    $psi.EnvironmentVariables['PYTHONIOENCODING'] = 'utf-8'

    try { $proc = [System.Diagnostics.Process]::Start($psi) }
    catch { Fail ('The executable cannot be started: {0} (blocked by an antivirus or SmartScreen?)' -f $_.Exception.Message) }
    $script:Child = $proc
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    Write-Log ('    started (PID {0}), waiting up to {1} s for the main window' -f $proc.Id, $TimeoutSeconds)

    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $failure = $null
    $windowAt = -1.0
    try {
        while ($true) {
            if ($proc.HasExited) {
                $when = if ($windowAt -ge 0) { 'after its window appeared' } else { 'before any window appeared' }
                $failure = 'The application exited with code {0} after {1:N1} s, {2}.' -f $proc.ExitCode, $clock.Elapsed.TotalSeconds, $when
                break
            }
            $title = Get-MainWindowTitle $proc $useProbe
            if ($null -ne $title) {
                if ($windowAt -lt 0) {
                    $windowAt = $clock.Elapsed.TotalSeconds
                    Write-Log ('    main window "{0}" appeared after {1:N1} s' -f $title, $windowAt)
                }
                elseif ($clock.Elapsed.TotalSeconds - $windowAt -ge $settleSeconds) { break }
            }
            if ($clock.Elapsed.TotalSeconds -ge $TimeoutSeconds) {
                $failure = if ($windowAt -ge 0) { 'The application did not stay up after its window appeared.' }
                else { 'No main window appeared within {0} s although the application is still running (hang, or very slow start: try -TimeoutSeconds {1}).' -f $TimeoutSeconds, (2 * $TimeoutSeconds) }
                break
            }
            Start-Sleep -Milliseconds 250
        }
    }
    finally {
        Stop-ProcessTree $proc
        $script:Child = $null
    }
    $appOut = Get-TaskText $outTask
    $appErr = Get-TaskText $errTask
    foreach ($line in ($appOut -split "`r?`n")) { if ($line.Trim()) { Write-Log ('  app> ' + $line) -NoConsole } }
    foreach ($line in ($appErr -split "`r?`n")) { if ($line.Trim()) { Write-Log ('  app! ' + $line) -NoConsole } }

    if ($failure) {
        $message = $failure
        $tail = @($appErr -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 12)
        if ($tail.Count -gt 0) { $message += "`nLast lines of the application error output:`n" + (($tail | ForEach-Object { '    ' + $_ }) -join "`n") }
        foreach ($hint in @(Get-LaunchHints ($appErr + "`n" + $appOut))) { $message += "`nHint: " + $hint }
        Fail $message
    }
    if ($appErr -match 'Traceback \(most recent call last\)') { Warn 'The application printed a Python traceback while running (see the log).' }
    Write-Log ('    still running {0} s after the window appeared: launch test PASSED' -f $settleSeconds) -Color Green
}

function Publish-Stage {
    Start-Step 'Publishing to dist\'
    $newApp = Join-Path $StageDist $AppName
    $target = Join-Path $DistDir $AppName
    $previous = $target + '.replaced'
    New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
    Remove-Tree $previous -Required
    $movedPrevious = $false
    if (Test-Path -LiteralPath $target) {
        Move-WithRetry $target $previous
        $movedPrevious = $true
    }
    try { Move-WithRetry $newApp $target }
    catch {
        if ($movedPrevious) { Move-Item -LiteralPath $previous -Destination $target }
        throw
    }
    $script:Published = $true
    Remove-Tree $previous
    Write-Log ('    {0} replaced by the new build' -f (Get-DisplayPath $target)) -Color Green
}

function Build-Docs {
    Start-Step 'Building the HTML documentation'
    try {
        $show = { param($l) $l -match 'build succeeded|build finished|Traceback|\bERROR\b' }
        $r = Invoke-Tool -FilePath $script:PythonExe -WorkingDirectory (Join-Path $Root 'docs') -Show $show `
            -Arguments @('-m', 'sphinx', '-M', 'html', 'source', 'build')
        if ($r.ExitCode -eq 0) { Write-Log '    docs\build\html\index.html'; return $true }
        Warn ('The documentation build failed (exit code {0}); the executable is not affected. See the log.' -f $r.ExitCode)
    }
    catch { Warn ('The documentation build failed: ' + $_.Exception.Message) }
    return $false
}

# ---------------------------------------------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------------------------------------------

$exitCode = 1
try {
    New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
    try {
        $stream = New-Object System.IO.FileStream($LogPath, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::ReadWrite)
        $script:Log = New-Object System.IO.StreamWriter($stream, (New-Object System.Text.UTF8Encoding($false)))
        $script:Log.AutoFlush = $true
    }
    catch { $script:Log = $null; Write-Host ('WARNING: cannot write the log file ' + $LogPath) -ForegroundColor Yellow }
    Write-Log ('PyC2MC Viewer build, {0:yyyy-MM-dd HH:mm:ss}' -f (Get-Date))
    Write-Log ('Log file: ' + (Get-DisplayPath $LogPath))

    $summary = @()
    if ($TestOnly) {
        $exe = if ($ExePath) { Resolve-UserPath $ExePath } else { Join-Path $DistDir "$AppName\$AppName.exe" }
        Test-AppLaunch $exe
        $summary += 'executable : ' + (Get-DisplayPath $exe) + ' (launch test passed)'
    }
    else {
        $script:PythonExe = Find-BuildPython (Get-EnvName)
        Enter-BuildEnvironment $script:PythonExe
        Test-BuildEnvironment
        Assert-AppNotRunning

        Remove-Tree $StageDir -Required
        New-Item -ItemType Directory -Force -Path $StageDist, $StageWork, $StageGen | Out-Null
        if (-not $SkipUi) { Update-GeneratedFiles }
        Build-Exe
        $stagedApp = Join-Path $StageDist $AppName
        Copy-DataFiles $stagedApp
        Test-AppLaunch (Join-Path $stagedApp "$AppName.exe")
        Publish-Stage
        Remove-Tree $StageDir
        $summary += 'executable : dist\' + $AppName + '\' + $AppName + '.exe (launch test passed)'
        $files = @(Get-ChildItem -LiteralPath (Join-Path $DistDir $AppName) -Recurse -File -Force)
        $summary += 'size       : {0:N1} MB, {1} files' -f (($files | Measure-Object -Property Length -Sum).Sum / 1MB), $files.Count
        if (-not $SkipDocs -and (Build-Docs)) { $summary += 'docs       : docs\build\html\index.html' }
    }
    $summary += 'log        : ' + (Get-DisplayPath $LogPath)
    if ($script:Warnings.Count -gt 0) {
        $summary += ('{0} warning(s):' -f $script:Warnings.Count)
        foreach ($warning in $script:Warnings) { $summary += '  - ' + $warning }
    }
    $title = if ($TestOnly) { 'LAUNCH TEST PASSED' } else { 'BUILD OK' }
    Write-Banner ('{0}  ({1})' -f $title, (Format-Duration $script:Clock.Elapsed)) $summary 'Green'
    $exitCode = 0
}
catch {
    $ex = $_.Exception
    $lines = @()
    if ($ex.Data.Contains('Expected')) { $lines += $ex.Message }
    else {
        $lines += 'Unexpected error: ' + $ex.Message
        $lines += $_.InvocationInfo.PositionMessage
        $lines += $_.ScriptStackTrace
    }
    if (-not $TestOnly -and -not $script:Published) {
        $lines += 'dist\ was not modified.'
        if (Test-Path -LiteralPath $StageDist) { $lines += 'The staged build was kept in build\stage for inspection.' }
    }
    $lines += 'Full log: ' + (Get-DisplayPath $LogPath)
    $title = if ($TestOnly) { 'LAUNCH TEST FAILED' } else { 'BUILD FAILED' }
    Write-Banner ('{0}  ({1} - step: {2})' -f $title, (Format-Duration $script:Clock.Elapsed), $script:Step) $lines 'Red'
    $exitCode = 1
}
finally {
    Stop-ProcessTree $script:Child
    foreach ($name in @($script:SavedEnv.Keys)) { [Environment]::SetEnvironmentVariable($name, $script:SavedEnv[$name], 'Process') }
    if ($script:Log) { $script:Log.Dispose() }
}
exit $exitCode
