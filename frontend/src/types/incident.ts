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
    log_compression_pct?: number;
    logs_retrieved?: string[];
    runbook_context?: string[];
    rca_summary?: string;
    confidence_score?: number;
    action_type?: string;
    proposed_action?: string;
    human_approved?: boolean;
    reviewer_note?: string;
    execution_result?: string;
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

export interface StreamStepEvent {
  id: string;
  eventType: "incident_created" | "node_update" | "awaiting_approval" | "stream_end" | "error";
  node?: string;
  timestamp: string;
  detail: string;
  cacheHit?: boolean;
  logCompressionPct?: number;
}