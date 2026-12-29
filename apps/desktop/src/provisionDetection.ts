export type Download = {
  id: string;
  source?: string | null;
  model_id?: string | null;
  status: "running" | "paused" | "pausing" | "interrupted" | "cancelling" | "cancelled" | "finished" | "failed";
  error?: string | null;
  progress?: { received: number; total: number | null };
};

type RequiredModel = { source: string; installed_id?: string | null };
export type DetectionDownload = { size: number } & ({ source: string } | { modelId: string });

export const pendingDownload = (job: Download | null): job is Download =>
  !!job && job.status !== "finished" && job.status !== "cancelled" && job.status !== "failed";
export const activeDownload = (job: Download) => ["running", "pausing", "cancelling"].includes(job.status);
export const resumableDownload = (job: Download) => job.status === "paused" || job.status === "interrupted";

export function isStandardDownload(job: Download, required: RequiredModel[]) {
  return required.some(entry => job.source === entry.source || !!job.model_id && job.model_id === entry.installed_id);
}

export function matchesDownload(job: Download, task: DetectionDownload) {
  return "modelId" in task ? job.model_id === task.modelId : job.source === task.source;
}

export async function provisionDetection(plan: DetectionDownload[], {
  command, wait, stopped, update, activation = "profile_activate_recommended",
}: {
  command: <T>(name: string, args?: Record<string, unknown>) => Promise<T>;
  wait: () => Promise<void>;
  stopped: () => boolean;
  update: (job: Download, total: number, completed: number) => void;
  activation?: "profile_activate_recommended" | "profile_activate_advanced";
}) {
  async function poll() {
    for (let attempt = 0; ; attempt++) {
      try { return await command<Download | null>("model_download_status"); }
      catch (error) {
        if (attempt >= 2) throw error;
        await wait();
      }
    }
  }
  let ticket = await poll();
  const queue = [...plan];
  const saved = pendingDownload(ticket) ? ticket : null;
  const savedTask = saved ? queue.findIndex(task => matchesDownload(saved, task)) : -1;
  if (pendingDownload(ticket) && savedTask < 0) return "blocked";
  if (savedTask > 0) queue.unshift(...queue.splice(savedTask, 1));
  const total = queue.reduce((sum, item) => sum + item.size, 0);
  let completed = 0;
  for (const task of queue) {
    if (stopped()) return "cancelled";
    let job: Download;
    if (pendingDownload(ticket)) {
      job = resumableDownload(ticket)
        ? await command<Download>("resume_model_download", { id: ticket.id }) : ticket;
    } else {
      if ("modelId" in task) {
        await command("engine_configuration", { action: "prepare_standard_repair", id: task.modelId });
        if (stopped()) return "cancelled";
      }
      const target = "modelId" in task ? { modelId: task.modelId } : { source: task.source };
      job = await command<Download>("start_model_download", { ...target, authorized: true });
    }
    let stopRequested = false;
    while (true) {
      update(job, total, completed);
      if (!activeDownload(job)) break;
      if (!stopRequested && stopped() && job.status === "running") {
        stopRequested = true;
        await command("cancel_model_download", { id: job.id });
      }
      await wait();
      const next = await poll();
      if (!next || next.id !== job.id) throw new Error("Unexpected download status");
      job = next;
    }
    if (stopped() || job.status === "cancelled") return "cancelled";
    if (resumableDownload(job)) return job.status;
    if (job.status !== "finished") return "failed";
    completed += task.size;
    ticket = job;
  }
  if (stopped()) return "cancelled";
  await command("engine_configuration", { action: activation });
  return "ready";
}
