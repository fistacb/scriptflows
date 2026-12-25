$ErrorActionPreference = 'Continue'
. "$PSScriptRoot\tools\paths.ps1"  # settings: tools\paths.ps1
$uvCache = Get-AnimSetting 'UV_CACHE_DIR' ''; if ($uvCache) { $env:UV_CACHE_DIR = $uvCache }
$venv = $AnimKimodoVenv
$py = "$venv\Scripts\python.exe"
$mingit = Get-AnimSetting 'MINGIT_CMD' ''
$env:PATH = "$AnimMingwBin;$mingit;$venv\Scripts;" + $env:PATH
"== start $(Get-Date -Format s)"
if (-not (Test-Path $py)) { uv venv $venv --python (Get-AnimSetting 'PYTHON310' "$env:LOCALAPPDATA\Programs\Python\Python310\python.exe") 2>&1 }
"== torch $(Get-Date -Format s)"
uv pip install --python $py torch==2.14.1 --index-url https://download.pytorch.org/whl/cu126 2>&1
"== cmake $(Get-Date -Format s)"
uv pip install --python $py cmake 2>&1
"== kimodo $(Get-Date -Format s)"
uv pip install --python $py "kimodo @ git+https://github.com/nv-tlabs/kimodo.git" --extra-index-url https://download.pytorch.org/whl/cu126 --index-strategy unsafe-best-match 2>&1
"== verify $(Get-Date -Format s)"
& $py -c "import torch;print('torch',torch.__version__,torch.version.cuda,torch.cuda.is_available());import transformers;print('transformers',transformers.__version__);import kimodo;print('kimodo ok');import motion_correction;print('motion_correction ok')" 2>&1
"== done $(Get-Date -Format s)"
