param(
    [ValidateSet("development","evaluation")] [string]$Split = "development",
    [ValidateSet("baseline","context_grounded","spatial_grounded","all")] [string]$Configuration = "all",
    [int]$Limit = 0
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$args = @("-m","src.runner","run","--split",$Split,"--configuration",$Configuration)
if ($Limit -gt 0) { $args += @("--limit",$Limit) }
& .\.venv\Scripts\python.exe @args
