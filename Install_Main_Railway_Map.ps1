[CmdletBinding()]
param(
    [string]$GameExe,
    [string]$AssetMaps,
    [ValidateSet('Stops', 'Graded', 'Perimeter', 'Mountain', 'Circle')][string]$Route = 'Stops',
    [string]$DeltaPath
)

$ErrorActionPreference = 'Stop'

function Find-GroundworkExe {
    $candidatePaths = @(Join-Path $PSScriptRoot 'game.exe')
    $parent = Split-Path -Parent $PSScriptRoot
    if ($parent) { $candidatePaths += Join-Path $parent 'game.exe' }

    $steamDirectories = @()
    $steam = Get-ItemProperty -LiteralPath 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue
    if ($steam -and $steam.SteamPath) { $steamDirectories += [string]$steam.SteamPath }
    $programFiles = [Environment]::GetFolderPath([Environment+SpecialFolder]::ProgramFilesX86)
    if ($programFiles) { $steamDirectories += Join-Path $programFiles 'Steam' }

    foreach ($root in ($steamDirectories | Select-Object -Unique)) {
        $libraries = @($root)
        $libraryFile = Join-Path $root 'steamapps\libraryfolders.vdf'
        if (Test-Path -LiteralPath $libraryFile -PathType Leaf) {
            foreach ($match in [regex]::Matches([IO.File]::ReadAllText($libraryFile), '"path"\s+"([^"]+)"')) {
                $libraries += $match.Groups[1].Value.Replace('\\', '\')
            }
        }
        foreach ($library in ($libraries | Select-Object -Unique)) {
            $candidatePaths += Join-Path $library 'steamapps\common\Groundwork Simulator\game.exe'
        }
    }
    foreach ($candidate in $candidatePaths) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }

    Add-Type -AssemblyName System.Windows.Forms
    $picker = New-Object System.Windows.Forms.OpenFileDialog
    try {
        $picker.Title = 'Select Groundwork Simulator game.exe'
        $picker.Filter = 'Groundwork Simulator (game.exe)|game.exe'
        $picker.CheckFileExists = $true
        if ($picker.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { return $picker.FileName }
        return ''
    }
    finally { $picker.Dispose() }
}

try {
    if ($GameExe -and $AssetMaps) { throw 'Choose either -GameExe or -AssetMaps.' }
    if ($AssetMaps) {
        $AssetMaps = (Resolve-Path -LiteralPath $AssetMaps).ProviderPath
        $assetRoot = Split-Path -Parent $AssetMaps
        $installRoot = if ($assetRoot) { Split-Path -Parent $assetRoot }
        if ($installRoot) {
            $possibleGame = Join-Path $installRoot 'game.exe'
            if (Test-Path -LiteralPath $possibleGame -PathType Leaf) { $GameExe = $possibleGame }
        }
    } else {
        if (-not $GameExe) { $GameExe = Find-GroundworkExe }
        if (-not $GameExe) { exit 0 }
        $GameExe = (Resolve-Path -LiteralPath $GameExe).ProviderPath
        if ([IO.Path]::GetFileName($GameExe) -ine 'game.exe') {
            throw 'Select game.exe inside the Groundwork Simulator installation.'
        }
        $AssetMaps = Join-Path (Split-Path -Parent $GameExe) 'assets\maps'
        if (-not (Test-Path -LiteralPath $AssetMaps -PathType Container)) {
            throw 'The selected installation is missing assets\maps.'
        }
    }
    if ($GameExe) {
        $running = @(Get-Process -Name game -ErrorAction SilentlyContinue | Where-Object {
            try { $_.Path -ieq $GameExe } catch { $false }
        })
        if ($running.Count -gt 0) { throw 'Close Groundwork Simulator and run the map installer again.' }
        . (Join-Path $PSScriptRoot 'Get-RailwayPatchSpecs.ps1')
        $specs = @(Get-RailwayPatchSpecs $PSScriptRoot)
        $gameHash = (Get-FileHash -LiteralPath $GameExe -Algorithm SHA256).Hash.ToLowerInvariant()
        $allowed = @($specs | Where-Object { $_.gameVersion -in @('0.1.4.7', '0.1.4.8') } |
            ForEach-Object { $_.variants } | ForEach-Object { $_.outputSha256 })
        if ($Route -ne 'Stops') {
            $allowed += '116d25a7bf31e71643a28e063457baac9331288f2fe114d5f0bbd78f83c2cd2f'
        }
        if ($Route -in 'Perimeter', 'Mountain', 'Circle') {
            $allowed += '71e2a31865c0b0738fd2ff204e43d33f1edb0df7a5c3ec58f9c40e3648b7e468'
        }
        if ($Route -in 'Circle', 'Mountain') {
            $allowed += 'd916df1c4436bc9775ca55ac5e1bb06fa749a280338eb512d046d255c6c1a8b6'
        }
        if ($Route -eq 'Circle') {
            $allowed += '836b25af77d67c3898338261100a422c65de7e396da1847f3a75e730ceee038e'
        }
        if ($allowed -notcontains $gameHash) {
            throw 'Run Install_Railway_Shuttle.cmd from this package first, then run the map installer again.'
        }
    }
    if (-not $DeltaPath) {
        $name = switch ($Route) {
            'Stops' { 'Main_Perimeter_Loading_Stops_Map_Delta.json' }
            'Graded' { 'Main_Graded_Perimeter_Railway_Map_Delta.json' }
            'Circle' { 'Main_Railway_Map_Delta.json' }
            'Mountain' { 'Main_Mountain_Railway_Map_Delta.json' }
            'Perimeter' { 'Main_Perimeter_Railway_Map_Delta.json' }
        }
        $stockMap = Join-Path $AssetMaps 'main-map.groundwork-simulator-map'
        if (-not (Test-Path -LiteralPath $stockMap -PathType Leaf)) {
            throw "The selected installation is missing the stock main map at $stockMap."
        }
        $stockHash = (Get-FileHash -LiteralPath $stockMap -Algorithm SHA256).Hash.ToLowerInvariant()
        $deltaFolder = $PSScriptRoot
        if ($stockHash -eq '7b6952967f08c51c56c0557e05d6a7e257ba46c9bb01a7f9f6953dc638660b1d') {
            $deltaFolder = Join-Path $PSScriptRoot 'Map_Deltas\7b6952967f08'
        }
        $DeltaPath = Join-Path $deltaFolder $name
    }
    $builder = Join-Path $PSScriptRoot 'Main_Railway_Map.exe'
    if (-not (Test-Path -LiteralPath $builder -PathType Leaf)) {
        throw 'Extract the full railway package before running the map installer.'
    }
    $resolvedDelta = (Resolve-Path -LiteralPath $DeltaPath).ProviderPath
    & $builder -assets-maps $AssetMaps -delta $resolvedDelta
    exit $LASTEXITCODE
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
