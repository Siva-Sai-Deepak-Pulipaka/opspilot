import { useState } from "react";
import { BookOpen, FileText, Server, Terminal } from "lucide-react";
import type { IncidentDetailResponse } from "../types/incident";

type TabId = "audit" | "logs" | "runbooks" | "infra";

interface TelemetryInspectorProps {
  detail: IncidentDetailResponse;
}

export function TelemetryInspector({ detail }: TelemetryInspectorProps) {
  const [activeTab, setActiveTab] = useState<TabId>("audit");
  const state = detail.graph_state;

  const auditTrail = state.audit_trail ?? [];
  const logs = state.logs_retrieved ?? [];
  const runbooks = state.runbook_context ?? [];

  const tabs: { id: TabId; label: string; count?: number; icon: typeof FileText }[] = [
    { id: "audit", label: "Audit Trail", count: auditTrail.length, icon: FileText },
    { id: "logs", label: "Trimmed Logs", count: logs.length, icon: Terminal },
    { id: "runbooks", label: "RAG Runbooks", count: runbooks.length, icon: BookOpen },
    { id: "infra", label: "Cluster & AWS", icon: Server },
  ];

  return (
    <div className="space-y-3">
      {/* Tab Selector Bar */}
      <div className="flex flex-wrap gap-1.5 border-b border-slate-800 pb-2">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition cursor-pointer ${
                isActive
                  ? "bg-indigo-500/20 text-indigo-200 border border-indigo-500/40"
                  : "text-slate-400 hover:text-slate-200 hover:bg-slate-800/60 border border-transparent"
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {tab.label}
              {typeof tab.count === "number" && (
                <span className="ml-0.5 px-1.5 py-0.2 rounded-full bg-slate-900 text-[10px] text-slate-400">
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Tab Content Panel */}
      <div className="bg-slate-950/70 border border-slate-800 rounded-lg p-3.5 max-h-72 overflow-y-auto">
        {activeTab === "audit" && (
          <ul className="space-y-1.5 text-xs font-mono text-slate-300">
            {auditTrail.length === 0 ? (
              <li className="text-slate-500">No audit entries recorded yet.</li>
            ) : (
              auditTrail.map((entry, idx) => (
                <li key={idx} className="leading-relaxed">
                  {entry}
                </li>
              ))
            )}
          </ul>
        )}

        {activeTab === "logs" && (
          <div className="space-y-2">
            {typeof state.log_compression_pct === "number" && (
              <p className="text-[11px] text-sky-300 font-mono">
                Context Engineering Trimmer active: {state.log_compression_pct}% token reduction
              </p>
            )}
            {logs.length === 0 ? (
              <p className="text-xs text-slate-500">
                No raw logs fetched (either served from Redis Semantic Cache or pending diagnostics).
              </p>
            ) : (
              <pre className="text-xs font-mono text-slate-300 whitespace-pre-wrap leading-relaxed">
                {logs.join("\n")}
              </pre>
            )}
          </div>
        )}

        {activeTab === "runbooks" && (
          <div className="space-y-3">
            {runbooks.length === 0 ? (
              <p className="text-xs text-slate-500">
                No runbook chunks retrieved (served from Redis Semantic Cache or pending RAG).
              </p>
            ) : (
              runbooks.map((chunk, idx) => (
                <div
                  key={idx}
                  className="p-3 rounded-lg bg-slate-900/80 border border-slate-800 text-xs text-slate-300 whitespace-pre-wrap leading-relaxed"
                >
                  {chunk}
                </div>
              ))
            )}
          </div>
        )}

        {activeTab === "infra" && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs font-mono">
            <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
              <p className="text-slate-400 font-semibold uppercase mb-1.5">Kubernetes Pod Status</p>
              <pre className="text-slate-300 whitespace-pre-wrap overflow-x-auto">
                {state.pod_status
                  ? JSON.stringify(state.pod_status, null, 2)
                  : "Not fetched (cache hit or pending)."}
              </pre>
            </div>
            <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
              <p className="text-slate-400 font-semibold uppercase mb-1.5">
                AWS / LocalStack Health
              </p>
              <pre className="text-slate-300 whitespace-pre-wrap overflow-x-auto">
                {state.aws_status
                  ? JSON.stringify(state.aws_status, null, 2)
                  : "Not fetched (cache hit or pending)."}
              </pre>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}