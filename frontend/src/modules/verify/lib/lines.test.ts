import { clientToNorm, distToSegment, dragLine, hitTest, inNormal, inSideOf, lineLength, newLine, nextName, overlayRect, swapSide, type VirtualLine } from "./lines";

const L = (o: Partial<VirtualLine> = {}): VirtualLine => ({ id: "a", name: "A", x1: 0.2, y1: 0.5, x2: 0.8, y2: 0.5, color: "#ffcc00", ...o });
const size = { w: 1000, h: 500 };

describe("lines geometry", () => {
  it("measures distance to a segment, clamped at the ends", () => {
    expect(distToSegment(5, 3, 0, 0, 10, 0)).toBe(3);
    expect(distToSegment(-4, 3, 0, 0, 10, 0)).toBe(5);
    expect(distToSegment(1, 1, 0, 0, 0, 0)).toBeCloseTo(Math.SQRT2);
  });

  it("hits an endpoint before the body", () => {
    expect(hitTest([L()], 0.2, 0.5, size)).toEqual({ id: "a", part: "p1" });
    expect(hitTest([L()], 0.8, 0.5, size)).toEqual({ id: "a", part: "p2" });
    expect(hitTest([L()], 0.5, 0.5, size)).toEqual({ id: "a", part: "body" });
  });

  it("misses when far from every line, and prefers the line drawn on top", () => {
    expect(hitTest([L()], 0.5, 0.9, size)).toBeNull();
    expect(hitTest([L({ id: "a" }), L({ id: "b" })], 0.5, 0.5, size)?.id).toBe("b");
  });

  it("uses pixels, not fractions, for tolerance", () => {
    // 0.01 of the height is 5px on this picture: still a body hit; 0.03 is 15px: a miss
    expect(hitTest([L()], 0.5, 0.51, size)?.part).toBe("body");
    expect(hitTest([L()], 0.5, 0.53, size)).toBeNull();
  });

  it("drags an endpoint and clamps to the picture", () => {
    expect(dragLine(L(), "p2", 1.5, -2)).toMatchObject({ x2: 1, y2: 0, x1: 0.2, y1: 0.5 });
  });

  it("moves the whole line but never off the picture", () => {
    const m = dragLine(L(), "body", 0, 0, 0.5, 0.1);
    expect(m.x2).toBeCloseTo(1); expect(m.x1).toBeCloseTo(0.4); expect(m.y1).toBeCloseTo(0.6);
    expect(lineLength(m)).toBeCloseTo(lineLength(L()));
  });

  it("names new lines without clashing", () => {
    expect(nextName([])).toBe("Line 1");
    expect(nextName([L({ name: "Line 2" })])).toBe("Line 3");
    expect(newLine([], 2, -1)).toMatchObject({ x1: 1, y1: 0, x2: 1, y2: 0 });
  });

  it("converts pointer position to the picture box", () => {
    expect(clientToNorm(150, 60, { left: 100, top: 10, width: 200, height: 100 })).toEqual({ x: 0.25, y: 0.5 });
    expect(clientToNorm(0, 999, { left: 100, top: 10, width: 200, height: 100 })).toEqual({ x: 0, y: 1 });
  });

  it("places the overlay with zoom and pan applied", () => {
    expect(overlayRect({ x: 10, y: 20, w: 100, h: 50 }, { tx: 5, ty: -5, scale: 2 })).toEqual({ x: 25, y: 35, w: 200, h: 100 });
  });
});

describe("IN side", () => {
  it("points the arrow to the right of p1->p2 as seen on screen (y down)", () => {
    // left to right along a horizontal line: "right" is DOWN the screen
    expect(inNormal(L({ in_side: "right" }), size)).toEqual({ nx: -0, ny: 1 });
    const left = inNormal(L({ in_side: "left" }), size)!;
    expect(left.nx).toBeCloseTo(0); expect(left.ny).toBe(-1);
    // reversing the line flips which way "right" points
    expect(inNormal(L({ in_side: "right", x1: 0.8, x2: 0.2 }), size)!.ny).toBe(-1);
  });
  it("is a unit vector in pixels, even on a wide picture and a diagonal line", () => {
    const n = inNormal(L({ in_side: "right", x1: 0, y1: 0, x2: 1, y2: 1 }), { w: 1000, h: 500 })!;
    expect(Math.hypot(n.nx, n.ny)).toBeCloseTo(1);
    expect(n.nx * 1000 + n.ny * 500).toBeCloseTo(0); // perpendicular to the pixel direction (1000, 500)
  });
  it("is null when the side is not set or the line has no length", () => {
    expect(inNormal(L(), size)).toBeNull();
    expect(inNormal(L({ in_side: "right", x2: 0.2 }), size)).toBeNull();
  });
  it("swaps, and sets right when nothing was set", () => {
    expect(swapSide(L()).in_side).toBe("right");
    expect(swapSide(L({ in_side: "right" })).in_side).toBe("left");
    expect(swapSide(L({ in_side: "left" })).in_side).toBe("right");
  });
  it("says whether a point is on the IN or the OUT side", () => {
    const r = L({ in_side: "right" });
    expect(inSideOf(r, 0.5, 0.8, size)).toBe("in");   // below the line
    expect(inSideOf(r, 0.5, 0.2, size)).toBe("out");
    expect(inSideOf(swapSide(r), 0.5, 0.8, size)).toBe("out");
    expect(inSideOf(r, 0.5, 0.5, size)).toBeNull();   // on the line
    expect(inSideOf(L(), 0.5, 0.8, size)).toBeNull(); // not set
  });
  it("keeps the side when a line is dragged", () => {
    expect(dragLine(L({ in_side: "left" }), "p2", 0.9, 0.7).in_side).toBe("left");
    expect(dragLine(L({ in_side: "left" }), "body", 0.5, 0.6, 0.05, 0.05).in_side).toBe("left");
  });
});
