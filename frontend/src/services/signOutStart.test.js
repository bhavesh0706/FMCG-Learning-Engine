import { afterEach, describe, expect, it, vi } from "vitest";
import axios from "axios";
import { signIn, signOut } from "./auth";

describe("landing page after sign-out and sign-in", () => {
  afterEach(() => vi.restoreAllMocks());

  it("sign-out clears the page address, also if the closing app writes it back", async () => {
    window.history.replaceState(null, "", "/#/my-surveys");
    signOut("expired"); // a reason: no logout call to the server
    expect(window.location.hash).toBe("");
    window.location.hash = "#/projects"; // the closing app writes its page back
    await new Promise((r) => setTimeout(r, 5));
    expect(window.location.hash).toBe("");
  });

  it("sign-in starts without a page address, so the role's first page opens", async () => {
    window.history.replaceState(null, "", "/#/projects");
    vi.spyOn(axios, "post").mockResolvedValue({ data: { token: "t", user: { id: 1, role: "admin" } } });
    await signIn("http://x", "9876543210", "pw");
    expect(window.location.hash).toBe("");
    signOut("expired");
  });
});
