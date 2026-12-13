import { useEffect, useState } from "react";
import { Shell } from "./components/Shell";
import { Analysis } from "./pages/Analysis";
import { LiveMarket } from "./pages/LiveMarket";
import { Macro } from "./pages/Macro";
import { Overview } from "./pages/Overview";
import { Planned } from "./pages/Planned";
import { PAGES, type PageDef } from "./pages/registry";
import { Settings } from "./pages/Settings";
import { SystemLogs } from "./pages/SystemLogs";
import { ActivityProvider } from "./state/Activity";
import { LiveProvider } from "./state/Live";
import { TokenProvider } from "./state/Token";

const current = (): string => window.location.hash.replace(/^#/, "") || "/";

export function useHashRoute(): string {
  const [route, setRoute] = useState(current);
  useEffect(() => {
    const onChange = () => setRoute(current());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

function Page({ page }: { page: PageDef }) {
  switch (page.id) {
    case "overview":
      return <Overview />;
    case "market":
      return <LiveMarket />;
    case "analysis":
      return <Analysis />;
    case "macro":
      return <Macro />;
    case "logs":
      return <SystemLogs />;
    case "settings":
      return <Settings />;
    default:
      return <Planned page={page} />;
  }
}

export default function App() {
  const route = useHashRoute();
  const page = PAGES.find((p) => p.path === route) ?? (PAGES[0] as PageDef);
  return (
    <TokenProvider>
      <ActivityProvider>
        <LiveProvider>
          <Shell route={page.path}>
            <Page page={page} />
          </Shell>
        </LiveProvider>
      </ActivityProvider>
    </TokenProvider>
  );
}
