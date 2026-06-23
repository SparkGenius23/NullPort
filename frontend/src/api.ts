export type Action = "grant" | "remove";
export type JobAction = Action | "disable";
export type RuntimeType = "desktop_fla_ui" | "web_playwright" | "mainframe_3270";

export type Application = {
  id: string;
  app_key: string;
  display_name: string;
  runtime_type: RuntimeType;
  required_capability: string;
  allowed_actions: JobAction[];
  active_recipe: string;
  config: Record<string, unknown>;
  enabled: boolean;
};

export type Agent = {
  id: string;
  name: string;
  hostname: string;
  os: string;
  version: string;
  capabilities: string[];
  supported_app_keys: string[];
  supported_recipe_keys: string[];
  status: "online" | "offline" | "disabled";
  last_seen_at: string | null;
  stale_seconds: number;
};

export type WorkerStatus =
  | "starting"
  | "online"
  | "idle"
  | "running"
  | "missing_config"
  | "degraded"
  | "failed"
  | "offline"
  | "disabled";

export type WorkerHealth = {
  id: string;
  worker_name: string;
  worker_type: string;
  status: WorkerStatus;
  hostname: string;
  process_id: number;
  last_heartbeat_at: string | null;
  last_started_at: string | null;
  last_completed_at: string | null;
  last_error: string;
  last_result: Record<string, unknown>;
  poll_seconds: number;
  stale_seconds: number;
  created_at: string;
  updated_at: string;
};

export type Job = {
  id: string;
  application_id: string;
  action: JobAction;
  user_ref: Record<string, unknown>;
  entitlement_ref: Record<string, unknown>;
  payload: Record<string, unknown>;
  recipe_key: string;
  source_type: string;
  source_ref: Record<string, unknown>;
  requested_by: string;
  approval_ref: string;
  status: string;
  priority: number;
  attempts: number;
  max_attempts: number;
  target_agent_id: string | null;
  claimed_by_agent_id: string | null;
  claimed_until: string | null;
  available_at: string;
  last_error: string;
  result_summary: Record<string, unknown>;
  created_at: string;
  updated_at: string;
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
  job_id: string;
  file_name: string;
  content_type: string;
  storage_path: string;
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

export type ServiceNowTicket = {
  id: string;
  number: string;
  sys_id: string;
  table_name: string;
  requestor: string;
  short_description: string;
  description: string;
  state: string;
  assignment_group: string;
  status: string;
  parsed_payload: Record<string, unknown>;
  created_job_ids: string[];
  writeback_status: string;
  raw: Record<string, unknown>;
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

export type ServiceNowWorkerStatus = {
  poll_interval_seconds: number;
  service_now_intake_queue: Record<string, number>;
  service_now_queue: Record<string, number>;
  service_now_writeback_queue: Record<string, number>;
  bot_job_queue: Record<string, number>;
};

export type SlackStatus = {
  enabled: boolean;
  configured: boolean;
  live_feed_channel_id: string;
  outbox_counts: Record<string, number>;
  access_request_counts: Record<string, number>;
};

export type SlackAccessRequest = {
  id: string;
  status: string;
  workspace_id: string;
  channel_id: string;
  channel_name: string;
  user_id: string;
  user_name: string;
  message_ts: string;
  thread_ts: string;
  input_payload: Record<string, unknown>;
  normalized_payload: Record<string, unknown>;
  preview_payload: Record<string, unknown>;
  confirmation_status: string;
  servicenow_number: string;
  servicenow_sys_id: string;
  created_job_ids: string[];
  last_error: string;
  created_at: string;
  updated_at: string;
};

export type SlackOutboxItem = {
  id: string;
  status: string;
  event_source_type: string;
  event_source_id: string;
  ticket_number: string;
  channel_id: string;
  parent_message_ts: string;
  thread_ts: string;
  operation: string;
  payload: Record<string, unknown>;
  attempts: number;
  next_attempt_at: string | null;
  last_error: string;
  sent_at: string | null;
  created_at: string;
  updated_at: string;
};

export type SlackTicketThread = {
  id: string;
  ticket_number: string;
  servicenow_sys_id: string;
  origin: string;
  channel_id: string;
  parent_message_ts: string;
  thread_ts: string;
  latest_status: string;
  created_at: string;
  updated_at: string;
};

export type AutomationResult = {
  id: string;
  job_id: string;
  final_status: string;
  message: string;
  before_state: Record<string, unknown>;
  after_state: Record<string, unknown>;
  raw: Record<string, unknown>;
  evidence_ids: string[];
  created_at: string;
};

export type FlowTraceEvidence = Omit<EvidenceArtifact, "storage_path"> & {
  agent_id: string | null;
};

export type FlowTraceJobEvent = JobEvent & {
  job_id: string;
  agent_id: string | null;
};

export type FlowTraceTimelineEvent = {
  source: string;
  event_type: string;
  message: string;
  ref_id: string;
  created_at: string;
};

export type FlowTrace = {
  origin_summary: Record<string, unknown>;
  slack_request: SlackAccessRequest | null;
  servicenow_ticket: ServiceNowTicket | null;
  ticket_events: ServiceNowTicketEvent[];
  jobs: Job[];
  job_events: FlowTraceJobEvent[];
  automation_results: AutomationResult[];
  evidence: FlowTraceEvidence[];
  slack_ticket_thread: SlackTicketThread | null;
  slack_outbox: SlackOutboxItem[];
  writeback_outcome: Record<string, unknown>;
  timeline: FlowTraceTimelineEvent[];
};

export type HealthStatus = {
  status: string;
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

export function listWorkers() {
  return request<WorkerHealth[]>("/workers");
}

export function listJobs() {
  return request<Job[]>("/jobs?limit=100");
}

export function getHealthStatus() {
  return request<HealthStatus>("/health");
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

export function getJobEvidenceContentUrl(jobId: string, artifactId: string) {
  return `${apiBase}/jobs/${jobId}/evidence/${artifactId}/content`;
}

export function getServiceNowConnection() {
  return request<ServiceNowConnection>("/servicenow/connection");
}

export function getServiceNowWorkerStatus() {
  return request<ServiceNowWorkerStatus>("/servicenow/worker/status");
}

export function testServiceNowConnection() {
  return request<ServiceNowTestResult>("/servicenow/connection/test", {
    method: "POST"
  });
}

export function listServiceNowTickets() {
  return request<ServiceNowTicket[]>("/servicenow/tickets");
}

export function getServiceNowTicketEvents(ticketId: string) {
  return request<ServiceNowTicketEvent[]>(`/servicenow/tickets/${ticketId}/events`);
}

export function getSlackStatus() {
  return request<SlackStatus>("/slack/status");
}

export function listSlackAccessRequests() {
  return request<SlackAccessRequest[]>("/slack/access-requests");
}

export function listSlackOutbox() {
  return request<SlackOutboxItem[]>("/slack/outbox");
}

export function listSlackTicketThreads() {
  return request<SlackTicketThread[]>("/slack/ticket-threads");
}

export function getFlowTraceByTicket(number: string) {
  return request<FlowTrace>(`/flow-traces/by-ticket/${encodeURIComponent(number)}`);
}

export function getFlowTraceByJob(jobId: string) {
  return request<FlowTrace>(`/flow-traces/by-job/${encodeURIComponent(jobId)}`);
}

export function getFlowTraceBySlackRequest(requestId: string) {
  return request<FlowTrace>(`/flow-traces/by-slack-request/${encodeURIComponent(requestId)}`);
}
