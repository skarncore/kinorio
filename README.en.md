# CinePick

[![CI](https://github.com/skarncore/kinorio/actions/workflows/ci.yml/badge.svg)](https://github.com/skarncore/kinorio/actions/workflows/ci.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)

English | [Русский](README.md)

**A home cinema you actually want to watch.**
Self-hosted web interface for Jellyfin, Radarr, Sonarr, Prowlarr and
qBittorrent with Android TV and LG webOS clients: library, search, calendar,
IPTV, requests and a native player for the TV.

CinePick does not replace Jellyfin, Radarr, Sonarr or Prowlarr. It brings them
together into one TV-friendly interface, so a movie can be found, chosen and
started with a remote instead of switching between five tabs.

## Demo

![CinePick: home, categories, movie card and person page](docs/media/cinepick-demo.gif)

[MP4 version](docs/media/cinepick-demo.mp4) · recorded in demo mode without
connected indexers. Titles, posters and metadata come from TMDb; posters
belong to their rights holders, CinePick is not affiliated with or endorsed
by TMDb.

## Highlights

- **Native Android TV player.** Media3/ExoPlayer, AFR, AC-3/E-AC3, audio and
  subtitle track selection, episodes, resume, retry on decoder or source errors.
- **LG webOS client (experimental).** A webOS 5.0+ shell opens the CinePick
  web UI and plays library movies and episodes through the system `<video>`;
  installed via `.ipk` and an auto-installer that downloads its own
  dependencies. Not yet tested on a real TV.
- **Library with filters.** Quality, genres, years, audio tracks, search,
  infinite scroll. See what is on disk and what is not.
- **Trending and categories.** Movies, series, animation and anime as separate
  feeds, instead of one endless "everything" catalog.
- **Release calendar.** What is in cinemas and what to wait for, with tracking
  and a shortcut to a request.
- **IPTV.** Playlists, EPG, channels and HLS streams in the same interface.
- **People.** Biography, filmography, photos, family and awards from TMDb,
  Wikidata and Russian Wikipedia.
- **Quality and dubbing.** Radarr/Sonarr profiles, studio priorities,
  dub/MVO/DVO/AVO, 5.1 and lossless.
- **4K upgrades.** When a 4K request lands on 1080p, CinePick looks for a 4K
  release once a night: at most 20 movies per pass, paced between searches,
  Russian audio only.
- **One-command install.** `install.sh` and `install.ps1` bring up the stack,
  generate `.env` and fetch Prowlarr/Radarr/Sonarr API keys; the first-run
  wizard checks services and helps set up Jellyfin.
- **Android TV pairing.** A one-time code on the TV and Jellyfin Quick
  Connect, without typing the Jellyfin password on every device.
- **Sectioned settings.** Services, indexers, downloads, IPTV, network
  access, Android TV, library and diagnostics instead of one long form.
- **Automatic Radarr/Sonarr webhooks.** Import and failure events arrive
  immediately; the wizard and a button in settings create them for you.
- **Logs in one archive.** Settings → Diagnostics → "Download logs":
  CinePick, Prowlarr, Radarr, Sonarr, Jellyfin and qBittorrent; tokens and
  passwords are stripped before packaging.
- **Indexer diagnostics.** Why a release was not found, downloaded or
  imported, with concrete settings to check.
- **Automatic backups.** A daily PostgreSQL dump with 14-day rotation, in its
  own container and without relying on a NAS scheduler.
- **Integrations.** Jellyfin, Radarr, Sonarr, Prowlarr, Jellyseerr,
  qBittorrent, TMDb and YouTube via official APIs.
- **Cache and request budget.** Metadata, images, pages and feeds are cached;
  preflight is budget-limited to avoid hammering public APIs.

## How it looks

```mermaid
flowchart LR
    J[Jellyfin] --> C[CinePick]
    A[Radarr / Sonarr] --> C
    P[Prowlarr] --> C
    Q[qBittorrent] --> C
    C --> W[Web / PWA]
    C --> T[Android TV]
    C --> L[LG webOS]
```

## From scratch

If Docker is not installed yet and you are not sure where to start, this is the whole path.

1. **Install Docker Desktop** — [docker.com](https://www.docker.com/products/docker-desktop/). Start it and wait until it reports that it is running.
2. **Download CinePick.** With git:

   ```sh
   git clone https://github.com/skarncore/kinorio.git
   ```

   Without git: on the repository page choose **Code → Download ZIP** and unpack it.
3. **Open a terminal in the CinePick folder.** In Explorer or Finder: right-click the folder → "Open in Terminal" (Windows) / "New Terminal at Folder" (macOS).
4. **Run the installer.**

   macOS / Linux:

   ```sh
   ./install.sh
   ```

   If it says "Permission denied": `chmod +x install.sh`, then run `./install.sh` again.

   Windows (PowerShell in the same folder):

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
5. **Wait 5–15 minutes.** Docker images are being downloaded. At the end the installer prints "Done", the address, login, password and `SETUP_TOKEN`.
6. **Open the address in a browser** (usually `http://localhost:8080` or `http://<IP>:8080`), sign in with the printed credentials and complete the wizard. Get a TMDb key at [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api).

The installer brings up CinePick, Jellyfin, Radarr, Sonarr, Prowlarr and qBittorrent and fetches their API keys. Nothing has to be connected by hand.

If something goes wrong:

- "Docker not found" — Docker Desktop is not running;
- the default port is busy — the installer picks the next free one and says so; to pin a port, set it explicitly: `WEB_PORT=8081 ./install.sh`, in PowerShell `$env:WEB_PORT=8081; .\install.ps1`. An explicitly set busy port stops the installation with a hint;
- the browser asks for a login and password — that is HTTP Basic, use the credentials printed by the installer (it asks once more after the wizard). The browser remembers them for this address, so posters and video load too;
- to run again, just `./install.sh`: it updates the stack and keeps your passwords.

## Quick start

You need Docker and a TMDb API key. Jellyfin, Radarr, Sonarr, Prowlarr and
qBittorrent are configured in settings and may be optional.

Linux/macOS:

```sh
./install.sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

The installer brings up CinePick and companion services, generates `.env`
with passwords and keys, and prints the address, login and `SETUP_TOKEN`.
Then open `http://localhost:8080` and complete the first-run wizard: it checks
services and helps connect Jellyfin.

Manual development start:

```sh
cp .env.example .env      # fill in <CHANGE_ME_...>
docker compose -f docker-compose.yml up -d --build
```

Update and backup: `./install.sh --update` and `./install.sh --backup`. The
Torznab proxy for Radarr/Sonarr is configured via `TORZNAB_INDEXERS`; see
[docs/INDEXERS.md](docs/INDEXERS.md).

## Integrations

| Service | Role |
|---|---|
| **Jellyfin** | library, quality, audio tracks, playback |
| **TMDb** | catalog, metadata, posters, trailers |
| **Prowlarr** | release search |
| **Radarr / Sonarr** | requests and downloads |
| **Jellyseerr** | optional requests |
| **qBittorrent** | download progress |
| **Android TV** | native Media3 player |
| **LG webOS** | shell app (experimental) |

Third-party licenses and terms are in [THIRD_PARTY.md](THIRD_PARTY.md).
CinePick is not affiliated with them and is not an official client.

## Requirements

- Docker / Docker Compose;
- TMDb API key;
- Jellyfin for the library and playback;
- Prowlarr + Radarr/Sonarr + qBittorrent for search and downloads;
- a media library on disk accessible to the containers.

## Experimental: "three picks"

The "genre → three movies → trailers → final pick" flow is available in the
UI but is not the primary path and is less battle-tested than the rest. It is
useful when you don't want to browse the catalog, but it is not a replacement
for a full recommendation service.

## Roadmap

- [ ] one-click installer;
- [ ] first-run wizard in the web UI;
- [ ] settings split into subsections;
- [ ] indexer diagnostics: why a release was not picked up;
- [ ] DTS core via tinyalsa on Android TV.

## For developers

```sh
cd backend && python -m pytest
cd frontend && npm ci && npm test && npm run build
```

The public repository is a snapshot. Issue/PR rules and security:
[CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md).

## Versions

| App | Source | Current |
|---|---|---|
| Server/Web | `VERSION` | `1.38.41` |
| Android TV | `android/cinepick-tv/version` | `1.0.131` |
| webOS TV | `webos/cinepick-tv/appinfo.json` | `0.1.3` |

## Third-party services

CinePick works with Jellyfin, Radarr, Sonarr, Prowlarr, Jellyseerr,
qBittorrent, TMDb and YouTube through their official APIs, does not include
their code and is not an official client of these projects. Licenses, terms
and trademarks are in [THIRD_PARTY.md](THIRD_PARTY.md).

This product uses the TMDB API but is not endorsed or certified by TMDB.

## License

CinePick is licensed under the **GNU Affero General Public License v3.0**
(AGPL-3.0-only) — see [LICENSE](LICENSE).

Versions up to and including 1.35.0 were published under the MIT License;
copies of those versions already obtained remain under MIT.
