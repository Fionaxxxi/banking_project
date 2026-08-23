param([switch]$SkipMilvus, [switch]$StrictMilvus, [switch]$Bm25Only)
$Python = "D:\miniconda3\envs\htc_project\python.exe"
$Args = @("deploy\rebuild_hierarchical_index.py")
if ($SkipMilvus) { $Args += "--skip-milvus" }
if ($StrictMilvus) { $Args += "--strict-milvus" }
if ($Bm25Only) { $Args += "--bm25-only" }
& $Python @Args
exit $LASTEXITCODE
