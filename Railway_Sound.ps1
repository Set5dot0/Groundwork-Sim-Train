[CmdletBinding()]
param([ValidateSet('0.1.4.7', '0.1.4.8')][string]$GameVersion = '0.1.4.8')

$ErrorActionPreference = 'Stop'
try {
    $configFile = if ($GameVersion -eq '0.1.4.7') { 'RailwaySound_0.1.4.7.json' } else { 'RailwaySound.json' }
    $config = Get-Content -LiteralPath (Join-Path $PSScriptRoot $configFile) -Raw |
        ConvertFrom-Json
    $volume = 0.85
    if ($null -ne $config.volume) { $volume = [double]$config.volume }
    $folder = 'RailwaySounds'
    if ($config.assets_dir) { $folder = [string]$config.assets_dir }
    $whistle = '0'
    if ($config.whistle_key) { $whistle = ([string]$config.whistle_key).ToUpperInvariant() }
    if ($whistle -cnotmatch '^[0-9A-Z]$') { throw 'Choose one digit or letter for whistle_key.' }
    Add-Type -Path (Join-Path $PSScriptRoot 'RailwaySound.cs')
    [QuarryRailway.RailwaySound]::Run(
        [string]$config.exe_sha256,
        [uint32]$config.telemetry_rva,
        (Join-Path $PSScriptRoot $folder),
        $volume,
        [int][char]$whistle
    )
}
catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
