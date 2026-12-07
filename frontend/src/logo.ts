/**
 * Разбор логотипа по пикселям: нужна ли светлая подложка и насколько
 * можно увеличить рисунок, чтобы он не терялся в полях картинки.
 *
 * Многие логотипы — это цветной баннер с маленькой надписью по центру.
 * Такому изображению масштаб 1 не нужен: увеличиваем его внутри блока
 * карточки (overflow: hidden не даёт выйти за пределы), пока надпись не
 * займёт разумную долю кадра.
 */
export interface LogoAnalysis {
  lightBackdrop: boolean;
  scale: number;
}

const SIZE = 64;
const MAX_SCALE = 2.5;
// padding у .tv-logo img (6px с каждой стороны)
const IMG_PADDING = 12;

export function analyzeLogo(img: HTMLImageElement): LogoAnalysis {
  const fallback: LogoAnalysis = { lightBackdrop: false, scale: 1 };
  try {
    const canvas = document.createElement("canvas");
    canvas.width = SIZE;
    canvas.height = SIZE;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return fallback;
    ctx.clearRect(0, 0, SIZE, SIZE);
    ctx.drawImage(img, 0, 0, SIZE, SIZE);
    const { data } = ctx.getImageData(0, 0, SIZE, SIZE);

    let transparent = 0;
    let opaque = 0;
    let veryLight = 0;
    for (let index = 0; index < data.length; index += 4) {
      const alpha = data[index + 3];
      if (alpha < 24) {
        transparent += 1;
        continue;
      }
      if (alpha > 200) {
        opaque += 1;
        const luminance =
          0.2126 * data[index] + 0.7152 * data[index + 1] + 0.0722 * data[index + 2];
        if (luminance > 200) veryLight += 1;
      }
    }

    const total = data.length / 4;
    const hasOwnBackground = transparent / total < 0.15;
    // прозрачный логотип на тёмной карточке читается плохо почти всегда —
    // подложка не нужна только почти белому рисунку (иначе он исчезнет)
    const lightBackdrop =
      !hasOwnBackground && opaque > 0 && veryLight / opaque < 0.7;

    // цвет фона — среднее по четырём углам
    const corner = (x: number, y: number) => {
      const index = (y * SIZE + x) * 4;
      return [data[index], data[index + 1], data[index + 2]];
    };
    const corners = [
      corner(0, 0),
      corner(SIZE - 1, 0),
      corner(0, SIZE - 1),
      corner(SIZE - 1, SIZE - 1),
    ];
    const background = corners
      .reduce(
        (acc, color) => [
          acc[0] + color[0] / corners.length,
          acc[1] + color[1] / corners.length,
          acc[2] + color[2] / corners.length,
        ],
        [0, 0, 0],
      )
      .map(Math.round);

    let minX = SIZE;
    let minY = SIZE;
    let maxX = -1;
    let maxY = -1;
    for (let y = 0; y < SIZE; y += 1) {
      for (let x = 0; x < SIZE; x += 1) {
        const index = (y * SIZE + x) * 4;
        if (data[index + 3] <= 24) continue;
        if (hasOwnBackground) {
          const distance =
            Math.abs(data[index] - background[0]) +
            Math.abs(data[index + 1] - background[1]) +
            Math.abs(data[index + 2] - background[2]);
          if (distance <= 36) continue;
        }
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
    if (maxX < 0) return { lightBackdrop, scale: 1 };

    const contentW = (maxX - minX + 1) / SIZE;
    const contentH = (maxY - minY + 1) / SIZE;
    // рисунок занимает почти всю высоту — увеличивать нельзя, обрежется
    if (contentH > 0.88) return { lightBackdrop, scale: 1 };

    // размер, в котором картинка реально отрисована в блоке (object-fit: contain)
    const availW = Math.max(1, img.clientWidth - IMG_PADDING);
    const availH = Math.max(1, img.clientHeight - IMG_PADDING);
    const naturalW = img.naturalWidth || 0;
    const naturalH = img.naturalHeight || 0;
    let renderedW = availW;
    let renderedH = availW;
    if (naturalW > 0 && naturalH > 0) {
      const aspect = naturalW / naturalH;
      renderedH = availW / aspect;
      if (renderedH > availH) {
        renderedH = availH;
        renderedW = availH * aspect;
      }
    }

    // увеличиваем так, чтобы рисунок занял всю ширину блока
    const contentWidthPx = renderedW * contentW;
    const contentHeightPx = renderedH * contentH;
    let scale = Math.min(MAX_SCALE, availW / Math.max(1, contentWidthPx));
    // и не режем картинку по высоте больше чем на 15%
    scale = Math.min(scale, (availH * 1.15) / Math.max(1, contentHeightPx));
    if (scale < 1.05) scale = 1;
    return { lightBackdrop, scale: Math.max(1, Math.round(scale * 100) / 100) };
  } catch {
    return fallback;
  }
}
