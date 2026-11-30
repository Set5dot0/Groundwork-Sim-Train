function Get-RailwayModelBytes {
    param([object]$Spec, [string]$Root)
    if ($Spec.assets) { $assets = @($Spec.assets) }
    elseif ($Spec.assetFile) {
        $assets = @([pscustomobject]@{ assetFile = $Spec.assetFile; assetPath = $Spec.assetPath; assetSha256 = $Spec.assetSha256 })
    }
    else { return }
    $names = @{}
    foreach ($asset in $assets) {
        $name = [string]$asset.assetFile
        $path = [string]$asset.assetPath
        $hash = [string]$asset.assetSha256
        if ($name -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._-]*\.glb$' -or
            $path -notmatch '^models/map/quarry/[a-zA-Z0-9][a-zA-Z0-9._-]*\.glb$' -or
            $hash -notmatch '^[a-fA-F0-9]{64}$' -or $names.ContainsKey($path)) {
            throw 'Patch data contains an invalid or duplicate railway model.'
        }
        $names[$path] = $true
        $bytes = [IO.File]::ReadAllBytes((Join-Path $Root $name))
        if (-not $bytes.Length -or (Get-ByteHash $bytes) -ne $hash) {
            throw ('The bundled railway model failed verification: ' + $name)
        }
        [pscustomobject]@{ Bytes = $bytes; Spec = $asset }
    }
}

function Get-RailwayModelParts {
    param([object]$Variant, [int]$Count)
    if ($Variant.modelParts) { $parts = @($Variant.modelParts | Sort-Object { [long]$_.offsetInPayload }) }
    elseif ($Count -eq 1 -and $null -ne $Variant.modelOffsetInPayload) {
        $parts = @([pscustomobject]@{ assetIndex = 0; offsetInPayload = $Variant.modelOffsetInPayload })
    }
    elseif ($Count -eq 0) { return }
    else { throw 'Patch data does not locate every railway model.' }
    if ($parts.Count -ne $Count) { throw 'Patch model count failed verification.' }
    $indices = @{}
    foreach ($part in $parts) {
        $index = [int]$part.assetIndex
        if ($index -lt 0 -or $index -ge $Count -or $indices.ContainsKey($index)) {
            throw 'Patch data contains an invalid model index.'
        }
        $indices[$index] = $true
        $part
    }
}

function New-RailwayPayload {
    param([object]$Spec, [object]$Variant, [string]$Root)
    $models = @(Get-RailwayModelBytes $Spec $Root)
    $parts = @(Get-RailwayModelParts $Variant $models.Count)
    if ($Variant.appendFile) {
        $tailName = [string]$Variant.appendFile
        if ($tailName -notmatch '^Rail_Patch_Tail_(?:0\.1\.4\.7_)?(original|menu-selector)\.bin$') {
            throw 'Patch data contains an invalid binary filename.'
        }
        $tail = [IO.File]::ReadAllBytes((Join-Path $Root $tailName))
        if (-not $tail.Length -or (Get-ByteHash $tail) -ne [string]$Variant.appendSha256) {
            throw 'The bundled railway patch data failed verification.'
        }
    }
    else { $tail = Convert-Hex $Variant.append }
    [long]$size = $tail.LongLength
    foreach ($model in $models) { $size += $model.Bytes.LongLength }
    if ($size -gt [int]::MaxValue) { throw 'The railway payload is too large.' }
    $payload = New-Object byte[] ([int]$size)
    [long]$written = 0
    [long]$consumed = 0
    foreach ($part in $parts) {
        [long]$offset = $part.offsetInPayload
        $model = $models[[int]$part.assetIndex].Bytes
        $gap = $offset - $written
        if ($gap -lt 0 -or $gap -gt $tail.LongLength - $consumed -or
            $offset -gt $size - $model.LongLength) { throw 'Patch model bounds failed verification.' }
        [Array]::Copy($tail, $consumed, $payload, $written, $gap)
        [Array]::Copy($model, 0, $payload, $offset, $model.LongLength)
        $consumed += $gap
        $written = $offset + $model.LongLength
    }
    [Array]::Copy($tail, $consumed, $payload, $written, $tail.LongLength - $consumed)
    return ,$payload
}
