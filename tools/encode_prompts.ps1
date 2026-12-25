# Pre-encode prompt lists into the embedding cache, with a low-memory watchdog.
# Usage: .\encode_prompts.ps1 -List ..\prompts\common_actions.txt [-DryRun] [-NoSync]
param([string[]]$List, [switch]$DryRun, [switch]$NoSync)
. "$PSScriptRoot\paths.ps1"  # settings: tools\paths.ps1 (same as paths.py)
$env:HF_HOME=$AnimHfHome; $env:TEXT_ENCODER_DEVICE='cpu'; $env:PYTHONIOENCODING='utf-8'
$env:PATH="$AnimMingwBin;"+$env:PATH
$stamp=Get-Date -Format yyyyMMdd_HHmmss
New-Item -ItemType Directory -Force $AnimLogs | Out-Null
$base="$AnimLogs\encode_$stamp"
$List=@($List | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
$argList=@("$AnimTools\encode_prompts.py") + $List
if($DryRun){$argList+='--dry-run'}; if($NoSync){$argList+='--no-sync'}
"== start $(Get-Date -Format s)" | Out-File "$base.log" -Encoding utf8
$p = Start-Process -FilePath $AnimVenvPy -ArgumentList $argList -RedirectStandardOutput "$base.out.txt" -RedirectStandardError "$base.err.txt" -PassThru -WindowStyle Hidden
$low=0; $minFree=99
while(-not $p.HasExited){ Start-Sleep 2; $free=[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB,2); if($free -lt $minFree){$minFree=$free}; if($free -lt 0.4){$low++}else{$low=0}; if($low -ge 15){ "== ABORT low memory" | Out-File "$base.log" -Append; Stop-Process -Id $p.Id -Force; break } }
$p.WaitForExit()
"== exit $($p.ExitCode) $(Get-Date -Format s) minFreeGB=$minFree" | Out-File "$base.log" -Append
Get-Content "$base.out.txt"
"log: $base.*"