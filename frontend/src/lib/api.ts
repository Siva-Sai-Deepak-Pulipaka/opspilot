import type {
  AlertPayload,
  ApprovalDecisionPayload,
  ApprovalDecisionResponse,
  HealthStatus,
  IncidentDetailResponse,
  IncidentSummary,
} from "../types/incident";

const API_BASE: string = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await fetch(`${API_BASE}/health`);
  if (!res.ok) throw new Error(`Health check failed (${res.status})`);
  return res.json();
}

export async function fetchIncidents(): Promise<IncidentSummary[]> {
  const res = await fetch(`${API_BASE}/api/incidents`);
  if (!res.ok) throw new Error(`Failed to fetch incidents (${res.status})`);
  return res.json();
}

export async function fetchIncidentDetail(threadId: string): Promise<IncidentDetailResponse> {
  const res = await fetch(`${API_BASE}/api/incidents/${threadId}`);
  if (!res.ok) throw new Error(`Failed to load incident ${threadId} (${res.status})`);
  return res.json();
}

export async function clearSemanticCache(): Promise<{ deleted_keys: number }> {
  const res = await fetch(`${API_BASE}/api/context/cache`, { method: "DELETE" });
  if (!res.ok) throw new Error(`Failed to clear cache (${res.status})`);
  return res.json();
}

export async function submitApprovalDecision(
  threadId: string,
  payload: ApprovalDecisionPayload,
): Promise<ApprovalDecisionResponse> {
  const res = await fetch(`${API_BASE}/api/incidents/${threadId}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    let errorDetail = `Decision request failed (${res.status})`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) errorDetail = body.detail;
    } catch {
      // Keep default status message if response body is not JSON
    }
    throw new Error(errorDetail);
  }

  return res.json();
}

export async function streamAlertTriage(
  payload: AlertPayload,
  onEvent: (eventName: string, data: Record<string, unknown>) => void,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/alerts/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok || !res.body) {
    throw new Error(`Stream request failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";

    for (const frame of frames) {
      if (!frame.trim()) continue;
      let eventName = "message";
      const dataLines: string[] = [];

      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }

      if (dataLines.length > 0) {
        try {
          const parsed = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
          onEvent(eventName, parsed);
        } catch {
          onEvent("error", { detail: `Unparseable SSE payload: ${dataLines.join("\n")}` });
        }
      }
    }
  }
}