export interface HealthStatus {
  status: string;
  postgres_pgvector: boolean;
  langgraph_checkpoints_ready: boolean;
  incidents_table_ready: boolean;
  redis_connected: boolean;
}

export interface IncidentSummary {
  thread_id: string;
  alert_name: string;
  severity: string;
  service_name: string;
  namespace: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface RemediationDetails {
  status: string;
  mode?: string;
  action_type?: string;
  service_name?: string;
  namespace?: string;
  detail?: string;
  timestamp?: string;
  cloudwatch_audited?: boolean;
  error?: string;
}

export interface IncidentDetailResponse {
  incident: IncidentSummary & { payload?: Record<string, unknown> };
  checkpoint_id: string | null;
  awaiting_approval: boolean;
  next_nodes: string[];
  pending_interrupt: Record<string, unknown> | null;
  graph_state: {
    thread_id?: string;
    status?: string;
    cache_hit?: boolean;
    cache_similarity?: number;
    pod_status?: Record<string, unknown>;
    aws_status?: Record<string, unknown>;
    log_compression_pct?: number;
    logs_retrieved?: string[];
    runbook_context?: string[];
    rca_summary?: string;
    confidence_score?: number;
    action_type?: string;
    proposed_action?: string;
    human_approved?: boolean;
    reviewer_note?: string;
    dry_run?: boolean;
    execution_result?: string;
    remediation_details?: RemediationDetails | null;
    audit_trail?: string[];
  };
}

export interface AlertPayload {
  alert_name: string;
  severity: string;
  service_name: string;
  namespace: string;
  summary: string;
}

export interface ApprovalDecisionPayload {
  approved: boolean;
  reviewer_note: string;
  dry_run: boolean;
}

export interface ApprovalDecisionResponse {
  thread_id: string;
  status: string;
  human_approved: boolean;
  reviewer_note: string;
  execution_result: string | null;
  remediation_details: RemediationDetails | null;
  checkpoint_id: string | null;
  audit_trail: string[];
}

export interface StreamStepEvent {
  id: string;
  eventType: "incident_created" | "node_update" | "awaiting_approval" | "stream_end" | "error";
  node?: string;
  timestamp: string;
  detail: string;
  cacheHit?: boolean;
  logCompressionPct?: number;
}