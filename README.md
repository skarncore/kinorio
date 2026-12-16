# CinePick

[![CI](https://github.com/skarncore/kinorio/actions/workflows/ci.yml/badge.svg)](https://github.com/skarncore/kinorio/actions/workflows/ci.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)

[English](README.en.md) | Русский

**Домашний кинотеатр, в котором хочется смотреть.**
Self-hosted веб- и Android TV-интерфейс для Jellyfin, Radarr, Sonarr,
Prowlarr и qBittorrent: медиатека, поиск, календарь, IPTV, заявки и
нативный плеер для телевизора.

CinePick не заменяет Jellyfin, Radarr, Sonarr или Prowlarr. Он собирает их
в один TV-friendly интерфейс, чтобы фильм можно было найти, выбрать и
включить с пульта, а не переключаться между пятью вкладками.

## Демо

![CinePick: главная, категории, карточка фильма и страница персоны](docs/media/cinepick-demo.gif)

[MP4-версия](docs/media/cinepick-demo.mp4) · запись в демо-режиме без
подключённых индексаторов. Названия, постеры и метаданные — TMDb; постеры
принадлежат правообладателям, CinePick не связан с TMDb и не одобрен ею.

## Главное

- **Нативный плеер для Android TV.** Media3/ExoPlayer, AFR, AC-3/E-AC3,
  выбор аудиодорожек и субтитров, серии, продолжение с места, повтор при
  ошибке декодера или источника.
- **Медиатека с фильтрами.** Качество, жанры, годы, аудиодорожки, поиск,
  бесконечная прокрутка. Видно, что уже есть на диске, а что нет.
- **Популярное и категории.** Фильмы, сериалы, мультфильмы и аниме —
  отдельными лентами, без бесконечного каталога «всё в одном».
- **Календарь релизов.** Что выходит в кино и что стоит ждать, с
  отслеживанием и переходом к заявке.
- **IPTV.** Плейлисты, EPG, каналы и HLS-потоки в том же интерфейсе.
- **Персоны.** Биография, фильмография, фото, семья и награды из TMDb,
  Wikidata и русской Википедии.
- **Качество и озвучка.** Профили Radarr/Sonarr, приоритеты студий,
  дубляж/MVO/DVO/AVO, 5.1 и lossless.
- **Апгрейд до 4K.** Если 4K-заявка получила 1080p, раз в сутки ночью
  CinePick ищет 4K: не больше 20 фильмов за проход, с паузой между
  поисками и только релизы с русской озвучкой.
- **Установка под ключ.** `install.sh` и `install.ps1` поднимают стек,
  генерируют `.env`, получают API-ключи Prowlarr/Radarr/Sonarr; мастер
  первого запуска проверяет сервисы и настраивает Jellyfin.
- **Сопряжение Android TV.** Одноразовый код на телевизоре и Jellyfin
  Quick Connect — без ввода пароля Jellyfin на каждом устройстве.
- **Настройки по разделам.** Сервисы, индексаторы, загрузки, IPTV, доступ
  по сети, Android TV, медиатека и диагностика — без одной длинной формы.
- **Вебхуки Radarr/Sonarr подключаются сами.** События импорта и сбоев
  приходят сразу; их создаёт мастер настройки или кнопка в настройках.
- **Логи одним архивом.** Настройки → Диагностика → «Скачать логи»:
  CinePick, Prowlarr, Radarr, Sonarr, Jellyfin и qBittorrent; токены и
  пароли вырезаются перед упаковкой.
- **Диагностика индексаторов.** Почему релиз не нашёлся, не скачался или
  не импортировался, с подсказками, какую настройку включить.
- **Автобэкап.** Ежедневный дамп PostgreSQL с ротацией 14 дней, отдельным
  контейнером и без планировщика NAS.
- **Интеграции.** Jellyfin, Radarr, Sonarr, Prowlarr, Jellyseerr,
  qBittorrent, TMDb и YouTube — через официальные API.
- **Кеш и бюджет запросов.** Метаданные, изображения, страницы и ленты
  кешируются; preflight ограничен бюджетом, чтобы не долбить публичные API.

## Как это выглядит

```mermaid
flowchart LR
    J[Jellyfin] --> C[CinePick]
    A[Radarr / Sonarr] --> C
    P[Prowlarr] --> C
    Q[qBittorrent] --> C
    C --> W[Web / PWA]
    C --> T[Android TV]
```

## Совсем с нуля

Если Docker ещё не установлен и непонятно, с чего начать — вот весь путь.

1. **Установи Docker Desktop** — [docker.com](https://www.docker.com/products/docker-desktop/). Запусти его и дождись, пока он напишет, что работает.
2. **Скачай CinePick.** С git:

   ```sh
   git clone https://github.com/skarncore/kinorio.git
   ```

   Без git: на странице репозитория **Code → Download ZIP**, распакуй архив.
3. **Открой терминал в папке CinePick.** В Finder или проводнике: правой кнопкой по папке → «Новый терминал в папке» (Windows) / «Открыть терминал» (macOS).
4. **Запусти установщик.**

   macOS / Linux:

   ```sh
   ./install.sh
   ```

   Если пишет «Permission denied»: `chmod +x install.sh`, затем снова `./install.sh`.

   Windows (PowerShell в этой же папке):

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
5. **Подожди 5–15 минут.** Скачиваются образы. В конце появится «Готово», адрес, логин, пароль и `SETUP_TOKEN`.
6. **Открой адрес в браузере** (обычно `http://localhost:8080` или `http://<IP>:8080`), войди с логином и паролем из вывода и пройди мастер. Ключ TMDb можно получить на [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api).

Установщик сам поднимает CinePick, Jellyfin, Radarr, Sonarr, Prowlarr и qBittorrent и получает их API-ключи. Вручную подключать ничего не нужно.

Если что-то пошло не так:

- «Docker не найден» — Docker Desktop не запущен;
- порт по умолчанию занят — установщик сам возьмёт следующий свободный и напишет об этом; если нужен конкретный порт, задай его явно: `WEB_PORT=8081 ./install.sh`, в PowerShell — `$env:WEB_PORT=8081; .\install.ps1`. Занятый явный порт останавливает установку с подсказкой;
- браузер спрашивает логин и пароль — это HTTP Basic, введи данные из вывода установщика (после мастера он спросит их ещё раз). Браузер запоминает их для этого адреса, поэтому постеры и видео тоже открываются;
- повторный запуск — просто `./install.sh`: он обновит стек и не тронет пароли.

## Быстрый старт

Нужен Docker и ключ TMDb API. Jellyfin, Radarr, Sonarr, Prowlarr и
qBittorrent подключаются в настройках и могут быть необязательными.

Linux/macOS:

```sh
./install.sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Установщик поднимает CinePick и companion-сервисы, генерирует `.env` с
паролями и ключами и выводит адрес, логин и `SETUP_TOKEN`. Дальше откройте
`http://localhost:8080` и пройдите мастер первого запуска — он проверит
сервисы и поможет подключить Jellyfin.

Ручной запуск для разработки:

```sh
cp .env.example .env      # заполните <CHANGE_ME_...>
docker compose -f docker-compose.yml up -d --build
```

Обновление и резервная копия: `./install.sh --update` и
`./install.sh --backup`. Torznab-прокси для Radarr/Sonarr настраивается
через `TORZNAB_INDEXERS`; подробности — в [docs/INDEXERS.md](docs/INDEXERS.md).

## Интеграции

| Сервис | Роль |
|---|---|
| **Jellyfin** | медиатека, качество, аудиодорожки, воспроизведение |
| **TMDb** | каталог, метаданные, постеры, трейлеры |
| **Prowlarr** | поиск релизов |
| **Radarr / Sonarr** | заявки и загрузка |
| **Jellyseerr** | опциональные заявки |
| **qBittorrent** | прогресс загрузок |
| **Android TV** | нативный Media3-плеер |

Лицензии и условия сторонних сервисов — в [THIRD_PARTY.md](THIRD_PARTY.md).
CinePick не связан с ними и не является официальным клиентом.

## Требования

- Docker / Docker Compose;
- ключ TMDb API;
- Jellyfin — для медиатеки и воспроизведения;
- Prowlarr + Radarr/Sonarr + qBittorrent — для поиска и загрузок;
- медиатека на диске, доступном контейнерам.

## Экспериментально: «три варианта»

Сценарий «жанр → три фильма → трейлеры → финалист» есть в интерфейсе, но
пока не является основным и меньше обкатан, чем остальные разделы. Он
полезен, когда не хочется выбирать из каталога, но мы не обещаем, что это
заменит полноценный рекомендательный сервис.

## Roadmap

- [ ] установщик в одну кнопку;
- [ ] мастер первого старта в веб-интерфейсе;
- [ ] настройки по подразделам;
- [ ] диагностика индексаторов: почему раздача не подхватилась;
- [ ] DTS core через tinyalsa на Android TV.

## Для разработчиков

```sh
cd backend && python -m pytest
cd frontend && npm ci && npm test && npm run build
```

Публичный репозиторий — снапшот. Правила для issues/PR и безопасность:
[CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md).

## Версии

| Приложение | Источник | Сейчас |
|---|---|---|
| Server/Web | `VERSION` | `1.36.0` |
| Android TV | `android/cinepick-tv/version` | `1.0.111` |

## Сторонние сервисы

CinePick работает с Jellyfin, Radarr, Sonarr, Prowlarr, Jellyseerr,
qBittorrent, TMDb и YouTube через их официальные API, не включает их код
и не является официальным клиентом этих проектов. Лицензии, условия и
товарные знаки — в [THIRD_PARTY.md](THIRD_PARTY.md).

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Лицензия

CinePick распространяется под **GNU Affero General Public License v3.0**
(AGPL-3.0-only) — см. [LICENSE](LICENSE).

Версии до 1.35.0 включительно были опубликованы под MIT; для уже полученных
копий этих версий лицензия MIT сохраняет силу.
