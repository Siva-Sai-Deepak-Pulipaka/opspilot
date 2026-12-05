import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  Play,
  RefreshCw,
  ShieldAlert,
  Trash2,
  Zap,
} from "lucide-react";
import {
  clearSemanticCache,
  fetchHealth,
  fetchIncidentDetail,
  fetchIncidents,
  streamAlertTriage,
} from "./lib/api";
import type {
  AlertPayload,
  HealthStatus,
  IncidentDetailResponse,
  IncidentSummary,
  StreamStepEvent,
} from "./types/incident";

const PRESET_ALERTS: Record<string, AlertPayload> = {
  oom: {
    alert_name: "PodCrashLoopBackOff",
    severity: "critical",
    service_name: "payment-worker",
    namespace: "default",
    summary:
      "payment-worker crashed with ExitCode 137 OOMKilled during settlement-db retry storm",
  },
  imagePull: {
    alert_name: "ImagePullBackOff",
    severity: "warning",
    service_name: "checkout-api",
    namespace: "default",
    summary: "Pod stuck waiting with ImagePullBackOff unauthorized registry credentials",
  },
};

function statusBadgeClass(status: string): string {
  switch (status) {
    case "AWAITING_APPROVAL":
      return "bg-amber-500/15 text-amber-300 border-amber-500/40";
    case "RESOLVED":
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/40";
    case "REJECTED":
      return "bg-rose-500/15 text-rose-300 border-rose-500/40";
    default:
      return "bg-sky-500/15 text-sky-300 border-sky-500/40";
  }
}

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<IncidentDetailResponse | null>(null);

  const [isStreaming, setIsStreaming] = useState(false);
  const [streamEvents, setStreamEvents] = useState<StreamStepEvent[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [cacheNotice, setCacheNotice] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    try {
      const [h, list] = await Promise.all([fetchHealth(), fetchIncidents()]);
      setHealth(h);
      setIncidents(list);
      setErrorMsg(null);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? `${err.message}. Is FastAPI running on http://localhost:8000?`
          : "Cannot connect to OpsPilot backend.",
      );
    }
  }, []);

  const loadIncident = useCallback(async (threadId: string) => {
    setSelectedThreadId(threadId);
    try {
      const detail = await fetchIncidentDetail(threadId);
      setSelectedDetail(detail);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load incident.");
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  async function handleSimulateAlert(presetKey: keyof typeof PRESET_ALERTS) {
    setIsStreaming(true);
    setStreamEvents([]);
    setErrorMsg(null);
    setCacheNotice(null);

    let activeThreadId: string | null = null;

    try {
      await streamAlertTriage(PRESET_ALERTS[presetKey], (eventName, data) => {
        const now = new Date().toLocaleTimeString();

        if (eventName === "incident_created") {
          activeThreadId = String(data.thread_id ?? "");
          setSelectedThreadId(activeThreadId);
          setStreamEvents((prev) => [
            ...prev,
            {
              id: crypto.randomUUID(),
              eventType: "incident_created",
              timestamp: now,
              detail: `Created thread ${activeThreadId} for ${data.alert_name} (${data.service_name})`,
            },
          ]);
        } else if (eventName === "node_update") {
          const auditEntries = Array.isArray(data.audit_entries) ? data.audit_entries : [];
          const latestAudit =
            auditEntries.length > 0
              ? String(auditEntries[auditEntries.length - 1])
              : `Completed node ${data.node}`;

          setStreamEvents((prev) => [
            ...prev,
            {
              id: crypto.randomUUID(),
              eventType: "node_update",
              node: String(data.node ?? "unknown"),
              timestamp: now,
              detail: latestAudit,
              cacheHit: typeof data.cache_hit === "boolean" ? data.cache_hit : undefined,
              logCompressionPct:
                typeof data.log_compression_pct === "number"
                  ? data.log_compression_pct
                  : undefined,
            },
          ]);
        } else if (eventName === "awaiting_approval") {
          setStreamEvents((prev) => [
            ...prev,
            {
              id: crypto.randomUUID(),
              eventType: "awaiting_approval",
              node: "human_approval_gate",
              timestamp: now,
              detail: "LangGraph paused via interrupt() — awaiting SRE Approve or Reject.",
            },
          ]);
        } else if (eventName === "error") {
          setStreamEvents((prev) => [
            ...prev,
            {
              id: crypto.randomUUID(),
              eventType: "error",
              timestamp: now,
              detail: String(data.detail ?? "Stream error"),
            },
          ]);
        }
      });

      await loadDashboard();
      if (activeThreadId) {
        await loadIncident(activeThreadId);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Streaming alert failed.");
    } finally {
      setIsStreaming(false);
    }
  }

  async function handleClearCache() {
    try {
      const res = await clearSemanticCache();
      setCacheNotice(`Cleared ${res.deleted_keys} Redis semantic cache entries.`);
      setTimeout(() => setCacheNotice(null), 4000);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not clear Redis cache.");
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Top Navbar */}
      <header className="border-b border-slate-800 bg-slate-900/80 px-6 py-4 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-lg bg-indigo-500/20 border border-indigo-500/40 text-indigo-300">
            <ShieldAlert className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight">OpsPilot Console</h1>
            <p className="text-xs text-slate-400">
              Autonomous AI Incident Triage &amp; Human-Gated Remediation
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border ${
              health?.postgres_pgvector
                ? "bg-emerald-500/10 text-emerald-300 border-emerald-500/30"
                : "bg-rose-500/10 text-rose-300 border-rose-500/30"
            }`}
          >
            <Database className="w-3.5 h-3.5" />
            Postgres + pgvector
          </span>
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border ${
              health?.redis_connected
                ? "bg-emerald-500/10 text-emerald-300 border-emerald-500/30"
                : "bg-rose-500/10 text-rose-300 border-rose-500/30"
            }`}
          >
            <Zap className="w-3.5 h-3.5" />
            Redis Cache
          </span>
          <button
            onClick={handleClearCache}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5" />
            Clear Cache
          </button>
          <button
            onClick={loadDashboard}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </header>

      {errorMsg && (
        <div className="mx-6 mt-4 px-4 py-3 rounded-lg bg-rose-500/15 border border-rose-500/40 text-rose-200 text-sm">
          {errorMsg}
        </div>
      )}
      {cacheNotice && (
        <div className="mx-6 mt-4 px-4 py-2 rounded-lg bg-indigo-500/15 border border-indigo-500/40 text-indigo-200 text-sm">
          {cacheNotice}
        </div>
      )}

      {/* Main Two-Column Layout */}
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-6 p-6">
        {/* Left Sidebar: Incident Registry */}
        <aside className="lg:col-span-4 bg-slate-900/60 border border-slate-800 rounded-xl p-4 flex flex-col max-h-[82vh]">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-slate-200 uppercase tracking-wider">
              Incidents ({incidents.length})
            </h2>
          </div>

          <div className="space-y-2 overflow-y-auto pr-1 flex-1">
            {incidents.length === 0 ? (
              <p className="text-sm text-slate-500 py-8 text-center">
                No incidents yet. Trigger a simulated alert on the right.
              </p>
            ) : (
              incidents.map((inc) => (
                <button
                  key={inc.thread_id}
                  onClick={() => loadIncident(inc.thread_id)}
                  className={`w-full text-left p-3 rounded-lg border transition cursor-pointer ${
                    selectedThreadId === inc.thread_id
                      ? "bg-indigo-500/15 border-indigo-500/60"
                      : "bg-slate-950/60 border-slate-800 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className="font-medium text-sm text-slate-100 truncate">
                      {inc.alert_name}
                    </span>
                    <span
                      className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border shrink-0 ${statusBadgeClass(
                        inc.status,
                      )}`}
                    >
                      {inc.status}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>
                      {inc.service_name} · {inc.namespace}
                    </span>
                    <span className="font-mono text-[11px] text-slate-500">{inc.thread_id}</span>
                  </div>
                </button>
              ))
            )}
          </div>
        </aside>

        {/* Right Panel: Live Streamer & Incident Details */}
        <main className="lg:col-span-8 space-y-6">
          {/* Alert Trigger Bar */}
          <section className="bg-slate-900/60 border border-slate-800 rounded-xl p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
                  <Activity className="w-4 h-4 text-indigo-400" />
                  Simulate Production Alert (Live SSE)
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Streams each LangGraph node from FastAPI in real time until the HITL approval gate.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  disabled={isStreaming}
                  onClick={() => handleSimulateAlert("oom")}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white cursor-pointer"
                >
                  <Play className="w-4 h-4" />
                  {isStreaming ? "Streaming..." : "Fire OOMKilled Alert"}
                </button>
                <button
                  disabled={isStreaming}
                  onClick={() => handleSimulateAlert("imagePull")}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-50 border border-slate-700 text-sm font-medium text-slate-100 cursor-pointer"
                >
                  <AlertTriangle className="w-4 h-4 text-amber-400" />
                  Fire ImagePull Alert
                </button>
              </div>
            </div>

            {/* Live SSE Node Timeline */}
            {streamEvents.length > 0 && (
              <div className="mt-4 pt-4 border-t border-slate-800 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Live LangGraph Execution Stream
                </p>
                <div className="space-y-1.5 font-mono text-xs">
                  {streamEvents.map((ev) => (
                    <div
                      key={ev.id}
                      className={`p-2.5 rounded-lg border flex items-start gap-2.5 ${
                        ev.eventType === "awaiting_approval"
                          ? "bg-amber-500/10 border-amber-500/40 text-amber-200"
                          : ev.eventType === "error"
                            ? "bg-rose-500/10 border-rose-500/40 text-rose-200"
                            : "bg-slate-950/70 border-slate-800 text-slate-300"
                      }`}
                    >
                      <Cpu className="w-3.5 h-3.5 mt-0.5 shrink-0 text-indigo-400" />
                      <div className="flex-1">
                        <div className="flex items-center gap-2 mb-0.5">
                          <span className="text-indigo-300 font-semibold">
                            {ev.node ?? ev.eventType}
                          </span>
                          <span className="text-slate-500">{ev.timestamp}</span>
                          {ev.cacheHit && (
                            <span className="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 text-[10px]">
                              CACHE HIT
                            </span>
                          )}
                          {typeof ev.logCompressionPct === "number" && (
                            <span className="px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 text-[10px]">
                              {ev.logCompressionPct}% LOGS SAVED
                            </span>
                          )}
                        </div>
                        <p className="text-slate-300 break-words">{ev.detail}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>

          {/* Selected Incident Diagnosis Summary */}
          <section className="bg-slate-900/60 border border-slate-800 rounded-xl p-5">
            {!selectedDetail ? (
              <div className="py-12 text-center text-slate-500 text-sm">
                Select an incident from the left sidebar or fire a new alert above to inspect its
                checkpointed LangGraph state.
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
                  <div>
                    <h3 className="text-base font-semibold text-slate-100">
                      {selectedDetail.incident.alert_name}
                    </h3>
                    <p className="text-xs text-slate-400 font-mono">
                      {selectedDetail.incident.thread_id} · checkpoint:{" "}
                      {selectedDetail.checkpoint_id?.slice(0, 12) ?? "none"}
                    </p>
                  </div>
                  <span
                    className={`text-xs font-semibold px-3 py-1 rounded-full border ${statusBadgeClass(
                      selectedDetail.incident.status,
                    )}`}
                  >
                    {selectedDetail.incident.status}
                  </span>
                </div>

                {/* RCA & Proposed Action */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="p-4 rounded-lg bg-slate-950/70 border border-slate-800">
                    <p className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                      Root Cause Analysis
                    </p>
                    <p className="text-sm text-slate-200 leading-relaxed">
                      {selectedDetail.graph_state.rca_summary ?? "Diagnosis pending..."}
                    </p>
                  </div>

                  <div className="p-4 rounded-lg bg-slate-950/70 border border-slate-800">
                    <p className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                      Proposed Action ({selectedDetail.graph_state.action_type ?? "pending"})
                    </p>
                    <code className="block text-xs text-emerald-300 bg-slate-900 p-2.5 rounded border border-slate-800 break-all">
                      {selectedDetail.graph_state.proposed_action ?? "None yet"}
                    </code>
                    {selectedDetail.awaiting_approval && (
                      <p className="mt-2.5 text-xs text-amber-300 flex items-center gap-1.5">
                        <Clock className="w-3.5 h-3.5" />
                        Paused at human_approval_gate (Day 8 adds Approve / Reject buttons here)
                      </p>
                    )}
                    {selectedDetail.graph_state.execution_result && (
                      <p className="mt-2.5 text-xs text-emerald-300 flex items-center gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        {selectedDetail.graph_state.execution_result}
                      </p>
                    )}
                  </div>
                </div>

                {/* Checkpointed Audit Trail */}
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
                    PostgreSQL Checkpointed Audit Trail
                  </p>
                  <ul className="space-y-1.5 text-xs font-mono text-slate-300 bg-slate-950/70 border border-slate-800 rounded-lg p-3 max-h-52 overflow-y-auto">
                    {(selectedDetail.graph_state.audit_trail ?? []).map((entry, idx) => (
                      <li key={idx} className="leading-relaxed">
                        {entry}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
          </section>
        </main>
      </div>
    </div>
  );
}