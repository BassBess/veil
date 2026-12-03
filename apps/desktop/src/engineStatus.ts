export type StatusReply<T> = { state: "ready"; snapshot: T } | { state: "busy" };
type Operation = "detection" | "model_operation";
export type StatusSnapshot<T> = {
  phase: "loading" | "ready" | "stale" | "waiting" | "error" | Operation;
  snapshot: T | null;
  error?: string;
};

export function createEngineStatus<T>(
  read: () => Promise<StatusReply<T>>,
  pause = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms)),
) {
  let state: StatusSnapshot<T> = { phase: "loading", snapshot: null };
  let generation = 0;
  let flight: { generation: number; done: Promise<void> } | undefined;
  const listeners = new Set<() => void>();

  function publish(next: StatusSnapshot<T>) {
    state = next;
    listeners.forEach(listener => listener());
  }

  function invalidate(phase: Operation | "stale" = "stale") {
    generation++;
    publish({ phase, snapshot: state.snapshot });
  }

  function refresh(): Promise<void> {
    const requested = generation;
    if (flight) {
      if (flight.generation === requested) return flight.done;
      return flight.done.then(() => {
        if (requested === generation) return refresh();
      });
    }

    const done = Promise.resolve().then(async () => {
      if (requested !== generation) return;
      publish({ phase: state.snapshot ? "waiting" : "loading", snapshot: state.snapshot });
      try {
        for (const delay of [0, 100, 250, 500, 1000]) {
          if (delay) await pause(delay);
          if (requested !== generation) return;
          const reply = await read();
          if (requested !== generation) return;
          if (reply.state === "ready") {
            publish({ phase: "ready", snapshot: reply.snapshot });
            return;
          }
          publish({ phase: "waiting", snapshot: state.snapshot });
        }
        publish({ phase: "stale", snapshot: state.snapshot });
      } catch (error) {
        if (requested === generation) {
          publish({ phase: "error", snapshot: state.snapshot, error: String(error) });
        }
      }
    }).finally(() => { flight = undefined; });
    flight = { generation: requested, done };
    return done;
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    invalidate,
    refresh,
  };
}
