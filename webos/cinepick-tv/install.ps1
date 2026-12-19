# Автоустановщик CinePick для LG webOS TV (Windows).
# Если Node.js 20+ не установлен, скачивает официальную portable-сборку
# с nodejs.org в папку .runtime рядом с установщиком и проверяет SHA-256.
#Requires -Version 5.0

$ErrorActionPreference = "Stop"
$NodeVersion = "v24.24.0"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$RuntimeDir = Join-Path $Root ".runtime"
$NodeDir = Join-Path $RuntimeDir "node"

function Get-NodeMajor {
    param([string]$NodeExe)
    try {
        $major = & $NodeExe -p "process.versions.node.split('.')[0]" 2>$null
        if ($LASTEXITCODE -eq 0 -and $major -match '^\d+$') {
            return [int]$major
        }
    } catch { }
    return 0
}

function Test-NodeUsable {
    param([string]$NodeExe)
    if (-not $NodeExe -or -not (Test-Path $NodeExe)) { return $false }
    if ((Get-NodeMajor $NodeExe) -lt 20) { return $false }
    # Для @webos-tools/cli нужен npx (входит в официальную сборку Node.js).
    $binDir = Split-Path -Parent $NodeExe
    if (Test-Path (Join-Path $binDir "node_modules\npm\bin\npx-cli.js")) { return $true }
    if (Get-Command npx.cmd -ErrorAction SilentlyContinue) { return $true }
    return $false
}

$NodeExe = $null
$systemNode = Get-Command node -ErrorAction SilentlyContinue
if ($systemNode) {
    $systemNodePath = $systemNode.Path
    if (-not $systemNodePath) { $systemNodePath = $systemNode.Source }
    if ($systemNodePath -and (Test-NodeUsable $systemNodePath)) {
        $NodeExe = $systemNodePath
    }
}
$runtimeNode = Join-Path $NodeDir "node.exe"
if (-not $NodeExe -and (Test-NodeUsable $runtimeNode)) {
    $NodeExe = $runtimeNode
}

if (-not $NodeExe) {
    $arch = $null
    switch ($env:PROCESSOR_ARCHITECTURE) {
        "AMD64" { $arch = "x64" }
        "ARM64" { $arch = "arm64" }
        default {
            if ($env:PROCESSOR_ARCHITEW6432 -eq "AMD64") { $arch = "x64" }
            elseif ($env:PROCESSOR_ARCHITEW6432 -eq "ARM64") { $arch = "arm64" }
        }
    }
    if (-not $arch) {
        Write-Host "Архитектура процессора не поддерживается автоустановщиком: $env:PROCESSOR_ARCHITECTURE"
        exit 1
    }

    Write-Host "Node.js 20+ не найден — скачиваю официальную сборку $NodeVersion (win-$arch, ~30–50 МБ)..."
    $tmpDir = $null
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $ProgressPreference = "SilentlyContinue"
        New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
        $tmpDir = Join-Path $RuntimeDir ("tmp-" + [Guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null

        $archive = "node-$NodeVersion-win-$arch.zip"
        $baseUrl = "https://nodejs.org/dist/$NodeVersion"
        $zipPath = Join-Path $tmpDir $archive
        $sumsPath = Join-Path $tmpDir "SHASUMS256.txt"
        Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/$archive" -OutFile $zipPath
        Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/SHASUMS256.txt" -OutFile $sumsPath

        $expected = $null
        foreach ($line in Get-Content $sumsPath) {
            $parts = $line -split '\s+', 2
            if ($parts.Length -eq 2 -and $parts[1].Trim() -eq $archive) {
                $expected = $parts[0].Trim()
                break
            }
        }
        $actual = (Get-FileHash -Algorithm SHA256 -Path $zipPath).Hash.ToLowerInvariant()
        if (-not $expected -or $actual -ne $expected.ToLowerInvariant()) {
            throw "контрольная сумма не совпала"
        }

        Write-Host "Распаковываю Node.js..."
        Unblock-File -Path $zipPath -ErrorAction SilentlyContinue
        $extractDir = Join-Path $tmpDir "extract"
        Expand-Archive -Path $zipPath -DestinationPath $extractDir -Force
        $extracted = Join-Path $extractDir "node-$NodeVersion-win-$arch"
        if (-not (Test-Path (Join-Path $extracted "node.exe"))) {
            throw "в архиве не найден node.exe"
        }
        Unblock-File -Path (Join-Path $extracted "node.exe") -ErrorAction SilentlyContinue
        if (Test-Path $NodeDir) { Remove-Item -Recurse -Force $NodeDir }
        Move-Item -Path $extracted -Destination $NodeDir
        Remove-Item -Recurse -Force $tmpDir
        $tmpDir = $null
    } catch {
        Write-Host "Не удалось скачать Node.js: $($_.Exception.Message)"
        Write-Host "Проверьте подключение к интернету и повторите запуск."
        if ($tmpDir -and (Test-Path $tmpDir)) {
            Remove-Item -Recurse -Force $tmpDir -ErrorAction SilentlyContinue
        }
        exit 1
    }
    $NodeExe = Join-Path $NodeDir "node.exe"
    Write-Host "Node.js установлен: $(& $NodeExe -v)"
}

$env:Path = (Split-Path -Parent $NodeExe) + ";" + $env:Path
$ErrorActionPreference = "Continue"
& $NodeExe (Join-Path $Root "install.mjs") @args
exit $LASTEXITCODE
