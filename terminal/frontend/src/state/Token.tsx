import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

interface TokenValue {
  token: string;
  setToken: (token: string) => void;
}

const Ctx = createContext<TokenValue>({ token: "", setToken: () => undefined });

/**
 * The admin token lives in this tab's memory only. It is not written to storage, so closing or
 * reloading the tab forgets it.
 */
export function TokenProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState("");
  const value = useMemo(() => ({ token, setToken }), [token]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useAdminToken = (): TokenValue => useContext(Ctx);
