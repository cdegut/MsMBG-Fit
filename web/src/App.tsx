import { ErrorMessage, JobBar, LoadingScreen, LogPanel } from "./components/Shell";
import { useStore, type TabName } from "./state/store";
import { FindingTab } from "./tabs/FindingTab";
import { FittingTab } from "./tabs/FittingTab";
import { HomeTab } from "./tabs/HomeTab";
import { MatchingTab } from "./tabs/MatchingTab";

const TABS: { name: TabName; label: string; needsData: boolean }[] = [
  { name: "home", label: "Home", needsData: false },
  { name: "finding", label: "Peak Finding", needsData: true },
  { name: "fitting", label: "Fitting and deconvolution", needsData: true },
  { name: "matching", label: "Matching", needsData: true },
];

export function App() {
  const ready = useStore((store) => store.boot.status === "ready");
  const tab = useStore((store) => store.tab);
  const state = useStore((store) => store.state);
  const set = useStore((store) => store.set);
  const hasData = state?.has_data ?? false;
  const shown = hasData ? tab : "home";

  return (
    <>
      <LoadingScreen />
      {ready && (
        <div className="app">
          <header>
            <h1>Multi Bi Gaussian Fit</h1>
            <span className="dataset-name">{hasData ? state?.file_name || "Unnamed data" : ""}</span>
            <nav role="tablist">
              {TABS.map(({ name, label, needsData }) => (
                <button
                  key={name}
                  role="tab"
                  aria-selected={shown === name}
                  disabled={needsData && !hasData}
                  onClick={() => set({ tab: name })}
                >
                  {label}
                </button>
              ))}
            </nav>
          </header>
          <ErrorMessage />
          <JobBar />
          <main>
            {shown === "home" && <HomeTab />}
            {shown === "finding" && <FindingTab />}
            {shown === "fitting" && <FittingTab />}
            {shown === "matching" && <MatchingTab />}
          </main>
          <LogPanel />
        </div>
      )}
    </>
  );
}
