export type Action = "grant" | "remove";
export type RuntimeType = "desktop_fla_ui" | "web_playwright" | "mainframe_3270";

export type Application = {
  id: string;
  app_key: string;
  display_name: string;
  runtime_type: RuntimeType;
  required_capability: string;
  allowed_actions: Action[];
  active_recipe: string;
  enabled: boolean;
};

export type Agent = {
  id: string;
  name: string;
  hostname: string;
  os: string;
  version: string;
  capabilities: string[];
  status: "online" | "offline" | "disabled";
  last_seen_at: string | null;
};

export type Job = {
  id: string;
  application_id: string;
  action: Action;
  user_ref: Record<string, unknown>;
  entitlement_ref: Record<string, unknown>;
  status: string;
  attempts: number;
  max_attempts: number;
  claimed_by_agent_id: string | null;
  last_error: string;
  result_summary: Record<string, unknown>;
  created_at: string;
  completed_at: string | null;
};

export type JobEvent = {
  id: string;
  event_type: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
};

export type EvidenceArtifact = {
  id: string;
  file_name: string;
  content_type: string;
  sha256: string;
  size_bytes: number;
  label: string;
  created_at: string;
};

export type ServiceNowConnection = {
  configured: boolean;
  instance_url: string;
  table: string;
  assignment_query: string;
  limit: number;
  username_configured: boolean;
};

export type ServiceNowTestResult = {
  ok: boolean;
  message: string;
  records_seen: number;
};

export type ServiceNowSyncResult = {
  ok: boolean;
  fetched: number;
  created: number;
  updated: number;
  message: string;
};

export type ServiceNowTicket = {
  id: string;
  number: string;
  sys_id: string;
  table_name: string;
  requestor: string;
  short_description: string;
  state: string;
  assignment_group: string;
  status: string;
  created_job_ids: string[];
  last_error: string;
  last_seen_at: string;
  created_at: string;
  updated_at: string;
};

export type ServiceNowTicketEvent = {
  id: string;
  ticket_id: string;
  event_type: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
};

const apiBase = import.meta.env.VITE_API_BASE ?? "/api/v1";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${apiBase}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {})
    }
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(body.detail ?? response.statusText);
  }
  return response.json() as Promise<T>;
}

export function listApplications() {
  return request<Application[]>("/applications");
}

export function createApplication(payload: {
  app_key: string;
  display_name: string;
  runtime_type: RuntimeType;
  required_capability: string;
  active_recipe: string;
}) {
  return request<Application>("/applications", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export function listAgents() {
  return request<Agent[]>("/agents");
}

export function listJobs() {
  return request<Job[]>("/jobs?limit=100");
}

export function createJob(payload: {
  app_key: string;
  action: Action;
  employee_id: string;
  role: string;
}) {
  return request<Job>("/jobs", {
    method: "POST",
    body: JSON.stringify({
      app_key: payload.app_key,
      action: payload.action,
      user_ref: { employee_id: payload.employee_id },
      entitlement_ref: { role: payload.role },
      source_type: "manual",
      approval_ref: "dashboard"
    })
  });
}

export function getJobEvents(jobId: string) {
  return request<JobEvent[]>(`/jobs/${jobId}/events`);
}

export function getJobEvidence(jobId: string) {
  return request<EvidenceArtifact[]>(`/jobs/${jobId}/evidence`);
}

export function getServiceNowConnection() {
  return request<ServiceNowConnection>("/servicenow/connection");
}

export function testServiceNowConnection() {
  return request<ServiceNowTestResult>("/servicenow/connection/test", {
    method: "POST"
  });
}

export function syncServiceNowTickets() {
  return request<ServiceNowSyncResult>("/servicenow/sync", {
    method: "POST"
  });
}

export function listServiceNowTickets() {
  return request<ServiceNowTicket[]>("/servicenow/tickets");
}

export function getServiceNowTicketEvents(ticketId: string) {
  return request<ServiceNowTicketEvent[]>(`/servicenow/tickets/${ticketId}/events`);
}
