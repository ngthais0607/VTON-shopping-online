import { describe, expect, it } from "vitest";
import { GARMENT_SIZES } from "@/lib/demo-upper/demoCatalog";
import { BODY_PRESETS, DEFAULT_BODY } from "@/lib/demo-upper/demoPresets";
import { computeFitHints, easeHint, INSUFFICIENT, shoulderHint } from "@/lib/demo-upper/fitHints";

describe("fit hints", () => {
  it("T09: chest 104 with S gives ease −8 and a tight warning, and the size is not overwritten", () => {
    const garment = { ...GARMENT_SIZES.S };
    const hints = computeFitHints({ ...DEFAULT_BODY, chestCm: 104 }, garment);
    expect(hints.chest.diffCm).toBe(-8);
    expect(hints.chest.tone).toBe("tight");
    expect(hints.chest.label).toBe("Tight for your measurements");
    expect(hints.warnings.some((w) => w.includes("chest"))).toBe(true);
    expect(garment).toEqual(GARMENT_SIZES.S);
  });

  it("thresholds of chest and waist ease", () => {
    expect(easeHint(-0.1).tone).toBe("tight");
    expect(easeHint(0).tone).toBe("snug");
    expect(easeHint(3.9).tone).toBe("snug");
    expect(easeHint(4).tone).toBe("regular");
    expect(easeHint(12).tone).toBe("regular");
    expect(easeHint(12.1).tone).toBe("loose");
  });

  it("shoulder thresholds: < −1 narrow, −1..+3 regular, > +3 dropped", () => {
    expect(shoulderHint(-1.1).tone).toBe("tight");
    expect(shoulderHint(-1).tone).toBe("regular");
    expect(shoulderHint(3).tone).toBe("regular");
    expect(shoulderHint(3.1).tone).toBe("loose");
  });

  it("Broad preset: L regular, M snug, S tight at the chest", () => {
    const broad = BODY_PRESETS.find((p) => p.id === "broad")!.body;
    expect(computeFitHints(broad, GARMENT_SIZES.L).chest.tone).toBe("regular");
    expect(computeFitHints(broad, GARMENT_SIZES.M).chest.tone).toBe("snug");
    expect(computeFitHints(broad, GARMENT_SIZES.S).chest.tone).toBe("tight");
  });

  it("missing data gives the not-enough-data label, never a percentage", () => {
    const hints = computeFitHints(DEFAULT_BODY, GARMENT_SIZES.M, { chestCm: false });
    expect(hints.chest.label).toBe(INSUFFICIENT);
    expect(hints.chest.diffCm).toBeNull();
    const all = JSON.stringify(computeFitHints(DEFAULT_BODY, GARMENT_SIZES.M));
    expect(all).not.toMatch(/%/);
  });
});
