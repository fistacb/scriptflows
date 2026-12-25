# make_clip.ps1 : target.blend -> clip with motion, hair/skirt sway and mouth keys (all CPU, no gpu-run needed)
#   -Work <run folder> -Mv <MV run folder, e.g. <scriptflows>\runs\<mv run>> -Clip clip01 [-Mouth vowel|openclose|none] [-Target target]
# steps (logs in <Work>\clip\):
#   1. set_gn.py off      target\target.blend -> target\target_nogn.blend (retarget reads mesh bounds; the point cloud has none)
#   2. retarget_kimodo.py <Mv>\<Clip>.bvh (+ _nod.json, _bow.json, _swim.json) -> clip\<Clip>_raw.blend   (uses target\character.json)
#   3. sway_bake.py       clip\<Clip>_raw.blend -> clip\<Clip>_sway.blend
#   4. key_mouth.py       <Mv>\<Clip>_shots.json face.mouth -> clip\<Clip>_<Mouth>.blend   (GN back ON)
param([string]$Work, [string]$Mv, [string]$Clip = 'clip01', [string]$Mouth = 'vowel', [string]$Target = 'target',
      [string]$Blender = $(if ($env:BLENDER_EXE) { $env:BLENDER_EXE } else { 'blender' }),
      [string]$Tools = $(if ($env:SCRIPTFLOWS_DIR) { Join-Path $env:SCRIPTFLOWS_DIR 'tools' } else { throw 'set SCRIPTFLOWS_DIR to the scriptflows folder' }))
$ErrorActionPreference = 'Stop'
$S = $PSScriptRoot
$cd = Join-Path $Work 'clip'; New-Item -ItemType Directory -Force $cd | Out-Null
$tg = Join-Path $Work $Target
function Run([string]$tag, [string[]]$a) {
    $log = Join-Path $cd "$tag.log"
    $p = Start-Process -FilePath $Blender -ArgumentList $a -WorkingDirectory $Work -NoNewWindow -Wait -PassThru `
        -RedirectStandardOutput $log -RedirectStandardError (Join-Path $cd "$tag.err.txt")
    if ($p.ExitCode -ne 0) { throw "$tag failed ($($p.ExitCode)), see $log" }
    Get-Content $log -Encoding utf8 | Select-String -Pattern '^(SET_GN|SRC|SWIM|YAW|SCALE|ARM_FIX|BAKED|SAVED|SWAY_DONE|KEY_MOUTH|Error|Traceback)' | ForEach-Object { "  [$tag] $_" }
}
$nogn = Join-Path $tg 'target_nogn.blend'
Run 'set_gn' @('-b', "`"$(Join-Path $tg 'target.blend')`"", '--python', "`"$S\set_gn.py`"", '--', 'off', "`"$nogn`"")
$raw = Join-Path $cd "${Clip}_raw.blend"
$ra = @('-b', "`"$nogn`"", '--python', "`"$Tools\retarget_kimodo.py`"", '--', "`"$(Join-Path $Mv "$Clip.bvh")`"", "`"$raw`"")
foreach ($x in @('nod', 'bow', 'swim')) { $f = Join-Path $Mv "${Clip}_$x.json"; if (Test-Path $f) { $ra += @("--$x", "`"$f`"") } }
Run 'retarget' $ra
$sway = Join-Path $cd "${Clip}_sway.blend"
Run 'sway' @('-b', "`"$raw`"", '--python', "`"$Tools\sway_bake.py`"", '--', "`"$sway`"", '--rig', 'Mini_rig')
$fin = Join-Path $cd "${Clip}_$Mouth.blend"
Run 'key_mouth' @('-b', "`"$sway`"", '--python', "`"$S\key_mouth.py`"", '--', "`"$(Join-Path $Mv "${Clip}_shots.json")`"", $Mouth, "`"$fin`"")
"CLIP_DONE $fin"
