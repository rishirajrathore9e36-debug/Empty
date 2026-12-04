// TEST HELPERS that start the whole dashboard (every provider, the router, the shell) against the
// pretend backend from helpers.tsx. Nothing under src/ imports this file.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import App from "../src/App";
import type { event } from "./fixtures";
import { FakeSocket, healthyRoutes, installBackend, type Route } from "./helpers";

/** Starts the dashboard at `path` against a pretend backend and returns the backend's call log. */
export function boot(path = "/", routes: Record<string, Route> = healthyRoutes()) {
  const backend = installBackend(routes);
  window.location.hash = path === "/" ? "" : `#${path}`;
  render(<App />);
  return backend;
}

/** Starts the dashboard when nothing answers at all: every request fails the way a closed port does. */
export function bootUnreachable(path = "/") {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("Failed to fetch");
  });
  FakeSocket.reset();
  vi.stubGlobal("WebSocket", FakeSocket);
  window.location.hash = path === "/" ? "" : `#${path}`;
  render(<App />);
}

/** The activity socket, once the dashboard has opened it (it does so after the first history reply). */
export async function socket(): Promise<FakeSocket> {
  await waitFor(() => {
    if (FakeSocket.instances.length === 0) throw new Error("the activity socket has not been opened yet");
  });
  return FakeSocket.last;
}

/** Server side: deliver one message to the dashboard's activity socket. */
export function push(message: unknown): void {
  act(() => FakeSocket.last.send(message));
}

export const hello = (lastSeq = 4, extra: Record<string, unknown> = {}) => ({
  kind: "hello",
  server_time: "2026-12-03T14:57:00Z",
  last_seq: lastSeq,
  resume_from: lastSeq,
  cursor_reset: false,
  ...extra,
});
export const wsEvent = (e: ReturnType<typeof event>) => ({ kind: "event", event: e });

/** Moves to another page the way a link does. */
export async function goto(path: string): Promise<void> {
  await act(async () => {
    window.location.hash = `#${path}`;
  });
}

/** Queries limited to one tile, found by its heading. */
export function tile(title: string) {
  const section = screen.getByRole("heading", { name: title }).closest("section");
  if (!section) throw new Error(`there is no tile called ${title}`);
  return within(section);
}

export function typeInto(label: string | RegExp, value: string): void {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

/** Opens Settings, types the admin token, and goes on to `path`. */
export async function enterToken(token: string, path: string): Promise<void> {
  await goto("/settings");
  await screen.findByRole("heading", { name: "Admin token" });
  typeInto("Token", token);
  await goto(path);
}
