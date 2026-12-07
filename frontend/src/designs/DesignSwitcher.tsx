import { useEffect, useRef, useState } from "react";
import { Check, Palette } from "lucide-react";
import { DESIGNS, type DesignId } from "./registry";
import { useDesign } from "./DesignProvider";

export default function DesignSwitcher({ compact = false }: { compact?: boolean }) {
  const { design, setDesign } = useDesign();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const pick = (id: DesignId) => {
    setDesign(id);
    setOpen(false);
  };

  return (
    <div className={`ds-switch${compact ? " ds-switch-compact" : ""}`} ref={ref}>
      <button
        type="button"
        className="ds-switch-btn"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Оформление"
      >
        <Palette size={16} aria-hidden />
        <span>Оформление</span>
      </button>
      {open && (
        <div className="ds-switch-menu" role="menu">
          {DESIGNS.map((item) => (
            <button
              key={item.id}
              type="button"
              role="menuitemradio"
              aria-checked={item.id === design}
              className={`ds-switch-item${item.id === design ? " is-active" : ""}`}
              onClick={() => pick(item.id)}
            >
              <span className="ds-switch-swatch" style={{ background: item.swatch }} />
              <span className="ds-switch-text">
                <strong>{item.name}</strong>
                <small>{item.tagline}</small>
              </span>
              {item.id === design && <Check size={16} aria-hidden />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
