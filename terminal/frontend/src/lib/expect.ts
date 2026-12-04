// Tiny runtime checks for data that crosses the network. A reply that does not have the expected
// shape is reported as an error. It is never rendered with a default value in place of the real one.

export class ContractError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ContractError";
  }
}

export type Rec = Record<string, unknown>;
export type Parser<T> = (value: unknown, at: string) => T;

export const rec: Parser<Rec> = (v, at) => {
  if (typeof v !== "object" || v === null || Array.isArray(v)) throw new ContractError(`${at}: expected an object`);
  return v as Rec;
};

export const str: Parser<string> = (v, at) => {
  if (typeof v !== "string") throw new ContractError(`${at}: expected text`);
  return v;
};

export const num: Parser<number> = (v, at) => {
  if (typeof v !== "number" || !Number.isFinite(v)) throw new ContractError(`${at}: expected a number`);
  return v;
};

export const int: Parser<number> = (v, at) => {
  const n = num(v, at);
  if (!Number.isInteger(n)) throw new ContractError(`${at}: expected a whole number`);
  return n;
};

export const bool: Parser<boolean> = (v, at) => {
  if (typeof v !== "boolean") throw new ContractError(`${at}: expected true or false`);
  return v;
};

export const list =
  <T>(item: Parser<T>): Parser<T[]> =>
  (v, at) => {
    if (!Array.isArray(v)) throw new ContractError(`${at}: expected a list`);
    return v.map((x, i) => item(x, `${at}[${i}]`));
  };

export const nullable =
  <T>(p: Parser<T>): Parser<T | null> =>
  (v, at) =>
    v === null || v === undefined ? null : p(v, at);

export const oneOf =
  <T extends string>(allowed: readonly T[]): Parser<T> =>
  (v, at) => {
    const s = str(v, at);
    if (!(allowed as readonly string[]).includes(s)) throw new ContractError(`${at}: unexpected value "${s}"`);
    return s as T;
  };

/** Reads `key` from `o` and checks it with `p`. */
export const get = <T>(o: Rec, key: string, p: Parser<T>, at: string): T => p(o[key], `${at}.${key}`);
