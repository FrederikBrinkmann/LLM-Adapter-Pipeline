import { describe, expect, it } from "vitest";
import { diffLines, stableJson, withContext } from "./diff";

describe("diffLines", () => {
  it("findet hinzugefügte, entfernte und gleiche Zeilen", () => {
    expect(diffLines("a\nb\nc", "a\nx\nc")).toEqual([
      { kind: "same", text: "a" }, { kind: "del", text: "b" }, { kind: "add", text: "x" }, { kind: "same", text: "c" },
    ]);
    expect(diffLines("a", "a\nb")).toEqual([{ kind: "same", text: "a" }, { kind: "add", text: "b" }]);
    expect(diffLines("a\nb", "b")).toEqual([{ kind: "del", text: "a" }, { kind: "same", text: "b" }]);
  });

  it("zeigt nur Änderungen mit Umgebung", () => {
    const lines = diffLines(Array.from({ length: 20 }, (_, i) => `z${i}`).join("\n"), Array.from({ length: 20 }, (_, i) => (i === 10 ? "neu" : `z${i}`)).join("\n"));
    const shown = withContext(lines, 1);
    expect(shown).toEqual([null, { kind: "same", text: "z9" }, { kind: "del", text: "z10" }, { kind: "add", text: "neu" }, { kind: "same", text: "z11" }].slice(1));
  });

  it("vergleicht JSON unabhängig von der Reihenfolge der Schlüssel", () => {
    expect(stableJson({ b: 1, a: { d: 2, c: [3] } })).toBe(stableJson({ a: { c: [3], d: 2 }, b: 1 }));
    expect(diffLines(stableJson({ b: 1, a: 2 }), stableJson({ a: 2, b: 1 })).every((l) => l.kind === "same")).toBe(true);
  });
});
