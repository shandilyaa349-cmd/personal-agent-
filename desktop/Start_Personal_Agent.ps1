[CmdletBinding()]
param([switch]$Setup, [switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$launcher = Join-Path $PSScriptRoot "launch.py"
$launcherArgs = @()
if ($Setup) { $launcherArgs += "--setup" }
if ($NoBrowser) { $launcherArgs += "--no-browser" }
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $launcher @launcherArgs
} else {
    & python $launcher @launcherArgs
}
exit $LASTEXITCODE
