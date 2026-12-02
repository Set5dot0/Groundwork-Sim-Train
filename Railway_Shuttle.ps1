param(
    [ValidateSet('Install', 'Restore')]
    [string]$Mode = 'Install',
    [string]$GameExe = ''
)

$ErrorActionPreference = 'Stop'
$temporary = $null
$rollback = $null
$installerLock = $null
$ownsInstallerLock = $false

function Get-PathHash([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-ByteHash([byte[]]$Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Convert-Hex([string]$Hex) {
    if ($Hex.Length % 2 -ne 0) { throw 'Patch data contains an invalid hex string.' }
    $bytes = New-Object byte[] ($Hex.Length / 2)
    for ($i = 0; $i -lt $bytes.Length; $i++) {
        $bytes[$i] = [Convert]::ToByte($Hex.Substring(2 * $i, 2), 16)
    }
    return ,$bytes
}

function Find-Game {
    $candidatePaths = @(
        (Join-Path $PSScriptRoot 'game.exe'),
        (Join-Path (Split-Path -Parent $PSScriptRoot) 'game.exe')
    )
    $steamRoot = [Environment]::GetFolderPath([Environment+SpecialFolder]::ProgramFilesX86)
    if ($steamRoot) {
        $candidatePaths += Join-Path $steamRoot 'Steam\steamapps\common\Groundwork Simulator\game.exe'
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

function Install-Map([string]$AssetMaps, [object]$Spec) {
    $mapName = [string]$Spec.mapFile
    if (-not $mapName) { $mapName = 'Flat_Railway_Shuttle.groundwork-simulator-map' }
    if ($mapName -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._-]*\.groundwork-simulator-map$') {
        throw 'Patch data contains an invalid map filename.'
    }
    $MapHash = [string]$Spec.mapSha256
    $source = Join-Path $PSScriptRoot $mapName
    $target = Join-Path $AssetMaps $mapName
    if ((Get-PathHash $source) -ne $MapHash) { throw 'The bundled map failed verification.' }
    if (Test-Path -LiteralPath $target) {
        if ((Get-PathHash $target) -ne $MapHash) { throw "A different map already exists at $target." }
        return
    }
    [IO.Directory]::CreateDirectory($AssetMaps) | Out-Null
    $mapTemp = Join-Path $AssetMaps ('railway-shuttle-' + [Guid]::NewGuid() + '.tmp')
    try {
        [IO.File]::Copy($source, $mapTemp, $false)
        if ((Get-PathHash $mapTemp) -ne $MapHash) { throw 'The copied map failed verification.' }
        [IO.File]::Move($mapTemp, $target)
    }
    finally {
        if (Test-Path -LiteralPath $mapTemp) { Remove-Item -LiteralPath $mapTemp -Force }
    }
}

function Install-RailwayMaps([string]$AssetMaps, [object]$Spec) {
    Install-Map $AssetMaps $Spec
    if ($Spec.companionMap) {
        Install-Map $AssetMaps $Spec.companionMap
    }
}


try {
    Write-Host 'Groundwork Railway Shuttle v0.2.11 | Created by SetAName'
    . (Join-Path $PSScriptRoot 'Get-RailwayPatchSpecs.ps1')
    . (Join-Path $PSScriptRoot 'RailwayPayload.ps1')
    $specs = @(Get-RailwayPatchSpecs $PSScriptRoot)
    if ([string]::IsNullOrWhiteSpace($GameExe)) { $GameExe = Find-Game }
    if ([string]::IsNullOrWhiteSpace($GameExe)) { exit 0 }

    $GameExe = (Resolve-Path -LiteralPath $GameExe).ProviderPath
    $directory = [IO.Path]::GetDirectoryName($GameExe)
    $assets = Join-Path $directory 'assets'
    if ([IO.Path]::GetFileName($GameExe) -ine 'game.exe' -or
        -not (Test-Path -LiteralPath $assets -PathType Container)) {
        throw 'Select game.exe inside the Groundwork Simulator installation.'
    }
    $gameKey = Get-ByteHash ([Text.Encoding]::UTF8.GetBytes($GameExe.ToLowerInvariant()))
    $installerLock = [Threading.Mutex]::new($false, ('Local\GroundworkRailwayShuttle-' + $gameKey))
    try { $ownsInstallerLock = $installerLock.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $ownsInstallerLock = $true }
    if (-not $ownsInstallerLock) { throw 'Another Railway Shuttle installer is already working on this game.' }

    $running = @(Get-Process -Name game -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -ieq $GameExe } catch { $false }
    })
    if ($running.Count -gt 0) { throw 'Close Groundwork Simulator and run the script again.' }

    $mapFolder = Join-Path $assets 'maps'
    $current = [IO.File]::ReadAllBytes($GameExe)
    $currentHash = Get-ByteHash $current
    $spec = Find-RailwayPatchSpec $specs $currentHash
    if (-not $spec) {
        $supportedBuilds = $specs.gameVersion -join ', '
        throw "The executable did not match a supported Groundwork Simulator Windows x64 build ($supportedBuilds)."
    }
    $backup = $GameExe + '.before-railway-shuttle-' + $spec.gameVersion + '.bak'
    if ($spec.gameVersion -eq '0.1.3.3') { $backup = $GameExe + '.before-railway-shuttle.bak' }
    $inputVariant = $spec.variants | Where-Object { $_.inputSha256 -eq $currentHash } | Select-Object -First 1
    $outputVariant = $spec.variants | Where-Object { $_.outputSha256 -eq $currentHash } | Select-Object -First 1
    Write-Host ('Game build: ' + $spec.gameVersion)

    $patchInput = $current
    $patchInputHash = $currentHash
    $upgrading = @($spec.previousRailwaySha256) -contains $currentHash
    if ($upgrading) {
        if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) { throw 'The previous game executable backup is missing.' }
        $patchInput = [IO.File]::ReadAllBytes($backup)
        $patchInputHash = Get-ByteHash $patchInput
        $inputVariant = $spec.variants | Where-Object { $_.inputSha256 -eq $patchInputHash } | Select-Object -First 1
        if (-not $inputVariant) { throw 'The previous game executable backup failed verification.' }
    }

    if ($Mode -eq 'Install') {
        if ($outputVariant) {
            if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) { throw 'The previous game executable backup is missing.' }
            $backupHash = Get-PathHash $backup
            if (-not ($spec.variants | Where-Object { $_.inputSha256 -eq $backupHash -and $_.outputSha256 -eq $currentHash })) {
                throw 'The previous game executable backup failed verification.'
            }
            Install-RailwayMaps $mapFolder $spec
            Write-Host 'Railway Shuttle is already installed.'
            exit 0
        }
        if (-not $inputVariant -or $patchInput.LongLength -ne $inputVariant.inputSize) {
            throw 'The executable size did not match the verified game build.'
        }
        $payload = New-RailwayPayload $spec $inputVariant $PSScriptRoot
        $payloadLength = $payload.LongLength
        if (($patchInput.LongLength + $payloadLength) -ne $inputVariant.outputSize) { throw 'Patch size verification failed.' }
        $output = New-Object byte[] ([int]$inputVariant.outputSize)
        $insertAt = $patchInput.Length
        if ($null -ne $inputVariant.insertOffset) { $insertAt = [int]$inputVariant.insertOffset }
        if ($insertAt -lt 0 -or $insertAt -gt $patchInput.Length) { throw 'Patch insertion offset did not match the executable.' }
        [Array]::Copy($patchInput, 0, $output, 0, $insertAt)
        foreach ($change in $inputVariant.changes) {
            $before = Convert-Hex $change.before
            $after = Convert-Hex $change.after
            $offset = [int]$change.offset
            if ($offset -lt 0 -or $before.Length -ne $after.Length -or $offset + $before.Length -gt $insertAt) {
                throw 'Patch bounds verification failed.'
            }
            for ($i = 0; $i -lt $before.Length; $i++) {
                if ($patchInput[$offset + $i] -ne $before[$i]) { throw 'Executable byte verification failed.' }
            }
            [Array]::Copy($after, 0, $output, $offset, $after.Length)
        }
        [Array]::Copy($payload, 0, $output, $insertAt, $payload.Length)
        [Array]::Copy($patchInput, $insertAt, $output, ($insertAt + $payloadLength), ($patchInput.Length - $insertAt))
        $expectedHash = $inputVariant.outputSha256
    }
    else {
        if ($inputVariant -and -not $upgrading) { Write-Host 'Railway Shuttle is already removed.'; exit 0 }
        if (-not $outputVariant -and -not $upgrading) { throw 'The installed executable did not match a known Railway Shuttle build.' }
        if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) { throw 'The previous game executable backup is missing.' }
        $output = [IO.File]::ReadAllBytes($backup)
        $expectedHash = Get-ByteHash $output
        if ($expectedHash -ne $patchInputHash -and $upgrading) {
            throw 'The previous game executable backup changed during verification.'
        }
        if (-not $upgrading -and
            -not ($spec.variants | Where-Object { $_.inputSha256 -eq $expectedHash -and $_.outputSha256 -eq $currentHash })) {
            throw 'The previous game executable backup failed verification.'
        }
    }

    $temporary = Join-Path $directory ('railway-shuttle-' + [Guid]::NewGuid() + '.tmp')
    [IO.File]::WriteAllBytes($temporary, $output)
    if ((Get-PathHash $temporary) -ne $expectedHash) { throw 'The prepared executable failed verification.' }
    if ((Get-PathHash $GameExe) -ne $currentHash) { throw 'The game executable changed while preparing the patch.' }

    if ($Mode -eq 'Install') {
        if (Test-Path -LiteralPath $backup -PathType Leaf) {
            $backupHash = Get-PathHash $backup
            if ($backupHash -ne $patchInputHash) {
                if ($spec.variants.inputSha256 -notcontains $backupHash) {
                    throw "The backup at $backup did not match a supported executable. Move it to another name, then run the installer again."
                }
                $archived = $backup + '.' + [Guid]::NewGuid().ToString('N')
                [IO.File]::Move($backup, $archived)
                Write-Host ('Preserved the backup for the previous executable at ' + $archived)
            }
        }
        if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) {
            $backupTemp = Join-Path $directory ('railway-shuttle-backup-' + [Guid]::NewGuid() + '.tmp')
            try {
                [IO.File]::WriteAllBytes($backupTemp, $patchInput)
                if ((Get-PathHash $backupTemp) -ne $patchInputHash) { throw 'The backup failed verification.' }
                [IO.File]::Move($backupTemp, $backup)
            }
            finally {
                if (Test-Path -LiteralPath $backupTemp) { Remove-Item -LiteralPath $backupTemp -Force }
            }
        }
        Install-RailwayMaps $mapFolder $spec
    }

    if ((Get-PathHash $GameExe) -ne $currentHash) { throw 'The game executable changed before replacement.' }
    $rollback = Join-Path $directory ('railway-shuttle-rollback-' + [Guid]::NewGuid() + '.bak')
    [IO.File]::Replace($temporary, $GameExe, $rollback)
    $temporary = $null
    if ((Get-PathHash $GameExe) -ne $expectedHash) {
        throw 'Replacement failed verification.'
    }
    Remove-Item -LiteralPath $rollback -Force -ErrorAction SilentlyContinue
    $rollback = $null

    if ($Mode -eq 'Restore') {
        Remove-Item -LiteralPath $backup -Force
        Write-Host 'Restored the executable you had before installation.' -ForegroundColor Green
    }
    else {
        $mapTitle = [string]$spec.mapTitle
        if (-not $mapTitle) { $mapTitle = 'Flat Railway Shuttle' }
        Write-Host ('Installed. Launch from Steam and choose ' + $mapTitle + ' under New Game, or continue a save on that map.') -ForegroundColor Green
    }
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    if ($rollback -and (Test-Path -LiteralPath $rollback -PathType Leaf)) {
        Write-Host ('The preceding executable is preserved at ' + $rollback)
    }
    exit 1
}
finally {
    if ($temporary -and (Test-Path -LiteralPath $temporary)) {
        Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue
    }
    if ($ownsInstallerLock) { $installerLock.ReleaseMutex() }
    if ($installerLock) { $installerLock.Dispose() }
}
