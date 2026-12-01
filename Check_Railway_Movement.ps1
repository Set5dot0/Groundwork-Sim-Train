$ErrorActionPreference = 'Stop'

try {
    . (Join-Path $PSScriptRoot 'Get-RailwayPatchSpecs.ps1')
    $specs = @(Get-RailwayPatchSpecs $PSScriptRoot)
    if (-not [Environment]::Is64BitProcess) { throw 'Run Check_Railway_Movement.cmd to use 64-bit PowerShell.' }
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class RailwayCounters {
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint access, bool inherit, int processId);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool ReadProcessMemory(IntPtr process, IntPtr address,
        [Out] byte[] buffer, UIntPtr count, out UIntPtr bytesRead);

    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);

    public static ulong Read(int processId, long address) {
        IntPtr process = OpenProcess(0x0010, false, processId);
        if (process == IntPtr.Zero)
            throw new Win32Exception(Marshal.GetLastWin32Error());

        try {
            byte[] buffer = new byte[8];
            UIntPtr bytesRead;
            if (!ReadProcessMemory(process, new IntPtr(address), buffer,
                new UIntPtr((uint)buffer.Length), out bytesRead) || bytesRead.ToUInt64() != (ulong)buffer.Length)
                throw new Win32Exception(Marshal.GetLastWin32Error());
            return BitConverter.ToUInt64(buffer, 0);
        } finally {
            CloseHandle(process);
        }
    }
}
'@
    $running = @(foreach ($game in (Get-Process -Name game -ErrorAction SilentlyContinue)) {
        try {
            $path = $game.MainModule.FileName
            $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
            $spec = Find-RailwayPatchSpec $specs $hash -PatchedOnly
            if ($spec) { [pscustomobject]@{ Game = $game; Spec = $spec; Hash = $hash } }
        }
        catch { continue }
    })
    if ($running.Count -ne 1) {
        throw 'Open the railway map in exactly one game window using this installer, then run this check again.'
    }

    $game = $running[0].Game
    $diagnostics = $running[0].Spec.diagnostics
    $activeVariant = $running[0].Spec.variants | Where-Object { $_.outputSha256 -eq $running[0].Hash } | Select-Object -First 1
    if ($activeVariant -and $activeVariant.diagnostics) { $diagnostics = $activeVariant.diagnostics }
    $base = $game.MainModule.BaseAddress.ToInt64()
    if ($diagnostics.framesRva) {
        $start = [RailwayCounters]::Read($game.Id, ($base + [long]$diagnostics.framesRva))
        Start-Sleep -Milliseconds 750
        $end = [RailwayCounters]::Read($game.Id, ($base + [long]$diagnostics.framesRva))
        Write-Host ('Transform updates: ' + $end)
        Write-Host ('Updates during check: ' + ($end - $start))
    }
    $counters = [ordered]@{
        detectionsRva = 'Locomotive detections'
        genericRva = 'Spawn matches'
        childFramesRva = 'Child transform updates'
        streamRva = 'Streamed scene matches'
        batchRva = 'Static batches bypassed'
        simpleFramesRva = 'Simple transform updates'
        collisionsRva = 'On-foot train contacts'
        assetRedirectsRva = 'Quarry model path selections'
        trackRedirectsRva = 'Custom Quarry track path selections'
        modelReadsRva = 'Quarry model reads'
        boardingRequestsRva = 'Cab boarding requests'
        boardingsRva = 'Successful cab boardings'
        nativeInputFramesRva = 'Native input frames sampled'
        cameraFramesRva = 'Rendered cab camera updates'
    }
    foreach ($key in $counters.Keys) {
        if ($diagnostics.$key) {
            $value = [RailwayCounters]::Read($game.Id, ($base + [long]$diagnostics.$key))
            Write-Host ($counters[$key] + ': ' + $value)
        }
    }
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
