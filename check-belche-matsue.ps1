param(
    [string]$Path
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'belche_matsue_common.ps1')

if ([string]::IsNullOrWhiteSpace($Path)) {
    $Path = Resolve-BelcheMatsueLogPath -SearchRoot $PSScriptRoot
}

$result = Invoke-BelcheMatsueCheck -Path $Path

if ($result.Failures.Count -eq 0) {
    Write-Output '全て正常です。'
    exit 0
}

Write-Output ("NG が {0} 件あります。" -f $result.Failures.Count)

foreach ($failure in $result.Failures) {
    Write-Output ("[NG] host={0} command={1} reason={2}" -f $failure.Host, $failure.Command, $failure.Reason)
}

exit 1
