import { verifyPath } from "./verifyPath";

describe("verifyPath", () => {
  it("puts absolute Verify paths under /verify", () => {
    expect(verifyPath("/")).toBe("/verify");
    expect(verifyPath("/dashboard")).toBe("/verify/dashboard");
    expect(verifyPath("/videos/3?t=1.5&with=4,5")).toBe("/verify/videos/3?t=1.5&with=4,5");
    expect(verifyPath("/compare?ids=1,2")).toBe("/verify/compare?ids=1,2");
  });
  it("leaves relative and already-prefixed paths alone", () => {
    expect(verifyPath("report")).toBe("report");
    expect(verifyPath("../x")).toBe("../x");
    expect(verifyPath("/verify")).toBe("/verify");
    expect(verifyPath("/verify/storage")).toBe("/verify/storage");
    expect(verifyPath("/verify?x=1")).toBe("/verify?x=1");
  });
  it("does not mistake a similar prefix for the module", () => {
    expect(verifyPath("/verifyme")).toBe("/verify/verifyme");
  });
});
