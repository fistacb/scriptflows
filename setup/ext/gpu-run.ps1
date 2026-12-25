<#
  gpu-run.ps1 - run one heavy GPU job at a time (shared lock + resource check).

  Usage:
    gpu-run.ps1 -Name <label> [-MinFreeVramMB 6000] [-MinFreeRamMB 4000] [-TimeoutMin 0]
                [-NoOllamaStop] -- <exe> <args...>
    gpu-run.ps1 -Name <label> ... -Command '<PowerShell command string>'

  What it does:
    1. Takes the shared lock <repo>\logs\locks\gpu.lock (waits while another gpu-run holds it).
       A lock whose processes are gone is treated as stale and removed.
    2. Unloads models that Ollama still has in memory (skip with -NoOllamaStop).
    3. Waits until free VRAM / free physical memory reach the thresholds.
    4. Runs the command at BelowNormal priority, waits for it, returns its exit code.
       stdout/stderr go to <repo>\logs\gpu-run\<timestamp>-<name>.log
    5. Always releases the lock (also on Ctrl+C).
  Events (start / wait / end) are appended to <repo>\logs\gpu-run.jsonl.
  The log folder can be changed with the environment variable GPU_RUN_LOGS.
  -TimeoutMin limits the waiting time only (0 = wait forever); on timeout the exit code is 124.
  Wrapper-side failures (bad arguments, exe not found) exit with 125.

  Keep this file ASCII-only: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.
#>
$ErrorActionPreference = 'Continue'

# Options are parsed by hand: "powershell -File" and in-session calls treat "--" differently,
# so everything from "--" (or from the first token that is not one of our options) is the command.
$Name = ''; $MinFreeVramMB = 6000; $MinFreeRamMB = 4000; $TimeoutMin = 0; $NoOllamaStop = $false
$LogRoot = if ($env:GPU_RUN_LOGS) { $env:GPU_RUN_LOGS } else { Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) 'logs' }
$Command = ''; $PollSec = 10; $LockPath = Join-Path $LogRoot 'locks\gpu.lock'; $Rest = @()
$valued = @{ '-name' = 'Name'; '-minfreevrammb' = 'MinFreeVramMB'; '-minfreerammb' = 'MinFreeRamMB'; '-timeoutmin' = 'TimeoutMin'
             '-command' = 'Command'; '-pollsec' = 'PollSec'; '-lockpath' = 'LockPath' }
for ($i = 0; $i -lt $args.Count; $i++) {
    $a = [string]$args[$i]; $key = $a.ToLower()
    if ($a -eq '--') { $Rest = @($args | Select-Object -Skip ($i + 1)); break }
    elseif ($key -eq '-noollamastop') { $NoOllamaStop = $true }
    elseif ($valued.ContainsKey($key)) {
        if ($i + 1 -ge $args.Count) { Write-Host "gpu-run: $a needs a value"; exit 125 }
        $i++
        try {
            if ($valued[$key] -in 'Name', 'Command', 'LockPath') { Set-Variable $valued[$key] ([string]$args[$i]) }
            else { Set-Variable $valued[$key] ([int]$args[$i]) }
        } catch { Write-Host "gpu-run: bad value for ${a}: $($args[$i])"; exit 125 }
    }
    else { $Rest = @($args | Select-Object -Skip $i); break }
}
$Rest = @($Rest | ForEach-Object { [string]$_ })
if (-not $Name) { Write-Host 'gpu-run: -Name <label> is required'; exit 125 }

$RunLogDir = Join-Path $LogRoot 'gpu-run'
$EventLog  = Join-Path $LogRoot 'gpu-run.jsonl'
$WaitDir   = Join-Path (Split-Path $LockPath) 'gpu-waiting'
$Utf8      = New-Object System.Text.UTF8Encoding($false)

function Write-Info([string]$msg) {
    Write-Host ("{0} [gpu-run {1}] {2}" -f (Get-Date -Format 'HH:mm:ss'), $Name, $msg)
}

function Write-Event([string]$event, [hashtable]$extra) {
    $o = [ordered]@{ ts = (Get-Date).ToString('o'); event = $event; name = $Name; pid = $PID }
    if ($extra) { foreach ($k in $extra.Keys) { $o[$k] = $extra[$k] } }
    $line = ($o | ConvertTo-Json -Compress -Depth 4) + "`n"
    for ($i = 0; $i -lt 20; $i++) {
        try { [IO.File]::AppendAllText($EventLog, $line, $Utf8); return } catch { Start-Sleep -Milliseconds 100 }
    }
}

function Quote-Arg([string]$a) {
    if ($a -ne '' -and $a -notmatch '[\s"]') { return $a }
    $s = $a -replace '(\\*)"', '$1$1\"'
    $s = $s -replace '(\\+)$', '$1$1'
    return '"' + $s + '"'
}

# Runs a native tool and returns its stdout ($null if it cannot be started).
function Invoke-Native([string]$exe, [string]$arguments) {
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $exe; $psi.Arguments = $arguments
        $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
        $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
        $p = [System.Diagnostics.Process]::Start($psi)
        $err = $p.StandardError.ReadToEndAsync()
        $out = $p.StandardOutput.ReadToEnd()
        $p.WaitForExit()
        [void]$err.Result
        return $out
    } catch { return $null }
}

function Test-ProcAlive($procId, $startedIso) {
    if (-not $procId) { return $false }
    $p = Get-Process -Id ([int]$procId) -ErrorAction SilentlyContinue
    if (-not $p) { return $false }
    if ($startedIso) {
        # guard against PID reuse
        try { if ([math]::Abs(($p.StartTime - [datetime]::Parse([string]$startedIso)).TotalSeconds) -gt 5) { return $false } } catch { }
    }
    return $true
}

# state: gone | unreadable | ok
function Read-Lock {
    try {
        $fs = New-Object IO.FileStream($LockPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
        try { $text = (New-Object IO.StreamReader($fs, $Utf8)).ReadToEnd() } finally { $fs.Dispose() }
    } catch [IO.FileNotFoundException] { return @{ state = 'gone' } } catch { return @{ state = 'unreadable' } }
    try {
        $d = $text | ConvertFrom-Json -ErrorAction Stop
        if (-not $d.pid) { return @{ state = 'unreadable' } }
        return @{ state = 'ok'; data = $d }
    } catch { return @{ state = 'unreadable' } }
}

function Get-FreeVramMB {
    $out = Invoke-Native 'nvidia-smi' '--query-gpu=memory.free --format=csv,noheader,nounits'
    if (-not $out) { return $null }
    $first = ($out -split "`n")[0].Trim()
    $n = 0
    if ([int]::TryParse($first, [ref]$n)) { return $n }
    return $null
}

function Get-FreeRamMB {
    return [int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
}

# ---- build the child command line -------------------------------------------------
$psExe = Join-Path $PSHOME 'powershell.exe'
if ($Command) {
    if ($Rest) { Write-Info 'ERROR: give either -Command or "-- <exe> <args>", not both'; exit 125 }
    $wrapped = "`$ProgressPreference='SilentlyContinue'`n$Command`nif (`$null -ne `$LASTEXITCODE) { exit `$LASTEXITCODE }"
    $childExe  = $psExe
    $childArgs = '-NoProfile -ExecutionPolicy Bypass -EncodedCommand ' + [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($wrapped))
    $display   = $Command
} elseif ($Rest) {
    $exe = $Rest[0]
    $restArgs = @($Rest | Select-Object -Skip 1 | ForEach-Object { Quote-Arg $_ }) -join ' '
    $cmd = Get-Command $exe -CommandType Application, ExternalScript -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $cmd) { Write-Info "ERROR: command not found: $exe"; exit 125 }
    $full = $cmd.Source
    switch -Regex ([IO.Path]::GetExtension($full)) {
        '^\.(cmd|bat)$' { $childExe = $env:ComSpec; $childArgs = '/d /c ' + (Quote-Arg $full) + ' ' + $restArgs; break }
        '^\.ps1$'       { $childExe = $psExe; $childArgs = '-NoProfile -ExecutionPolicy Bypass -File ' + (Quote-Arg $full) + ' ' + $restArgs; break }
        default         { $childExe = $full; $childArgs = $restArgs }
    }
    $display = ((Quote-Arg $full) + ' ' + $restArgs).Trim()
} else {
    Write-Info 'ERROR: nothing to run. Use "-- <exe> <args>" or -Command'; exit 125
}

$cwd = (Get-Location).ProviderPath
$null = New-Item -ItemType Directory -Force -Path (Split-Path $LockPath), $RunLogDir, $WaitDir
$self = Get-Process -Id $PID
$selfStarted = $self.StartTime.ToString('o')
$safeName = $Name -replace '[^\w\.\-]', '_'
$runLog = Join-Path $RunLogDir ("{0}-{1}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $safeName)
if (Test-Path $runLog) { $runLog = $runLog -replace '\.log$', "-$PID.log" }
$waitMarker = Join-Path $WaitDir "$PID.json"

# drop wait markers left behind by killed wrappers
Get-ChildItem $WaitDir -Filter *.json -ErrorAction SilentlyContinue | ForEach-Object {
    if (-not (Get-Process -Id ([int]$_.BaseName) -ErrorAction SilentlyContinue)) { Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue }
}

$t0 = Get-Date
$deadline = $null
if ($TimeoutMin -gt 0) { $deadline = $t0.AddMinutes($TimeoutMin) }
$lockFs = $null; $child = $null; $outFs = $null; $errFs = $null
$exitCode = 125; $finished = $false; $runStart = $null

function Write-Lock($childProc) {
    $o = [ordered]@{ pid = $PID; pidStarted = $selfStarted; childPid = $null; childStarted = $null
                     name = $Name; command = $display; cwd = $cwd; started = (Get-Date).ToString('o'); log = $runLog }
    if ($childProc) { $o.childPid = $childProc.Id; try { $o.childStarted = $childProc.StartTime.ToString('o') } catch { } }
    $bytes = $Utf8.GetBytes(($o | ConvertTo-Json))
    $lockFs.SetLength(0); $lockFs.Position = 0; $lockFs.Write($bytes, 0, $bytes.Length); $lockFs.Flush()
}

Write-Event 'start' @{ command = $display; cwd = $cwd; minFreeVramMB = $MinFreeVramMB; minFreeRamMB = $MinFreeRamMB; timeoutMin = $TimeoutMin }

try {
    # ---- 1. take the lock ---------------------------------------------------------
    # The owner keeps the file open without delete sharing, so a live owner's lock
    # can never be removed by another waiter that misjudges it as stale.
    $lastReason = ''
    while ($true) {
        try {
            $lockFs = New-Object IO.FileStream($LockPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::ReadWrite, [IO.FileShare]::Read)
            break
        } catch [IO.IOException] {
            if (-not (Test-Path $LockPath)) { throw }
        }
        $l = Read-Lock
        if ($l.state -eq 'gone') { continue }
        $reason = ''
        if ($l.state -eq 'ok') {
            $d = $l.data
            if ((Test-ProcAlive $d.pid $d.pidStarted) -or (Test-ProcAlive $d.childPid $d.childStarted)) {
                $reason = "lock held by '$($d.name)' (pid $($d.pid), child $($d.childPid))"
            } else {
                try {
                    [IO.File]::Delete($LockPath)
                    Write-Info "removed stale lock of '$($d.name)' (pid $($d.pid) is gone)"
                    Write-Event 'stale-lock-removed' @{ staleName = $d.name; stalePid = $d.pid; staleChildPid = $d.childPid }
                } catch { Start-Sleep -Milliseconds 500 }
                continue
            }
        } else {
            # half-written or broken lock: a live owner still has it open, so Delete only succeeds on leftovers
            $age = ((Get-Date) - (Get-Item $LockPath -ErrorAction SilentlyContinue).LastWriteTime).TotalSeconds
            if ($age -gt 30) {
                try { [IO.File]::Delete($LockPath); Write-Info 'removed unreadable stale lock'; Write-Event 'stale-lock-removed' @{ staleName = '(unreadable)' }; continue } catch { }
            }
            $reason = 'lock held (owner is writing it)'
        }
        if ($reason -ne $lastReason) {
            Write-Info "waiting: $reason"
            Write-Event 'wait' @{ reason = $reason }
            $lastReason = $reason
            $m = [ordered]@{ pid = $PID; name = $Name; command = $display; since = $t0.ToString('o'); reason = $reason }
            try { [IO.File]::WriteAllText($waitMarker, ($m | ConvertTo-Json), $Utf8) } catch { }
        }
        if ($deadline -and (Get-Date) -gt $deadline) { throw "timeout: $reason" }
        Start-Sleep -Seconds $PollSec
    }
    Write-Lock $null
    Remove-Item $waitMarker -Force -ErrorAction SilentlyContinue
    Write-Info 'lock acquired'

    # ---- 2. unload Ollama models --------------------------------------------------
    if (-not $NoOllamaStop -and (Get-Command ollama -CommandType Application -ErrorAction SilentlyContinue)) {
        $ps = Invoke-Native 'ollama' 'ps'
        if ($ps) {
            $models = @($ps -split "`r?`n" | Select-Object -Skip 1 | ForEach-Object { ($_.Trim() -split '\s+')[0] } | Where-Object { $_ })
            foreach ($mdl in $models) {
                Write-Info "unloading Ollama model $mdl"
                $null = Invoke-Native 'ollama' ('stop ' + (Quote-Arg $mdl))
                Write-Event 'ollama-stop' @{ model = $mdl }
            }
        }
    }

    # ---- 3. wait for free VRAM / RAM ----------------------------------------------
    $lastReason = ''; $lastLogged = [datetime]::MinValue
    while ($true) {
        $vram = Get-FreeVramMB
        $ram  = Get-FreeRamMB
        $why = @()
        if ($null -eq $vram) { if ($MinFreeVramMB -gt 0 -and $lastReason -eq '') { Write-Info 'nvidia-smi not available: skipping the VRAM check' } }
        elseif ($vram -lt $MinFreeVramMB) { $why += "free VRAM ${vram}MB < ${MinFreeVramMB}MB" }
        if ($ram -lt $MinFreeRamMB) { $why += "free RAM ${ram}MB < ${MinFreeRamMB}MB" }
        if (-not $why) { break }
        $reason = $why -join ', '
        if ($lastReason -eq '' -or ((Get-Date) - $lastLogged).TotalSeconds -ge 60) {
            Write-Info "waiting: $reason"
            Write-Event 'wait' @{ reason = $reason; freeVramMB = $vram; freeRamMB = $ram }
            $lastLogged = Get-Date
        }
        $lastReason = $reason
        if ($deadline -and (Get-Date) -gt $deadline) { throw "timeout: $reason" }
        Start-Sleep -Seconds $PollSec
    }

    # ---- 4. run the command -------------------------------------------------------
    $header = "# gpu-run name=$Name started=$((Get-Date).ToString('s')) cwd=$cwd`r`n# $display`r`n"
    [IO.File]::WriteAllText($runLog, $header, $Utf8)
    # AppendData handles give atomic appends, so stdout and stderr can share one file
    $rights = [System.Security.AccessControl.FileSystemRights]::AppendData
    $outFs = New-Object IO.FileStream($runLog, [IO.FileMode]::Append, $rights, [IO.FileShare]::ReadWrite, 4096, [IO.FileOptions]::None)
    $errFs = New-Object IO.FileStream($runLog, [IO.FileMode]::Append, $rights, [IO.FileShare]::ReadWrite, 4096, [IO.FileOptions]::None)

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $childExe; $psi.Arguments = $childArgs; $psi.WorkingDirectory = $cwd
    $psi.UseShellExecute = $false; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    # the child (and what it spawns) inherits BelowNormal from this wrapper
    # (restored right after: an in-session call must not leave the caller's shell slowed down)
    $oldPriority = $self.PriorityClass
    try { $self.PriorityClass = 'BelowNormal' } catch { }
    $runStart = Get-Date
    try { $child = [System.Diagnostics.Process]::Start($psi) }
    finally { try { $self.PriorityClass = $oldPriority } catch { } }
    try { $child.PriorityClass = 'BelowNormal' } catch { }
    $tOut = $child.StandardOutput.BaseStream.CopyToAsync($outFs)
    $tErr = $child.StandardError.BaseStream.CopyToAsync($errFs)
    Write-Lock $child
    $waited = [math]::Round(($runStart - $t0).TotalSeconds, 1)
    Write-Info "running (child pid $($child.Id), waited ${waited}s) log: $runLog"
    Write-Event 'run' @{ childPid = $child.Id; waitedSec = $waited; log = $runLog; freeVramMB = $vram; freeRamMB = $ram }

    while (-not $child.WaitForExit(500)) { }   # short waits keep Ctrl+C responsive
    $child.WaitForExit()
    try { [void][System.Threading.Tasks.Task]::WaitAll(@($tOut, $tErr), 5000) } catch { }
    $exitCode = $child.ExitCode
    $finished = $true
}
catch {
    $msg = "$($_.Exception.Message)"
    if ($msg -like 'timeout:*') { $exitCode = 124 } else { $exitCode = 125 }
    Write-Info "ERROR: $msg"
    Write-Event 'error' @{ message = $msg; exitCode = $exitCode }
}
finally {
    if ($child -and -not $child.HasExited) {
        # interrupted: do not leave the GPU job running without a lock
        $null = Invoke-Native 'taskkill.exe' "/PID $($child.Id) /T /F"
    }
    if ($outFs) { try { $outFs.Dispose() } catch { } }
    if ($errFs) { try { $errFs.Dispose() } catch { } }
    Remove-Item $waitMarker -Force -ErrorAction SilentlyContinue
    if ($lockFs) {
        try { $lockFs.Dispose() } catch { }
        try { [IO.File]::Delete($LockPath) } catch { }
    }
    $end = @{ totalSec = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1) }
    if ($runStart) { $end.runSec = [math]::Round(((Get-Date) - $runStart).TotalSeconds, 1) }
    if ($finished) { $end.exitCode = $exitCode; Write-Event 'end' $end; Write-Info "finished exit=$exitCode run=$($end.runSec)s total=$($end.totalSec)s" }
    else { Write-Event 'aborted' $end }
}
exit $exitCode
