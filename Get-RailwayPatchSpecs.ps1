function Get-RailwayPatchSpecs {
    param([string]$Root)
    foreach ($name in @('Rail_Patch_Data.json', 'Rail_Patch_Data_0.1.4.7.json', 'Rail_Patch_Data_0.1.3.5.json', 'Rail_Patch_Data_0.1.3.3.json')) {
        Get-Content -LiteralPath (Join-Path $Root $name) -Raw | ConvertFrom-Json
    }
}

function Find-RailwayPatchSpec {
    param([object[]]$Specs, [string]$Sha256, [switch]$PatchedOnly)
    foreach ($spec in $Specs) {
        if ($spec.variants.outputSha256 -contains $Sha256) { return $spec }
        if (-not $PatchedOnly -and
            ($spec.variants.inputSha256 -contains $Sha256 -or @($spec.previousRailwaySha256) -contains $Sha256)) {
            return $spec
        }
    }
}
