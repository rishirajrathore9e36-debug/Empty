import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { boot, hello, push, socket, typeInto, wsEvent } from "./app";
import { event } from "./fixtures";
import { healthyRoutes, storedEvents } from "./helpers";

const list = () => screen.getByRole("list", { name: "Events" });
const rows = () => within(list()).getAllByRole("button");
const messages = () => rows().map((r) => r.textContent ?? "");
const open = async () => screen.findByRole("list", { name: "Events" });

describe("System logs", () => {
  it("lists every stored event, newest first, and counts them", async () => {
    boot("/logs");
    await open();
    expect(messages()).toEqual([
      expect.stringContaining("MT5 bridge disconnected"),
      expect.stringContaining("Mode changed to paper"),
      expect.stringContaining("Broker clock offset measured"),
      expect.stringContaining("Backend started"),
    ]);
    expect(screen.getByText(/Showing 4 of 4 matching events\./)).toBeTruthy();
  });

  it("shows each event's level and type next to its message", async () => {
    boot("/logs");
    await open();
    const failed = messages()[0] ?? "";
    expect(failed).toContain("error");
    expect(failed).toContain("marketdata.disconnected");
  });

  it("filters by kind of event", async () => {
    boot("/logs");
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Safety" }));
    expect(screen.getByRole("button", { name: "Safety" }).getAttribute("aria-pressed")).toBe("true");
    expect(messages()).toHaveLength(1);
    expect(messages()[0]).toContain("Mode changed to paper");
    expect(screen.getByText(/Showing 1 of 1 matching events\./)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Market data" }));
    expect(messages()).toHaveLength(2);
    expect(messages()[0]).toContain("MT5 bridge disconnected");
    expect(messages()[1]).toContain("Broker clock offset measured");
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    expect(messages()).toHaveLength(4);
  });

  it("lists the kinds of event that do not exist yet as disabled, with the stage that will produce them", async () => {
    boot("/logs");
    await open();
    for (const [label, stage] of [["Agent", 7], ["Risk", 9], ["Execution", 10]] as const) {
      const kind = screen.getByRole("button", { name: `${label}, Stage ${stage}` }) as HTMLButtonElement;
      expect(kind.disabled).toBe(true);
      expect(kind.title).toContain(`Stage ${stage}`);
    }
  });

  it("filters by level and by text, and says when nothing matches", async () => {
    boot("/logs");
    await open();
    fireEvent.change(screen.getByLabelText("Level"), { target: { value: "warning" } });
    expect(messages()).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Level"), { target: { value: "error" } });
    expect(messages()).toHaveLength(1);
    fireEvent.change(screen.getByLabelText("Level"), { target: { value: "debug" } });
    typeInto("Search", "OFFSET");
    expect(messages()).toHaveLength(1);
    expect(messages()[0]).toContain("Broker clock offset measured");
    typeInto("Search", "no such event");
    expect(screen.getByText("No events match these filters.")).toBeTruthy();
    expect(screen.getByText(/Showing 0 of 0 matching events\./)).toBeTruthy();
  });

  it("opens an event to show its full record and closes it again", async () => {
    boot("/logs");
    await open();
    const row = within(list()).getByRole("button", { name: /Mode changed to paper/ });
    expect(row.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(row);
    expect(row.getAttribute("aria-expanded")).toBe("true");
    const record = JSON.parse(document.querySelector("pre")?.textContent ?? "null");
    expect(record).toEqual({ seq: 3, ts: storedEvents[2]?.ts, source: "safety", type: "safety.mode.changed", level: "warning", data: { n: 3 } });
    fireEvent.click(row);
    expect(document.querySelector("pre")).toBeNull();
  });
});

describe("System logs: the live stream", () => {
  it("starts the stream where the history ended, and adds an event the moment the backend sends it", async () => {
    boot("/logs");
    await open();
    const ws = await socket();
    expect(new URL(ws.url).pathname).toBe("/ws/activity");
    expect(new URL(ws.url).search).toBe("?since=4");
    expect(screen.getAllByText("Activity stream: connecting")).toHaveLength(2);
    push(hello());
    expect(await screen.findAllByText("Activity stream: live")).toHaveLength(2);
    push(wsEvent(event(5, "marketdata.tick_stale", "The tick went stale", "warning")));
    expect(await screen.findByText("The tick went stale")).toBeTruthy();
    expect(messages()[0]).toContain("The tick went stale");
    expect(screen.getByText(/Showing 5 of 5 matching events\./)).toBeTruthy();
  });

  it("never lists an event twice when the stream repeats one the history already had", async () => {
    boot("/logs");
    await open();
    await socket();
    push(hello());
    push(wsEvent(event(4, "marketdata.disconnected", "MT5 bridge disconnected", "error")));
    push(wsEvent(event(3, "safety.mode.changed", "Mode changed to paper", "warning")));
    expect(messages()).toHaveLength(4);
  });

  it("says the stream is reconnecting when the link drops", async () => {
    boot("/logs");
    await open();
    const first = await socket();
    push(hello());
    push(wsEvent(event(5, "system.startup", "Backend started again")));
    first.drop();
    expect((await screen.findAllByText("Activity stream: reconnecting")).length).toBe(2);
  });

  it("holds the list still while paused and says how many events are waiting", async () => {
    boot("/logs");
    await open();
    await socket();
    push(hello());
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    push(wsEvent(event(5, "marketdata.tick_stale", "Held back", "warning")));
    const resume = await screen.findByRole("button", { name: "Resume (1 new)" });
    expect(screen.queryByText("Held back")).toBeNull();
    expect(messages()).toHaveLength(4);
    fireEvent.click(resume);
    expect(await screen.findByText("Held back")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
  });

  it("clears the list and reloads the history when the backend says the stream's position is no longer valid", async () => {
    let loads = 0;
    boot(
      "/logs",
      healthyRoutes({
        "GET /api/events": () => {
          loads += 1;
          return loads === 1
            ? { body: { events: storedEvents, last_seq: 4 } }
            : { body: { events: [event(10, "system.startup", "Backend restarted")], last_seq: 10 } };
        },
      }),
    );
    await open();
    await socket();
    push(hello(10, { cursor_reset: true }));
    expect(await screen.findByText("Backend restarted")).toBeTruthy();
    await waitFor(() => expect(messages()).toHaveLength(1));
    expect(screen.queryByText("Backend started")).toBeNull();
  });
});

describe("System logs: when the history cannot be read", () => {
  it("shows the backend's reason and no events, and does not open a stream", async () => {
    boot("/logs", healthyRoutes({ "GET /api/events": () => ({ status: 503, body: { detail: "The database is not available." } }) }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("The database is not available.");
    expect(screen.getByText("No events yet. They appear here the moment the backend records them.")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Events" })).toBeNull();
    expect(screen.getAllByText("Activity stream: connecting")).toHaveLength(2);
  });

  it("says there are no events yet when the log is empty, and starts from the beginning", async () => {
    boot("/logs", healthyRoutes({ "GET /api/events": () => ({ body: { events: [], last_seq: 0 } }) }));
    expect(await screen.findByText("No events yet. They appear here the moment the backend records them.")).toBeTruthy();
    const ws = await socket();
    expect(new URL(ws.url).search).toBe("?since=0");
  });
});
