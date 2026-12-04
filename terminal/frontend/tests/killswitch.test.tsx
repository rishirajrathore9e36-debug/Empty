import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { boot, hello, push, socket, tile, typeInto, wsEvent } from "./app";
import { event, realSafety, realStatus } from "./fixtures";
import { healthyRoutes } from "./helpers";

const engagedSafety = {
  ...realSafety,
  mode: "analysis_only",
  kill_switch: { engaged: true, reason: "Engaged from the dashboard", since: "2026-12-03T15:10:00.000000Z", by: "dashboard" },
};

describe("The kill switch in the top bar", () => {
  it("engages with one click, needs no token and sends none, then shows that it is engaged", async () => {
    let engaged = false;
    const backend = boot(
      "/",
      healthyRoutes({
        "GET /api/safety": () => ({ body: engaged ? engagedSafety : realSafety }),
        "POST /api/safety/kill-switch/engage": () => {
          engaged = true;
          return { body: engagedSafety };
        },
      }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Engage kill switch" }));
    const link = await screen.findByRole("link", { name: "Kill switch engaged. Release in Settings" });
    expect(link.getAttribute("href")).toBe("#/settings");
    const post = backend.calls.find((c) => c.method === "POST");
    expect(post?.path).toBe("/api/safety/kill-switch/engage");
    expect(post?.body).toEqual({ reason: "Engaged from the dashboard" });
    expect(post?.headers["X-Admin-Token"]).toBeUndefined();
    expect(screen.queryByRole("button", { name: "Engage kill switch" })).toBeNull();
  });

  it("shows the backend's reason and keeps the button when engaging fails", async () => {
    boot("/", healthyRoutes({ "POST /api/safety/kill-switch/engage": () => ({ status: 503, body: { detail: "The database is not available." } }) }));
    fireEvent.click(await screen.findByRole("button", { name: "Engage kill switch" }));
    expect((await screen.findByRole("alert")).textContent).toBe("The database is not available.");
    expect(screen.getByRole("button", { name: "Engage kill switch" })).toBeTruthy();
  });

  it("is available even when the rest of the backend cannot be reached", async () => {
    boot("/", healthyRoutes({ "GET /api/safety": () => ({ status: 503, body: { detail: "The database is not available." } }) }));
    expect(await screen.findByText("Mode: unknown")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Engage kill switch" })).toBeTruthy();
  });

  it("is re-read at once when a safety event arrives, without waiting for the next poll", async () => {
    let engaged = false;
    boot("/", healthyRoutes({ "GET /api/safety": () => ({ body: engaged ? engagedSafety : realSafety }) }));
    await screen.findByRole("button", { name: "Engage kill switch" });
    await socket();
    push(hello());
    engaged = true;
    push(wsEvent(event(5, "safety.kill_switch.engaged", "Kill switch engaged by another client", "critical")));
    expect(await screen.findByRole("link", { name: "Kill switch engaged. Release in Settings" })).toBeTruthy();
  });

  it("re-reads the broker connection at once when a market data event arrives", async () => {
    let offset = 7200;
    boot(
      "/",
      healthyRoutes({ "GET /api/market/status": () => ({ body: { ...realStatus, server_time: { ...realStatus.server_time, offset_seconds: offset } } }) }),
    );
    await tile("Market data").findByText("Broker clock UTC+02:00, measured from live ticks.");
    await socket();
    push(hello());
    offset = 10800;
    push(wsEvent(event(5, "marketdata.server_offset_changed", "The broker clock changed", "warning")));
    expect(await tile("Market data").findByText("Broker clock UTC+03:00, measured from live ticks.")).toBeTruthy();
  });
});

describe("Releasing the kill switch in Settings", () => {
  const engagedRoutes = (onRelease: () => void = () => undefined) => {
    let engaged = true;
    return healthyRoutes({
      "GET /api/safety": () => ({ body: engaged ? engagedSafety : realSafety }),
      "POST /api/safety/kill-switch/release": () => {
        engaged = false;
        onRelease();
        return { body: realSafety };
      },
    });
  };

  it("shows who engaged it, why and since when", async () => {
    boot("/settings", engagedRoutes());
    const killSwitch = tile("Kill switch");
    expect(await killSwitch.findByText("Engaged")).toBeTruthy();
    expect(killSwitch.getByText(/Engaged from the dashboard, by dashboard, since \d{2}:\d{2}:\d{2}\./)).toBeTruthy();
  });

  it("needs the token and a reason before the release button works", async () => {
    boot("/settings", engagedRoutes());
    const release = async () => (await screen.findByRole("button", { name: "Release kill switch" })) as HTMLButtonElement;
    expect((await release()).disabled).toBe(true);
    expect(screen.getByText("Releasing needs the admin token above.")).toBeTruthy();
    typeInto("Token", "tok");
    expect((await release()).disabled).toBe(true);
    typeInto("Reason for releasing", "   ");
    expect((await release()).disabled).toBe(true);
    typeInto("Reason for releasing", "Checked the feed, all clear");
    expect((await release()).disabled).toBe(false);
  });

  it("releases with the token in a header and the reason in the body, then shows it released", async () => {
    const backend = boot("/settings", engagedRoutes());
    await screen.findByRole("button", { name: "Release kill switch" });
    typeInto("Token", "s3cret-token");
    typeInto("Reason for releasing", "  Checked the feed, all clear  ");
    fireEvent.click(screen.getByRole("button", { name: "Release kill switch" }));
    expect(await screen.findByText("Kill switch released. The mode was reset to the server's default.")).toBeTruthy();
    const post = backend.calls.find((c) => c.method === "POST");
    expect(post?.path).toBe("/api/safety/kill-switch/release");
    expect(post?.body).toEqual({ reason: "Checked the feed, all clear" });
    expect(post?.headers["X-Admin-Token"]).toBe("s3cret-token");
    await waitFor(() => expect(tile("Kill switch").queryByText("Released")).not.toBeNull());
  });

  it("shows the backend's refusal and leaves the switch engaged when the token is wrong", async () => {
    boot(
      "/settings",
      healthyRoutes({
        "GET /api/safety": () => ({ body: engagedSafety }),
        "POST /api/safety/kill-switch/release": () => ({ status: 401, body: { detail: "invalid or missing X-Admin-Token" } }),
      }),
    );
    await screen.findByRole("button", { name: "Release kill switch" });
    typeInto("Token", "wrong");
    typeInto("Reason for releasing", "trying");
    fireEvent.click(screen.getByRole("button", { name: "Release kill switch" }));
    expect((await screen.findByRole("alert")).textContent).toBe("invalid or missing X-Admin-Token");
    expect(tile("Kill switch").getByText("Engaged")).toBeTruthy();
  });

  it("says that engaging needs no token while it is released", async () => {
    boot("/settings");
    const killSwitch = tile("Kill switch");
    expect(await killSwitch.findByText("Released")).toBeTruthy();
    expect(killSwitch.getByText(/Engaging needs no token and stops new orders at once\./)).toBeTruthy();
  });
});
