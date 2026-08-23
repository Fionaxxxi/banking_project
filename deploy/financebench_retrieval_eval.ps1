param([int]$TopK=5, [int]$Limit=0)
$Python = "D:\miniconda3\envs\htc_project\python.exe"
& $Python "deploy\financebench_retrieval_eval.py" --top-k $TopK --limit $Limit
exit $LASTEXITCODE
