import { DESIGNS } from "../../designs/registry";
import { useDesign } from "../../designs/DesignProvider";

export default function AppearanceSection() {
  const { design, setDesign } = useDesign();

  return (
    <section className="title-section">
      <h2>Оформление</h2>
      <p className="muted">
        Вариант интерфейса сохраняется в браузере и не влияет на данные и логику.
      </p>
      <div className="design-pick">
        {DESIGNS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`design-pick-item${item.id === design ? " is-active" : ""}`}
            onClick={() => setDesign(item.id)}
          >
            <span className="design-pick-swatch" style={{ background: item.swatch }} />
            <span>
              <strong>{item.name}</strong>
              <small>{item.tagline}</small>
            </span>
          </button>
        ))}
      </div>
      <p className="muted">
        <a href="/design-lab">Открыть Design Lab</a> — сравнение вариантов и компонентов.
      </p>
    </section>
  );
}
