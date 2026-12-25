. "$PSScriptRoot\tools\paths.ps1"  # settings: tools\paths.ps1
$env:HF_HOME=$AnimHfHome
"== start $(Get-Date -Format s)"
& $AnimVenvPy -c "from huggingface_hub import snapshot_download as d
print(d(repo_id='meta-llama/Meta-Llama-3-8B-Instruct', ignore_patterns=['original/*']))" 2>&1
"== done $(Get-Date -Format s)"
