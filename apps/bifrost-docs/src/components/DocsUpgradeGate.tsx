import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { CircleAlert, Loader2, RefreshCw, Wrench } from "lucide-react";
import { useWorkflowMutation } from "@/lib/data";
import { BfAlert } from "./bifrost/BfAlert";
import { BfButton } from "./bifrost/BfButton";

const STATUS_REF = "functions/upgrade.py::docs_upgrade_status";
const RUN_REF = "functions/upgrade.py::docs_run_upgrade";
const POLL_MS = 2_000;

type UpgradeState = "required" | "running" | "failed" | "complete";
type UpgradeStatus = {
  state: UpgradeState;
  can_run: boolean;
  phase: string;
  processed: number;
  total: number;
  message?: string;
};

const initialStatus: UpgradeStatus = { state: "required", can_run: false, phase: "", processed: 0, total: 0 };

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function progressLabel(status: UpgradeStatus) {
  if (!status.total) return "Preparing the upgrade…";
  return `${Math.min(100, Math.round((status.processed / status.total) * 100))}% complete`;
}

/**
 * A mandatory application gate while the Docs data model is upgraded. The app
 * subtree is intentionally not mounted until the backend confirms completion.
 */
export function DocsUpgradeGate({ children }: { children: ReactNode }) {
  const statusWorkflow = useWorkflowMutation<UpgradeStatus>(STATUS_REF);
  const runWorkflow = useWorkflowMutation<UpgradeStatus>(RUN_REF);
  const [status, setStatus] = useState<UpgradeStatus>(initialStatus);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const active = useRef(true);
  const checkStatus = useRef(statusWorkflow.mutate);
  useEffect(() => { checkStatus.current = statusWorkflow.mutate; }, [statusWorkflow.mutate]);
  const complete = useRef(false);
  const refreshInFlight = useRef(false);
  const refresh = useCallback(async () => {
    if (complete.current || refreshInFlight.current) return;
    refreshInFlight.current = true;
    try {
      const next = await checkStatus.current({});
      if (active.current && next) {
        complete.current = next.state === "complete";
        setStatus(next);
        setError("");
      }
    } catch (failure) {
      if (active.current && !complete.current) setError(errorText(failure));
    } finally {
      if (active.current) setLoading(false);
      refreshInFlight.current = false;
    }
  }, []);

  useEffect(() => {
    active.current = true;
    void refresh();
    return () => { active.current = false; };
  }, [refresh]);

  useEffect(() => {
    if (loading || status.state === "complete" || (status.state !== "running" && status.can_run)) return;
    const interval = window.setInterval(() => { void refresh(); }, POLL_MS);
    return () => window.clearInterval(interval);
  }, [refresh, loading, status.state, status.can_run]);

  function run() {
    setError("");
    // The server performs the asset migration asynchronously and can keep this
    // call open for a long time. Enter the running state first so polling begins
    // immediately instead of waiting for the launch request to return.
    setStatus((current) => ({ ...current, state: "running" }));
    void runWorkflow.mutate({}).then(() => void refresh()).catch((failure) => {
      if (active.current && !complete.current) { setError(errorText(failure)); void refresh(); }
    });
  }

  if (!loading && !error && status.state === "complete") return <>{children}</>;

  const waiting = !status.can_run;
  const failed = status.state === "failed";
  const title = loading ? "Preparing Bifrost Docs" : status.state === "running" ? "Upgrading configurations and custom assets" : failed ? "Bifrost Docs upgrade needs attention" : "Bifrost Docs upgrade required";
  const detail = loading
    ? "Checking the documentation data model before opening the application."
    : waiting
      ? "A provider administrator needs to finish the upgrade. Docs will open automatically when it’s ready."
      : status.state === "running"
        ? "You can refresh this page while configurations and custom assets are upgraded."
      : failed
        ? (status.message || "The configurations and custom assets upgrade did not finish. Retry it before opening Bifrost Docs.")
        : (status.message || "Configurations and custom assets need a one-time data upgrade before Bifrost Docs can open.");

  return <div className="fixed inset-0 z-[100] grid place-items-center bg-[color-mix(in_srgb,var(--background)_88%,#101419)] p-5" role="presentation">
    <section role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-lg rounded-[var(--bf-radius-surface)] border border-[var(--bf-line)] bg-[var(--card)] p-6 shadow-2xl">
      <div className="flex items-start gap-4">
        <span className="grid size-11 shrink-0 place-items-center rounded-full bg-[var(--bf-primary-soft)] text-[var(--bf-primary)]">
          {failed ? <CircleAlert size={22} aria-hidden="true" /> : <Wrench size={22} aria-hidden="true" />}
        </span>
        <div className="min-w-0"><h1 className="text-xl font-semibold tracking-tight">{title}</h1><p className="mt-2 text-sm leading-6 text-muted-foreground">{detail}</p></div>
      </div>
      {!loading && status.state === "running" && <div className="mt-6" aria-live="polite">
        <div className="mb-2 flex justify-between gap-3 text-sm"><span className="font-medium">{status.phase || "Upgrading"}</span><span className="text-muted-foreground">{progressLabel(status)}</span></div>
        <div role="progressbar" aria-label={status.phase || "Upgrading"} aria-valuenow={status.total ? Math.round(100 * status.processed / status.total) : undefined} className="h-2 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary transition-[width] duration-500" style={{ width: `${status.total ? Math.min(100, Math.round((status.processed / status.total) * 100)) : 12}%` }} /></div>
      </div>}
      {error && <div className="mt-5"><BfAlert tone="danger" title="Upgrade status is unavailable">{error}</BfAlert></div>}
      <div className="mt-6 flex flex-wrap justify-end gap-2">
        {(error || failed) && <BfButton variant="secondary" onClick={() => void refresh()} icon={<RefreshCw size={15} />}>Check again</BfButton>}
        {!loading && !waiting && status.state !== "running" && <BfButton disabled={runWorkflow.loading} onClick={run} icon={runWorkflow.loading ? <Loader2 className="spin" size={15} /> : <Wrench size={15} />}>{failed ? "Retry upgrade" : "Upgrade now"}</BfButton>}
        {!loading && waiting && <span className="inline-flex items-center gap-2 px-2 py-2 text-sm text-muted-foreground"><Loader2 className="spin" size={15} />Waiting for the upgrade</span>}
      </div>
    </section>
  </div>;
}
