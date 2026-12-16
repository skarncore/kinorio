# Сторонние сервисы и лицензии

CinePick (Kinorio) — самостоятельный проект. Он общается со сторонними
сервисами по их официальным HTTP API и **не включает, не изменяет и не
распространяет их код**. Названия сервисов используются только для
описания совместимости; проект не связан с ними и не является официальным
клиентом. Сам CinePick распространяется под AGPL-3.0-only.

| Сервис | Роль в CinePick | Лицензия / условия | Ссылка |
|---|---|---|---|
| **Radarr** | заявки и загрузка фильмов | GPL-3.0 | https://github.com/Radarr/Radarr |
| **Sonarr** | заявки и загрузка сериалов | GPL-3.0 | https://github.com/Sonarr/Sonarr |
| **Prowlarr** | поиск релизов | GPL-3.0 | https://github.com/Prowlarr/Prowlarr |
| **Jellyfin** | медиатека и воспроизведение | GPL-2.0 | https://github.com/jellyfin/jellyfin |
| **Jellyseerr** | опциональные заявки | MIT | https://github.com/Fallenbagel/jellyseerr |
| **qBittorrent** | клиент загрузок | GPL-2.0 | https://github.com/qbittorrent/qBittorrent |
| **TMDb API** | каталог, метаданные, постеры | условия TMDb API | https://www.themoviedb.org/ |
| **YouTube IFrame Player** | трейлеры | YouTube API Services Terms | https://developers.google.com/youtube/terms/api-services-terms-of-service |

## TMDb

This product uses the TMDB API but is not endorsed or certified by TMDB.

Продукт использует TMDb API, но не одобрен и не сертифицирован TMDb.
Ссылка: https://www.themoviedb.org/

## Товарные знаки

Jellyfin, Radarr, Sonarr, Prowlarr, Jellyseerr, qBittorrent, TMDb и YouTube
являются товарными знаками соответствующих владельцев. CinePick не
аффилирован с ними и не действует от их имени.

## Docker и APK

- `docker-compose.yml` ссылается на образы сторонних проектов. Образы
  загружаются из реестров и сохраняют свои лицензии; при их
  распространении или изменении нужно соблюдать лицензии оригиналов.
- APK использует AndroidX и Media3 (Apache-2.0). При распространении APK
  сохраняйте уведомления Apache-2.0, прилагаемые к этим библиотекам.
