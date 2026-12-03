import { useEffect, useSyncExternalStore } from "react";
import { invoke } from "@tauri-apps/api/core";
import { createEngineStatus, type StatusReply } from "./engineStatus";
import type { EngineStatus } from "./EnginePanel";

export const engineStatus = createEngineStatus(() => invoke<StatusReply<EngineStatus>>("engine_status"));

export function useEngineStatus() {
  const status = useSyncExternalStore(engineStatus.subscribe, engineStatus.getSnapshot);
  useEffect(() => {
    if (engineStatus.getSnapshot().phase === "loading") void engineStatus.refresh();
  }, []);
  return status;
}

export const engineStatusText = {
  loading: "Checking the local engine…",
  waiting: "Engine status is being refreshed. Any displayed settings are from the last check.",
  stale: "Engine status is out of date.",
  detection: "Detection is running.",
  model_operation: "A model or profile operation is running.",
  error: "",
  ready: "",
};
