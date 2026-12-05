import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Cloud,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type { IncidentDetailResponse } from "../types/incident";

interface HitlApprovalPanelProps {
  detail: IncidentDetailResponse;
  isSubmitting: boolean;
  onSubmitDecision: (approved: boolean, reviewerNote: string, dryRun: boolean) => Promise<void>;
}

export function HitlApprovalPanel({
  detail,
  isSubmitting,
  onSubmitDecision,
}: HitlApprovalPanelProps) {
  const [reviewerNote, setReviewerNote] = useState("");
  const [dryRun, setDryRun] = useState(true);

  const threadId = detail.incident.thread_id;
  const state = detail.graph_state;
  const confidencePct =
    typeof state.confidence_score === "number"
      ? Math.round(state.confidence_score * 100)
      : null;

  // Reset form fields cleanly whenever the user switches to a different incident thread
  useEffect(() => {
    setReviewerNote("");
    setDryRun(true);
  }, [threadId]);

  return (
    <div className="space-y-4">
      {/* RCA & Proposed Action Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="p-4 rounded-lg bg-slate-950/70 border border-slate-800 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Root Cause Analysis
            </p>
            {confidencePct !== null && (
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                Confidence {confidencePct}%
              </span>
            )}
          </div>
          <p className="text-sm text-slate-200 leading-relaxed">
            {state.rca_summary ?? "Diagnosis pending..."}
          </p>
          {confidencePct !== null && (
            <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
              <div
                className="h-full bg-indigo-500 rounded-full transition-all"
                style={{ width: `${Math.min(100, Math.max(0, confidencePct))}%` }}
              />
            </div>
          )}
        </div>

        <div className="p-4 rounded-lg bg-slate-950/70 border border-slate-800 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Proposed Remediation
            </p>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
              {state.action_type ?? "pending"}
            </span>
          </div>
          <code className="block text-xs text-emerald-300 bg-slate-900 p-2.5 rounded border border-slate-800 break-all">
            {state.proposed_action ?? "No command proposed yet."}
          </code>
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
            {state.cache_hit && (
              <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                Redis Cache Hit ({Math.round((state.cache_similarity ?? 0) * 100)}% match)
              </span>
            )}
            {typeof state.log_compression_pct === "number" && (
              <span className="px-2 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">
                {state.log_compression_pct}% Log Tokens Saved
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Interactive HITL Gate (shown ONLY when LangGraph is paused at interrupt) */}
      {detail.awaiting_approval ? (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/40 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-amber-200">
              <ShieldAlert className="w-5 h-5 text-amber-400 shrink-0" />
              <div>
                <h4 className="text-sm font-semibold">
                  Human Approval Required (LangGraph Thread Paused)
                </h4>
                <p className="text-xs text-amber-200/80">
                  Verify the logs and runbooks below, then approve or reject to resume this
                  checkpointed thread.
                </p>
              </div>
            </div>

            {/* Safe-by-default Dry-Run Toggle */}
            <label className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-lg bg-slate-950/70 border border-slate-700 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={dryRun}
                disabled={isSubmitting}
                onChange={(e) => setDryRun(e.target.checked)}
                className="w-4 h-4 accent-indigo-500 cursor-pointer"
              />
              <span className="text-xs font-medium text-slate-200 flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                {dryRun ? "Dry-Run Mode (Safe)" : "Live Execution Mode"}
              </span>
            </label>
          </div>

          <div>
            <label
              htmlFor="reviewer-note"
              className="block text-xs font-medium text-slate-300 mb-1"
            >
              SRE Reviewer Note (stored in PostgreSQL audit trail)
            </label>
            <input
              id="reviewer-note"
              type="text"
              value={reviewerNote}
              disabled={isSubmitting}
              onChange={(e) => setReviewerNote(e.target.value)}
              placeholder="e.g., Confirmed OOMKilled logs and DB recovery; safe to restart worker."
              className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-indigo-500"
            />
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => onSubmitDecision(true, reviewerNote, dryRun)}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm font-medium text-white cursor-pointer"
            >
              {isSubmitting ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <CheckCircle2 className="w-4 h-4" />
              )}
              {dryRun ? "Approve & Run Dry-Run" : "Approve & Execute Live"}
            </button>

            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => onSubmitDecision(false, reviewerNote, dryRun)}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-rose-600/80 hover:bg-rose-600 disabled:opacity-50 text-sm font-medium text-white cursor-pointer"
            >
              <XCircle className="w-4 h-4" />
              Reject Action
            </button>
          </div>
        </div>
      ) : (
        /* Completed Decision Record Card */
        state.execution_result && (
          <div
            className={`p-4 rounded-xl border space-y-2 ${
              state.human_approved
                ? "bg-emerald-500/10 border-emerald-500/35 text-emerald-200"
                : "bg-rose-500/10 border-rose-500/35 text-rose-200"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold">
                {state.human_approved ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                ) : (
                  <XCircle className="w-4 h-4 text-rose-400" />
                )}
                <span>
                  {state.human_approved ? "Remediation Approved & Completed" : "Action Rejected"}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                {state.remediation_details?.mode && (
                  <span className="px-2 py-0.5 rounded bg-slate-950/60 border border-slate-700 text-slate-200">
                    {state.remediation_details.mode}
                  </span>
                )}
                {state.remediation_details?.cloudwatch_audited && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-sky-500/15 border border-sky-500/40 text-sky-200">
                    <Cloud className="w-3 h-3" />
                    CloudWatch Audited
                  </span>
                )}
              </div>
            </div>

            <p className="text-xs leading-relaxed opacity-90">{state.execution_result}</p>
            {state.reviewer_note && (
              <p className="text-xs opacity-75">
                <span className="font-semibold">Reviewer Note:</span> {state.reviewer_note}
              </p>
            )}
          </div>
        )
      )}
    </div>
  );
}