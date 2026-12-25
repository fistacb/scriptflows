. "$PSScriptRoot\tools\paths.ps1"  # settings: tools\paths.ps1
$env:HF_HOME=$AnimHfHome
"== start $(Get-Date -Format s)"
& $AnimVenvPy -c "from huggingface_hub import snapshot_download as d
for r in ['nvidia/Kimodo-SOMA-RP-v1.1','McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp','McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised']:
  try: print(r, d(repo_id=r))
  except Exception as e: print(r,'ERR',type(e).__name__,e)
" 2>&1
"== done $(Get-Date -Format s)"
