import { ContractError } from "../lib/expect";

/** A failed call, in words a person can act on. `status` 0 means the backend could not be reached. */
export class ApiError extends Error {
  readonly status: number;
  readonly state: string | null;
  readonly reasons: string[];

  constructor(status: number, message: string, state: string | null = null, reasons: string[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.state = state;
    this.reasons = reasons;
  }

  get unreachable(): boolean {
    return this.status === 0;
  }
}

export interface RequestOptions {
  body?: unknown;
  token?: string | null;
  signal?: AbortSignal;
}

function describe(status: number, payload: unknown): ApiError {
  if (typeof payload === "object" && payload !== null && !Array.isArray(payload)) {
    const p = payload as Record<string, unknown>;
    if (p.denied === true && Array.isArray(p.reasons)) {
      const reasons = p.reasons.map(String);
      return new ApiError(status, `Refused by the safety rules: ${reasons.join("; ")}`, "denied", reasons);
    }
    const state = typeof p.state === "string" ? p.state : null;
    if (typeof p.detail === "string") return new ApiError(status, p.detail, state);
    if (Array.isArray(p.detail)) return new ApiError(status, "The request was not valid.", state);
  }
  return new ApiError(status, `The backend answered with HTTP ${status}.`);
}

export async function request<T>(
  method: "GET" | "POST",
  path: string,
  parse: (value: unknown) => T,
  options: RequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.token) headers["X-Admin-Token"] = options.token;
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      cache: "no-store",
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(0, "Cannot reach the Gold Terminal backend. Check that it is running.");
  }
  let payload: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) throw describe(response.status, payload);
  try {
    return parse(payload);
  } catch (error) {
    if (error instanceof ContractError) throw new ApiError(response.status, `Unexpected reply from ${path}: ${error.message}`);
    throw error;
  }
}
