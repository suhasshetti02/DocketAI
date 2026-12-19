import { useCallback, useEffect, useState } from "react";
import { checkHealth } from "./api/client";
import CheckWorkspace from "./components/CheckWorkspace";
import DraftWorkspace from "./components/DraftWorkspace";
import Header from "./components/Header";

export default function App() {
  const [mode, setMode] = useState("check");
  const [health, setHealth] = useState({ status: "checking", latencyMs: null });

  const refreshHealth = useCallback(async () => {
    setHealth((prev) => ({ ...prev, status: "checking" }));
    const res = await checkHealth();
    setHealth({
      status: res.ok ? "online" : "offline",
      latencyMs: res.latencyMs ?? null,
    });
  }, []);

  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  const handleHealthHint = useCallback((isReachable) => {
    setHealth((prev) => ({
      ...prev,
      status: isReachable ? "online" : "offline",
    }));
  }, []);

  return (
    <div className="app-frame">
      <Header
        mode={mode}
        onModeChange={setMode}
        health={health}
        onRecheckHealth={refreshHealth}
      />

      <div className="workspace-container">
        {mode === "check" ? (
          <CheckWorkspace onHealthHint={handleHealthHint} />
        ) : (
          <DraftWorkspace onHealthHint={handleHealthHint} />
        )}
      </div>
    </div>
  );
}
