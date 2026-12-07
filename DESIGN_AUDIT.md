# Аудит фронтенда Kinorio (для Design Lab)

Дата: 2026-11-26. Состояние рабочего дерева на момент аудита: чистое,
неотслеживаемых файлов нет (кроме `patches/` и `presentation/`).

## Стек

| Слой | Технологии |
| --- | --- |
| UI | React 18.3, TypeScript 5.5, Vite 5.4 |
| Роутинг | react-router-dom 6.30.6 (BrowserRouter, lazy-страницы) |
| Стили | один глобальный `src/styles.css` (~6 400 строк), CSS-переменные в `:root` |
| Видео | hls.js, dashjs; на ТВ — нативный Media3 через JS-мост |
| Тесты | vitest (9 файлов, 49 тестов), `tsc --noEmit` входит в `npm run build` |
| UI-библиотеки | изначально не было; теперь добавлены Motion 14.14.0, Embla React 8.6.0, Lucide React 1.80.0 |

Официальные документы, использованные при выборе:

- shadcn/ui: https://ui.shadcn.com/docs/installation/vite — Vite возможен,
  но требуются Tailwind и настройка aliases; добавлять Tailwind ради вариаций
  означало бы затронуть глобальный CSS без нужды.
- HeroUI: https://www.heroui.com/docs/guide/introduction — React-компоненты
  и Tailwind-подход; большой пересекающийся визуальный слой.
- Mantine: https://mantine.dev/getting-started/ — широкий набор компонентов,
  свои стили и provider; не нужен для четырёх изолированных дизайн-систем.
- Motion: https://motion.dev/docs/react — совместимые с React декларативные
  анимации и `useReducedMotion`.
- Embla: https://www.embla-carousel.com/get-started/react/ — headless carousel.
- Lucide: https://lucide.dev/guide/packages/lucide-react — tree-shakable SVG.
- Magic UI / Aceternity UI / 21st.dev поставляют главным образом шаблоны/
  копируемые компоненты на Tailwind; не интегрировались, чтобы не добавлять
  вторую CSS-архитектуру.

## Страницы

`/` — главная, `/pick`, `/movies`, `/series`, `/cartoons`, `/anime`,
`/calendar`, `/tv`, `/library`, `/downloads`, `/following`, `/history`,
`/title/:tmdbId`, `/person/:personId`, `/search`, `/settings`,
`/session/:id` + `/reel` + `/final`.

## Ключевые компоненты

- `Header` — логотип, поиск, двухстрочная навигация.
- `MovieCard`, `MiniTitleCard` — карточки фильмов.
- `TitlePage` — 1 200 строк: hero, постер, действия, раздачи, сезоны, рекомендации.
- `TvPlayer`, `TrailerModal`, `TrailerReel` — воспроизведение и трейлеры.
- `SearchPanel`, `StatusBadge`, `WatchRing`, `SeriesStatus`, `SeedPicker`.

## Данные

`src/api.ts` — типизированный клиент (`trending`, `libraryRecent`, `titleDetail`,
`search`, `requests`, …). Бизнес-логика заявок и апгрейдов живёт в
`requests.ts`, `playbackChoice.ts`, `nativePlayer.ts`.

## Совместимость UI-библиотек

| Библиотека | Вердикт |
| --- | --- |
| shadcn/ui | требует Tailwind и переписывания разметки — несовместимо с текущим CSS-подходом |
| HeroUI, Mantine | тяжёлые провайдеры и собственные стили, конфликт с глобальным `styles.css` |
| Magic UI, Aceternity, 21st.dev | копипаст Tailwind-компонентов, без Tailwind не работают |
| **Motion** | совместим (React 18), даёт анимации без CSS-конфликтов |
| **Lucide Icons** | чистые SVG-иконки, не тянет стили |
| **Embla Carousel** | headless-карусель, стилизуется своим CSS |

Решение: не ставить тяжёлые библиотеки, а собрать четыре варианта на
собственных компонентах + Motion + Lucide + Embla. Это сохраняет текущий
дизайн нетронутым и не создаёт конфликтов CSS.

## Риски, которые учтены

- `html { font-size: 24px }` и масштаб UI — новые стили используют `px`/`clamp`,
  чтобы не зависеть от масштаба.
- Глобальные правила для `h1/h2/h3` (Georgia) — варианты переопределяют
  типографику только внутри своих контейнеров.
- ТВ-режим (WebView 83) — избегаем `:has`, `color-mix` используем только в
  Design Lab (десктоп), в основных экранах — обычные rgba.
