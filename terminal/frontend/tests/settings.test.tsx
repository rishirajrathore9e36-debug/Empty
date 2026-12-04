import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { boot, tile, typeInto } from "./app";
import { realSafety } from "./fixtures";
import { healthyRoutes } from "./helpers";

const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const modeTile = () => tile("Execution mode");

describe("Settings: execution mode", () => {
  it("cannot change the mode without the admin token", async () => {
    boot("/settings");
    await modeTile().findByText(/simulated paper venue/);
    for (const name of ["analysis only", "signal only", "paper"]) expect(button(name).disabled).toBe(true);
    expect(screen.getByText("Enter the admin token above to change the mode.")).toBeTruthy();
  });

  it("offers the safe modes once a token is typed, and never the two live modes", async () => {
    boot("/settings");
    await modeTile().findByText(/simulated paper venue/);
    typeInto("Token", "tok");
    expect(button("analysis only").disabled).toBe(false);
    expect(button("signal only").disabled).toBe(false);
    expect(button("paper").disabled).toBe(true);
    expect(button("paper").getAttribute("aria-pressed")).toBe("true");
    expect(button("manual approval").disabled).toBe(true);
    expect(button("automated live").disabled).toBe(true);
  });

  it("changes the mode with the token in a header, and shows the mode the backend now reports", async () => {
    let mode = "paper";
    const backend = boot(
      "/settings",
      healthyRoutes({
        "GET /api/safety": () => ({ body: { ...realSafety, mode } }),
        "POST /api/safety/mode": (call) => {
          mode = (call.body as { mode: string }).mode;
          return { body: { ...realSafety, mode } };
        },
      }),
    );
    await modeTile().findByText(/simulated paper venue/);
    typeInto("Token", "s3cret-token");
    fireEvent.click(button("signal only"));
    expect(await screen.findByText("Mode is now signal only.")).toBeTruthy();
    const post = backend.calls.find((c) => c.method === "POST");
    expect(post?.path).toBe("/api/safety/mode");
    expect(post?.body).toEqual({ mode: "signal_only" });
    expect(post?.headers["X-Admin-Token"]).toBe("s3cret-token");
    await waitFor(() => expect(button("signal only").getAttribute("aria-pressed")).toBe("true"));
    expect(button("paper").getAttribute("aria-pressed")).toBe("false");
  });

  it("shows the backend's refusal when the token is wrong", async () => {
    boot("/settings", healthyRoutes({ "POST /api/safety/mode": () => ({ status: 401, body: { detail: "invalid or missing X-Admin-Token" } }) }));
    await modeTile().findByText(/simulated paper venue/);
    typeInto("Token", "wrong");
    fireEvent.click(button("analysis only"));
    expect((await screen.findByRole("alert")).textContent).toBe("invalid or missing X-Admin-Token");
  });

  it("lists the server's reasons when it denies a mode", async () => {
    boot(
      "/settings",
      healthyRoutes({ "POST /api/safety/mode": () => ({ status: 409, body: { denied: true, reasons: ["the kill switch is engaged"] } }) }),
    );
    await modeTile().findByText(/simulated paper venue/);
    typeInto("Token", "tok");
    fireEvent.click(button("signal only"));
    expect((await screen.findByRole("alert")).textContent).toContain("the kill switch is engaged");
  });

  it("sends nothing at all when a live mode is clicked", async () => {
    const backend = boot("/settings");
    await modeTile().findByText(/simulated paper venue/);
    typeInto("Token", "tok");
    fireEvent.click(button("manual approval"));
    fireEvent.click(button("automated live"));
    expect(backend.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  it("states plainly what live trading needs, and that this server has it off", async () => {
    boot("/settings");
    const text = await modeTile().findByText(/The two live modes cannot be selected here/);
    expect(text.textContent).toContain("This server: live trading is off, real accounts are refused.");
  });
});

describe("Settings: the admin token", () => {
  it("is a password field that is not remembered by the browser", () => {
    boot("/settings");
    const input = screen.getByLabelText("Token") as HTMLInputElement;
    expect(input.type).toBe("password");
    expect(input.autocomplete).toBe("off");
  });

  it("is kept in memory only: not in storage, cookies or the address", () => {
    boot("/settings");
    typeInto("Token", "s3cret-token");
    expect((screen.getByLabelText("Token") as HTMLInputElement).value).toBe("s3cret-token");
    expect(JSON.stringify({ ...localStorage })).not.toContain("s3cret-token");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("s3cret-token");
    expect(document.cookie).not.toContain("s3cret-token");
    expect(window.location.href).not.toContain("s3cret-token");
  });

  it("is forgotten when asked, and what needed it is disabled again", async () => {
    boot("/settings");
    await modeTile().findByText(/simulated paper venue/);
    typeInto("Token", "tok");
    expect(button("analysis only").disabled).toBe(false);
    fireEvent.click(button("Forget token"));
    expect((screen.getByLabelText("Token") as HTMLInputElement).value).toBe("");
    expect(button("analysis only").disabled).toBe(true);
    expect(button("Forget token").disabled).toBe(true);
  });
});

describe("Settings: connections and what is not configurable yet", () => {
  it("shows the connection facts read-only, including that the bridge cannot trade", async () => {
    boot("/settings");
    const connections = tile("Connections");
    await connections.findByText("Bridge version");
    const value = (label: string) => connections.getByText(label).nextElementSibling?.textContent;
    expect(value("Symbol")).toBe("XAUUSD-VIP");
    expect(value("Bridge state")).toBe("connected");
    expect(value("Bridge version")).toBe("0.1.0");
    expect(value("Bridge is read only")).toBe("Yes");
    expect(value("Account")).toBe("demo, VTMarkets-Demo");
    expect(value("Backend version")).toBe("0.1.0");
    expect(connections.queryByRole("textbox")).toBeNull();
  });

  it("lists six settings that do not exist yet instead of showing dead controls", () => {
    boot("/settings");
    const notes = tile("Not configurable yet").getAllByRole("note");
    expect(notes).toHaveLength(6);
    expect(notes.map((n) => n.textContent ?? "").join("|")).toContain("Needs the independent risk engine (Stage 9).");
    expect(screen.getByText(/Jake Schincariol \(MIT licence\)/)).toBeTruthy();
  });

  it("shows the chart library's attribution notice with a link to TradingView, and links the other licences", () => {
    boot("/settings");
    const about = tile("About");
    expect(about.getByText(/TradingView Lightweight Charts™\. Copyright \(c\) 2025 TradingView, Inc\./)).toBeTruthy();
    expect(about.getByText(/Licensed under Apache-2\.0/)).toBeTruthy();
    const tradingView = about.getByRole("link", { name: "https://www.tradingview.com/" });
    expect(tradingView.getAttribute("href")).toBe("https://www.tradingview.com/");
    expect(tradingView.getAttribute("rel")).toContain("noopener");
    expect(about.getByRole("link", { name: "THIRD-PARTY-NOTICES.txt" }).getAttribute("href")).toBe("/THIRD-PARTY-NOTICES.txt");
  });
});
