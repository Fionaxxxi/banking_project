param([ValidateSet("bm25","vector","hybrid")][string]$Mode="hybrid", [int]$TopK=5)
$Python = "D:\miniconda3\envs\htc_project\python.exe"
& $Python "deploy\retrieval_eval.py" --mode $Mode --top-k $TopK
exit $LASTEXITCODE
