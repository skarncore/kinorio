import { describe, expect, it } from "vitest";
import { navigationIntent } from "./useSpatialNavigation";

describe("navigationIntent: D-pad и поля", () => {
  it("из текстового поля Up/Down выводят фокус, Left/Right — каретка", () => {
    const field = { tagName: "INPUT", type: "search" };
    expect(navigationIntent(field, "ArrowUp")).toBe("navigate");
    expect(navigationIntent(field, "ArrowDown")).toBe("navigate");
    expect(navigationIntent(field, "ArrowLeft")).toBe("native");
    expect(navigationIntent(field, "ArrowRight")).toBe("native");
  });

  it("textarea и contenteditable ведут себя как текст", () => {
    expect(navigationIntent({ tagName: "TEXTAREA" }, "ArrowDown")).toBe("navigate");
    expect(navigationIntent({ tagName: "TEXTAREA" }, "ArrowLeft")).toBe("native");
    expect(
      navigationIntent({ tagName: "DIV", isContentEditable: true }, "ArrowUp"),
    ).toBe("navigate");
  });

  it("чекбоксы и радио не держат стрелки", () => {
    for (const type of ["checkbox", "radio"]) {
      for (const key of ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]) {
        expect(navigationIntent({ tagName: "INPUT", type }, key)).toBe("navigate");
      }
    }
  });

  it("range и select меняют значение Left/Right, а Up/Down уходят", () => {
    expect(navigationIntent({ tagName: "INPUT", type: "range" }, "ArrowRight")).toBe(
      "native",
    );
    expect(navigationIntent({ tagName: "INPUT", type: "range" }, "ArrowDown")).toBe(
      "navigate",
    );
    expect(navigationIntent({ tagName: "SELECT" }, "ArrowLeft")).toBe("native");
    expect(navigationIntent({ tagName: "SELECT" }, "ArrowUp")).toBe("navigate");
  });

  it("прочие input (number, date) не залипают", () => {
    expect(navigationIntent({ tagName: "INPUT", type: "number" }, "ArrowUp")).toBe(
      "navigate",
    );
    expect(navigationIntent({ tagName: "INPUT", type: "date" }, "ArrowDown")).toBe(
      "navigate",
    );
  });

  it("вне полей и для не-стрелок — обычное поведение", () => {
    expect(navigationIntent(null, "ArrowDown")).toBe("navigate");
    expect(navigationIntent({ tagName: "BUTTON" }, "ArrowLeft")).toBe("navigate");
    expect(navigationIntent({ tagName: "INPUT", type: "text" }, "Enter")).toBe(
      "native",
    );
  });
});
