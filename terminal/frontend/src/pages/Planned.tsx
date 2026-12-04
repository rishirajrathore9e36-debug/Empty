import { Unavailable } from "../components/parts";
import type { PageDef } from "./registry";

/** A page whose backend is not built yet. It says so and lists what it will show. It shows nothing else. */
export function Planned({ page }: { page: PageDef }) {
  return (
    <div className="max-w-3xl p-6">
      <h1 className="text-[18px] font-semibold">{page.label}</h1>
      <div className="mt-4">
        <Unavailable stage={page.stage} needs={page.needs} />
      </div>
      <h2 className="mt-6 text-[13px] font-semibold">What this page will show</h2>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-mute">
        {page.willShow.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <p className="mt-6 text-mute">
        Nothing on this page is sample data. It fills from real backend data once the backend for it exists.
      </p>
    </div>
  );
}
