import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Card, Status } from "../types";
import StatusBadge from "./StatusBadge";

interface Props {
  onPick: (card: Card) => void;
  placeholder: string;
}

export default function SeedPicker({ onPick, placeholder }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Card[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onClickOutside = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  useEffect(() => {
    if (query.trim().length < 2) {
      setResults([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    const timer = window.setTimeout(() => {
      abort.current?.abort();
      const controller = new AbortController();
      abort.current = controller;
      api
        .search(query, "all", controller.signal)
        .then((response) => {
          setResults(response.results);
          setOpen(true);
        })
        .catch((error) => {
          if (error.name !== "AbortError") setResults([]);
        })
        .finally(() => setLoading(false));
    }, 350);
    return () => window.clearTimeout(timer);
  }, [query]);

  return (
    <div className="seed-picker" ref={box}>
      <input
        className="input"
        value={query}
        placeholder={placeholder}
        onChange={(event) => setQuery(event.target.value)}
        onFocus={() => results.length && setOpen(true)}
      />
      {loading && <span className="input-hint">Ищем…</span>}
      {open && results.length > 0 && (
        <ul className="seed-list">
          {results.slice(0, 8).map((card) => (
            <li key={card.tmdb_id}>
              <button
                type="button"
                onClick={() => {
                  onPick(card);
                  setQuery(card.title);
                  setOpen(false);
                }}
              >
                {card.poster_url && <img src={card.poster_url} alt="" />}
                <span>
                  <strong>{card.title}</strong>
                  <em>
                    {card.year ?? ""} · <StatusLabel status={card.status} />
                  </em>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function StatusLabel({ status }: { status: Status }) {
  return <StatusBadge status={status} />;
}
