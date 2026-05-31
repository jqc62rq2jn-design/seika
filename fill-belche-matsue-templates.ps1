param(
    [string]$LogPath,
    [string]$TemplateRoot,
    [string]$BelcheResultsRoot,
    [string]$OutputRoot,
    [switch]$InPlace
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'belche_matsue_common.ps1')

if ([string]::IsNullOrWhiteSpace($LogPath)) {
    $LogPath = Resolve-BelcheMatsueLogPath -SearchRoot $PSScriptRoot
}

Invoke-BelcheMatsueTemplateFill -LogPath $LogPath -TemplateRoot $TemplateRoot -BelcheResultsRoot $BelcheResultsRoot -OutputRoot $OutputRoot -InPlace:$InPlace
