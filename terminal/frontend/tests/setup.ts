import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Globals are off in this project, so React Testing Library does not clean up by itself.
afterEach(cleanup);

// The chart library needs a real canvas. Page tests use a marker instead (see chartStub.tsx).
vi.mock("../src/components/Chart", async () => ({ Chart: (await import("./chartStub")).ChartStub }));
