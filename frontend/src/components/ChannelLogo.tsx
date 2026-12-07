import type { SyntheticEvent } from "react";
import { analyzeLogo } from "../logo";

interface Props {
  name: string;
  logo: string | null;
  className?: string;
  /** грузить сразу: для списка каналов, где логотип иначе «догоняет» прокрутку */
  eager?: boolean;
}

/**
 * Логотип канала с общими правилами для карточек и программы передач:
 * подложка для прозрачных логотипов, масштаб по содержимому, инициалы,
 * если картинка не загрузилась.
 */
export default function ChannelLogo({ name, logo, className, eager }: Props) {
  const onLoad = (event: SyntheticEvent<HTMLImageElement>) => {
    const image = event.currentTarget;
    const { lightBackdrop, scale } = analyzeLogo(image);
    if (lightBackdrop) image.parentElement?.classList.add("logo-light");
    if (scale > 1) image.style.transform = `scale(${scale})`;
  };

  const onError = (event: SyntheticEvent<HTMLImageElement>) => {
    event.currentTarget.parentElement?.classList.add("logo-failed");
  };

  return (
    <span className={`tv-logo${className ? ` ${className}` : ""}`}>
      <span className="tv-logo-fallback">{name.slice(0, 2)}</span>
      {logo && (
        <img
          src={`/api/iptv/logo?url=${encodeURIComponent(logo)}`}
          alt=""
          loading={eager ? "eager" : "lazy"}
          decoding="async"
          referrerPolicy="no-referrer"
          onLoad={onLoad}
          onError={onError}
        />
      )}
    </span>
  );
}
