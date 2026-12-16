# CinePick: установка под ключ в Windows / WSL2.
# Запуск: powershell -ExecutionPolicy Bypass -File .\install.ps1
param(
    [switch]$Force,
    [switch]$Update,
    [switch]$Uninstall,
    [switch]$Purge,
    [switch]$Backup
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Запоминаем до любых действий: ниже установщик создаёт .env, и по нему
# нельзя понять, была ли это повторная установка.
$EnvExisted = Test-Path .env

$Step = "подготовка"
$script:FailShown = $false
trap {
    if (-not $script:FailShown) {
        Write-Host "Установка прервана на шаге: $Step"
        Write-Host "Исправьте причину и запустите установщик снова."
    }
    exit 1
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Error "Docker не найден. Установите Docker Desktop."
}

try { docker compose version | Out-Null; $compose = @("docker", "compose") }
catch {
    if (-not (Get-Command docker-compose -ErrorAction SilentlyContinue)) {
        Write-Error "Docker Compose не найден."
    }
    $compose = @("docker-compose")
}

function Invoke-Compose([string[]]$Extra) {
    $rest = @()
    if ($compose.Count -gt 1) { $rest = $compose[1..($compose.Count - 1)] }
    & $compose[0] @rest @Extra
}

function New-Hex([int]$n) {
    $bytes = New-Object byte[] $n
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return (($bytes | ForEach-Object { $_.ToString("x2") }) -join "")
}

function New-Fernet {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_")
}

$Script:EnvPath = Join-Path (Get-Location) ".env"
$Script:EnvLines = $null

function Reset-EnvCache {
    $Script:EnvLines = $null
}

# .env читается один раз за запуск: Get-Content на каждом ключе (35+ раз)
# медленно отдаёт файл антивирусу и после сборки контейнеров падал с
# OutOfMemoryException прямо посреди установки.
function Get-EnvLines {
    if ($null -ne $Script:EnvLines) { return $Script:EnvLines }
    $path = $Script:EnvPath
    $Script:EnvLines = @()
    if (-not (Test-Path -LiteralPath $path)) { return $Script:EnvLines }
    $item = Get-Item -Force -LiteralPath $path
    if ($item.PSIsContainer) {
        throw "Вместо файла .env найдена папка: $path. Удалите её и запустите установщик снова."
    }
    if ($item.Length -gt 1MB) {
        throw "Файл .env неожиданно большой ($($item.Length) байт): $path. Удалите его и запустите установщик снова."
    }
    try {
        $Script:EnvLines = @([IO.File]::ReadAllLines($path))
    } catch {
        # Занятый антивирусом или повреждённый файл не должен срывать
        # установку: начинаем .env заново.
        Write-Warning "Не удалось прочитать .env ($($_.Exception.Message)). Файл будет создан заново."
        $Script:EnvLines = @()
    }
    return $Script:EnvLines
}

function Set-Env([string]$key, [string]$value) {
    $path = $Script:EnvPath
    if (Test-Path -LiteralPath $path) {
        # .env.example с сетевой шары приходит скрытым/read-only; на скрытый
        # файл WriteAllLines падает с UnauthorizedAccess, поэтому снимаем
        # атрибуты целиком.
        (Get-Item -Force -LiteralPath $path).Attributes = [IO.FileAttributes]::Normal
    }
    $pattern = "^$([regex]::Escape($key))="
    $lines = @(Get-EnvLines | Where-Object { $_ -notmatch $pattern })
    $lines += "$key=$value"
    $Script:EnvLines = $lines
    [IO.File]::WriteAllLines($path, $lines, (New-Object Text.UTF8Encoding($false)))
}

function Get-EnvValue([string]$key) {
    $prefix = "$key="
    $line = Get-EnvLines | Where-Object { $_.StartsWith($prefix) } | Select-Object -Last 1
    if ($line) { return $line.Substring($prefix.Length) }
    return ""
}

function Test-EnvPlaceholder([string]$value) {
    return (-not $value) -or $value.StartsWith("<CHANGE_ME")
}

function Get-ArrKey([string]$service) {
    for ($i = 0; $i -lt 45; $i++) {
        $xml = Invoke-Compose ($composeArgs + @("exec", "-T", $service, "cat", "/config/config.xml")) 2>$null
        $text = ($xml -join "`n")
        if ($text -match "<ApiKey>([^<]+)</ApiKey>") { return $Matches[1] }
        Start-Sleep -Seconds 2
    }
    return ""
}

# На обновлении .env мог остаться с <CHANGE_ME_*>: первая установка не успела
# получить ключи, а повторный запуск раньше выходил до их извлечения. Мастер
# видел пустые сервисы и не мог их подключить. Здесь ключи всегда сверяются с
# config.xml, а bootstrap-токен перевыпускается, если остался заглушкой.
function Sync-CompanionSecrets {
    $changed = $false
    if (Test-EnvPlaceholder (Get-EnvValue "SETUP_TOKEN")) {
        $token = New-Hex 24
        Set-Env SETUP_TOKEN $token
        $changed = $true
        Write-Host "  SETUP_TOKEN перевыпущен: $token"
    }
    if (Test-EnvPlaceholder (Get-EnvValue "QBITTORRENT_PASSWORD")) {
        $pass = ""
        for ($i = 0; $i -lt 30; $i++) {
            $logs = (Invoke-Compose ($composeArgs + @("logs", "qbittorrent")) 2>&1) -join "`n"
            if ($logs -match "temporary password is provided for this session: ([^\s]+)") {
                $pass = $Matches[1]
                break
            }
            Start-Sleep -Seconds 2
        }
        if ($pass) {
            Set-Env QBITTORRENT_PASSWORD $pass
            $changed = $true
            Write-Host "  qbittorrent: пароль получен"
        } else {
            Write-Host "  qbittorrent: пароль не найден — укажите его в мастере"
        }
    }
    foreach ($pair in @(@("prowlarr", "PROWLARR_API_KEY"), @("radarr", "RADARR_API_KEY"), @("sonarr", "SONARR_API_KEY"))) {
        $key = Get-ArrKey $pair[0]
        if ($key) {
            if ((Get-EnvValue $pair[1]) -ne $key) {
                Set-Env $pair[1] $key
                $changed = $true
            }
            Write-Host "  $($pair[0]): API-ключ получен"
        } else {
            Write-Host "  $($pair[0]): ключ ещё не готов — введите его в мастере"
        }
    }
    return $changed
}

function Get-LanIp {
    # Берём интерфейс маршрута по умолчанию, иначе можно вернуть адрес
    # Hyper-V/WSL/VPN и напечатать недоступный URL.
    $route = Get-NetRoute -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue |
        Sort-Object RouteMetric | Select-Object -First 1
    if ($route) {
        $ip = Get-NetIPAddress -InterfaceIndex $route.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
            Select-Object -First 1 -ExpandProperty IPAddress
        if ($ip) { return $ip }
    }
    $ip = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        Select-Object -First 1 -ExpandProperty IPAddress
    if ($ip) { return $ip }
    return "127.0.0.1"
}

function Test-PortFree([int]$Port) {
    try {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Any, $Port)
        $listener.Start()
        $listener.Stop()
        return $true
    } catch {
        return $false
    }
}

$script:UsedPorts = @()
function Choose-Port([string]$Name, [string]$EnvName, [int]$Port, [bool]$Explicit) {
    $start = $Port
    while (($script:UsedPorts -contains $Port) -or (-not (Test-PortFree $Port))) {
        if ($Explicit) {
            Write-Error "Порт $Port для $Name занят. Освободите его или задайте другой: `$env:$EnvName=<порт>"
        }
        $Port += 1
        if ($Port -gt $start + 100) {
            Write-Error "Не удалось найти свободный порт для $Name (проверяли $start…$Port). Задайте `$env:$EnvName."
        }
    }
    if ($Port -ne $start) {
        Write-Host "Порт $start для $Name занят — использую $Port."
    }
    $script:UsedPorts += $Port
    return $Port
}

$LanIp = Get-LanIp
$WebPortExplicit = [bool]$env:WEB_PORT
$ProwlarrPortExplicit = [bool]$env:PROWLARR_PORT
$RadarrPortExplicit = [bool]$env:RADARR_PORT
$SonarrPortExplicit = [bool]$env:SONARR_PORT
$QbitPortExplicit = [bool]$env:QBITTORRENT_PORT
$JellyfinPortExplicit = [bool]$env:JELLYFIN_PORT
$JellyseerrPortExplicit = [bool]$env:JELLYSEERR_PORT
$WebPort = if ($env:WEB_PORT) { [int]$env:WEB_PORT } else { 8080 }
$ProwlarrPort = if ($env:PROWLARR_PORT) { [int]$env:PROWLARR_PORT } else { 9696 }
$RadarrPort = if ($env:RADARR_PORT) { [int]$env:RADARR_PORT } else { 7878 }
$SonarrPort = if ($env:SONARR_PORT) { [int]$env:SONARR_PORT } else { 8989 }
$QbitPort = if ($env:QBITTORRENT_PORT) { [int]$env:QBITTORRENT_PORT } else { 8081 }
$JellyfinPort = if ($env:JELLYFIN_PORT) { [int]$env:JELLYFIN_PORT } else { 8096 }
$JellyseerrPort = if ($env:JELLYSEERR_PORT) { [int]$env:JELLYSEERR_PORT } else { 5055 }

$UpdateMode = $Update -or ($EnvExisted -and (-not $Force))

if (-not $UpdateMode) {
    $Step = "создание .env и каталогов"
    $PgPass = New-Hex 24
    $WebPass = New-Hex 12
    $SetupToken = New-Hex 24
    $WebhookToken = New-Hex 24
    $SecretsKey = New-Fernet

    # Свежая установка генерирует новый пароль PostgreSQL. Если том с базой
    # уже есть (старая установка, удалённый .env, ZIP поверх старой папки),
    # Postgres помнит старый пароль и api падает в рестарт.
    $oldVolumes = @(docker volume ls -q --filter name=cinepick-pg 2>$null | Where-Object { $_ -match '(^|_)cinepick-pg$' })
    if ($oldVolumes.Count -gt 0) {
        Write-Host "Найдено существующее хранилище PostgreSQL:"
        $oldVolumes | ForEach-Object { Write-Host "  $_" }
        Write-Host "Если это повторная установка, не удаляйте .env: запустите без -Force, пароль базы останется прежним."
        Write-Host "Для чистой установки удалите том (данные в нём будут потеряны):"
        Write-Host "  docker volume rm <имя тома>"
        exit 1
    }

    # Старый .env мог остаться скрытым/занятым после прерванного запуска.
    if (Test-Path .env) {
        (Get-Item -Force .env).Attributes = [IO.FileAttributes]::Normal
        Remove-Item -Force .env -ErrorAction SilentlyContinue
    }
    Copy-Item .env.example .env -Force
    (Get-Item -Force .env).Attributes = [IO.FileAttributes]::Normal
    Reset-EnvCache
    $ProjectName = if ($env:COMPOSE_PROJECT_NAME) { $env:COMPOSE_PROJECT_NAME } else { "cinepick" }
    Set-Env COMPOSE_PROJECT_NAME $ProjectName
    Set-Env APP_NAME CinePick
    Set-Env ENV production
    Set-Env HOST 0.0.0.0
    Set-Env PORT 8000
    Set-Env CORS_ORIGINS "http://${LanIp}:${WebPort},http://localhost:${WebPort}"
    Set-Env POSTGRES_DB cinepick
    Set-Env POSTGRES_USER cinepick
    Set-Env POSTGRES_PASSWORD $PgPass
    Set-Env MOCK_MODE auto
    Set-Env WEB_AUTH_USER cinepick
    Set-Env WEB_AUTH_PASSWORD $WebPass
    Set-Env WEB_ALLOW_ANONYMOUS false
    Set-Env SETUP_TOKEN $SetupToken
    Set-Env SECRETS_KEY $SecretsKey
    Set-Env WEBHOOK_TOKEN $WebhookToken
    Set-Env PUID "1000"
    Set-Env PGID "1000"
    Set-Env TZ "Europe/Moscow"
    Set-Env WEB_PORT $WebPort
    Set-Env PROWLARR_PORT $ProwlarrPort
    Set-Env RADARR_PORT $RadarrPort
    Set-Env SONARR_PORT $SonarrPort
    Set-Env QBITTORRENT_PORT $QbitPort
    Set-Env JELLYFIN_PORT $JellyfinPort
    Set-Env JELLYSEERR_PORT $JellyseerrPort
    Set-Env PROWLARR_URL "http://prowlarr:9696"
    Set-Env RADARR_URL "http://radarr:7878"
    Set-Env SONARR_URL "http://sonarr:8989"
    Set-Env JELLYFIN_URL "http://jellyfin:8096"
    Set-Env JELLYFIN_EXTERNAL_URL "http://${LanIp}:${JellyfinPort}"
    Set-Env JELLYSEERR_URL "http://jellyseerr:5055"
    Set-Env QBITTORRENT_URL "http://qbittorrent:8080"
    Set-Env QBITTORRENT_USERNAME admin
    Set-Env TORZNAB_INDEXERS "[]"
    Set-Env ENABLE_WORKER true

    New-Item -ItemType Directory -Force -Path data, media\movies, media\tv, downloads, data\jellyfin\config, data\jellyfin\cache | Out-Null
}

$composeArgs = @("-f", "docker-compose.yml", "-f", "compose.install.yml")
$allProfiles = @("--profile", "companions", "--profile", "extras", "--profile", "worker", "--profile", "jellyseerr")

function Wait-Health {
    for ($i = 0; $i -lt 60; $i++) {
        $cid = (Invoke-Compose ($composeArgs + @("ps", "-q", "api")) 2>$null | Select-Object -First 1)
        if ($cid) {
            $state = (docker inspect -f "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}" $cid 2>$null)
            if ($state -eq "healthy" -or $state -eq "running") {
                Write-Host "CinePick отвечает (api: $state)."
                return $true
            }
        }
        Start-Sleep -Seconds 2
    }
    Write-Warning "CinePick не поднялся за 2 минуты — проверьте: docker compose logs api"
    return $false
}

function Wait-Web {
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:$WebPort/api/health"
            if ($response.StatusCode -eq 200) {
                Write-Host "Веб-интерфейс отвечает на порту $WebPort."
                return $true
            }
        } catch {
            # web мог ещё не подняться
        }
        Start-Sleep -Seconds 2
    }
    Write-Warning "Веб-интерфейс не открылся на http://127.0.0.1:$WebPort. Проверьте: docker compose ps web; docker compose logs web"
    return $false
}

function Write-Access {
    Write-Host "  CinePick:     http://${LanIp}:${WebPort}"
    Write-Host "  Логин:        cinepick"
    Write-Host "  Пароль:       $WebPass"
    Write-Host "  SETUP_TOKEN:  $SetupToken"
    Write-Host "  Prowlarr:     http://${LanIp}:${ProwlarrPort}"
    Write-Host "  Radarr:       http://${LanIp}:${RadarrPort}"
    Write-Host "  Sonarr:       http://${LanIp}:${SonarrPort}"
    Write-Host "  qBittorrent:  http://${LanIp}:$QbitPort (admin / $QbitPass)"
    Write-Host "  Jellyfin:     http://${LanIp}:${JellyfinPort} (создайте администратора)"
}

function Backup-Db {
    New-Item -ItemType Directory -Force -Path backups | Out-Null
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $out = Join-Path "backups" "cinepick-$stamp.dump"
    $cid = (Invoke-Compose ($composeArgs + @("ps", "-q", "db")) 2>$null | Select-Object -First 1)
    if (-not $cid) { Write-Error "Бэкап не удался: контейнер db не запущен." }
    $inner = "/tmp/cinepick-$stamp.dump"
    $dumpCmd = 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f ' + $inner
    docker exec $cid sh -c $dumpCmd
    if ($LASTEXITCODE -ne 0) { Write-Error "Бэкап не удался: pg_dump вернул ошибку." }
    # docker cp копирует байты без текстового перекодирования PowerShell.
    docker cp "${cid}:${inner}" $out
    docker exec $cid rm -f $inner | Out-Null
    if ((Get-Item $out).Length -eq 0) {
        Remove-Item $out -Force -ErrorAction SilentlyContinue
        Write-Error "Бэкап пустой."
    }
    Get-ChildItem backups -Filter "cinepick-*.dump" |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-14) } |
        Remove-Item -Force
    Write-Host "Бэкап: $out. Копии старше 14 дней удалены."
}

if ($Backup) {
    Backup-Db
    exit 0
}

if ($Uninstall) {
    if ($Purge) {
        if ($env:CONFIRM_PURGE -ne "yes") {
            $answer = Read-Host "Удалить базу, медиатеку и настройки без отката? Введите yes"
            if ($answer -ne "yes") { Write-Host "Отменено."; exit 1 }
        }
        Invoke-Compose ($composeArgs + $allProfiles + @("down", "-v", "--remove-orphans"))
        Write-Host "Контейнеры, тома и данные удалены."
    } else {
        Invoke-Compose ($composeArgs + $allProfiles + @("down", "--remove-orphans"))
        Write-Host "Контейнеры остановлены. Данные в .\data и томе cinepick-pg сохранены."
    }
    exit 0
}

if ($UpdateMode -and (-not $Update)) {
    Write-Host ".env уже существует — запускаю обновление (как -Update)."
    $Update = $true
}

if ($Update) {
    if (-not (Test-Path .env)) { Write-Error ".env не найден — выполните установку без -Update." }
    $Step = "обновление"
    Write-Host "Пересобираю и перезапускаю CinePick…"
    if (-not $env:WEB_PORT) {
        $envWebLine = Get-EnvLines | Where-Object { $_ -match '^WEB_PORT=' } | Select-Object -Last 1
        if ($envWebLine) { $WebPort = [int](($envWebLine -split '=', 2)[1]) }
    }
    Invoke-Compose ($composeArgs + @("--profile", "companions", "--profile", "extras", "--profile", "worker", "up", "-d", "--build"))
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Не удалось пересобрать или запустить контейнеры."
        Write-Host "Частые причины: Docker не запущен, нет места на диске, не скачался образ."
        Write-Host "Проверьте: docker compose -f docker-compose.yml -f compose.install.yml ps"
        exit 1
    }
    if (-not (Wait-Health)) {
        Write-Host "Обновление не завершено: api не отвечает. Исправьте причину и запустите установщик снова."
        exit 1
    }
    # Ключи и пароль qBittorrent могли остаться заглушками с первой установки:
    # мастеру нечего подключать. Сверяем их с config.xml и пересоздаём
    # api/worker, чтобы они прочитали обновлённый .env.
    $secretsChanged = Sync-CompanionSecrets
    if ($secretsChanged) {
        Invoke-Compose ($composeArgs + @("up", "-d", "--force-recreate", "api", "worker")) | Out-Null
        Wait-Health | Out-Null
    }
    Wait-Web | Out-Null
    Write-Host "Обновление завершено."
    Write-Host "  SETUP_TOKEN:  $(Get-EnvValue 'SETUP_TOKEN')"
    exit 0
}


# Свежая установка: свободные порты вместо занятых по умолчанию.
$WebPort = Choose-Port "CinePick" "WEB_PORT" $WebPort $WebPortExplicit
$ProwlarrPort = Choose-Port "Prowlarr" "PROWLARR_PORT" $ProwlarrPort $ProwlarrPortExplicit
$RadarrPort = Choose-Port "Radarr" "RADARR_PORT" $RadarrPort $RadarrPortExplicit
$SonarrPort = Choose-Port "Sonarr" "SONARR_PORT" $SonarrPort $SonarrPortExplicit
$QbitPort = Choose-Port "qBittorrent" "QBITTORRENT_PORT" $QbitPort $QbitPortExplicit
$JellyfinPort = Choose-Port "Jellyfin" "JELLYFIN_PORT" $JellyfinPort $JellyfinPortExplicit
$JellyseerrPort = Choose-Port "Jellyseerr" "JELLYSEERR_PORT" $JellyseerrPort $JellyseerrPortExplicit

$Step = "запуск контейнеров"
Write-Host "Запускаем CinePick и companion-сервисы…"
Invoke-Compose ($composeArgs + @("--profile", "companions", "--profile", "extras", "--profile", "worker", "up", "-d", "--build"))
if ($LASTEXITCODE -ne 0) { throw "docker compose завершился с ошибкой" }

$QbitPass = "adminadmin"
$Step = "получение пароля qBittorrent и API-ключей"
for ($i = 0; $i -lt 30; $i++) {
    $logs = (Invoke-Compose ($composeArgs + @("logs", "qbittorrent")) 2>&1) -join "`n"
    if ($logs -match "temporary password is provided for this session: ([^\s]+)") {
        $QbitPass = $Matches[1]
        break
    }
    Start-Sleep -Seconds 2
}
Set-Env QBITTORRENT_PASSWORD $QbitPass

foreach ($pair in @(@("prowlarr", "PROWLARR_API_KEY"), @("radarr", "RADARR_API_KEY"), @("sonarr", "SONARR_API_KEY"))) {
    $key = Get-ArrKey $pair[0]
    if ($key) {
        Set-Env $pair[1] $key
        Write-Host "  $($pair[0]): API-ключ получен"
    } else {
        Write-Host "  $($pair[0]): ключ ещё не готов — введите в мастере"
    }
}

# api/worker прочитали .env при создании контейнера. После записи ключей
# и пароля qBittorrent их нужно пересоздать, иначе мастер увидит старые значения.
$Step = "пересоздание api и worker"
Invoke-Compose ($composeArgs + @("up", "-d", "--force-recreate", "api", "worker")) | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Не удалось пересоздать api и worker."
    Write-Host "Проверьте: docker compose -f docker-compose.yml -f compose.install.yml logs --tail=50 api"
    exit 1
}
$Step = "проверка api и веб-интерфейса"
$healthy = Wait-Health
Wait-Web | Out-Null
if (-not $healthy) {
    Write-Host "Установка завершена с ошибкой: api не отвечает."
    Write-Host "Если в логе «password authentication failed», удалите старый том PostgreSQL"
    Write-Host "или верните прежний .env и запустите установку снова."
    Write-Host "Проверьте: docker compose -f docker-compose.yml -f compose.install.yml logs --tail=50 api"
    Write-Host "Данные доступа сохранены в .env:"
    Write-Access
    exit 1
}

Write-Host ""
Write-Host "Готово."
Write-Access
Write-Host ""
Write-Host "Дальше откройте CinePick и пройдите мастер первого запуска."
