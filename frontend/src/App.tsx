import { FormEvent, KeyboardEvent, ReactNode, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Bot,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Database,
  ExternalLink,
  FileText,
  RefreshCw,
  ServerCog,
  TicketCheck
} from "lucide-react";
import { toast } from "sonner";

import {
  Agent,
  Application,
  EvidenceArtifact,
  FlowTrace,
  FlowTraceEvidence,
  getHealthStatus,
  getFlowTraceByJob,
  getFlowTraceBySlackRequest,
  getFlowTraceByTicket,
  getJobEvidence,
  getJobEvidenceContentUrl,
  getJobEvents,
  getServiceNowConnection,
  getServiceNowTicketEvents,
  getServiceNowWorkerStatus,
  getSlackStatus,
  Job,
  JobEvent,
  listAgents,
  listApplications,
  listJobs,
  listWorkers,
  listServiceNowTickets,
  listSlackAccessRequests,
  listSlackOutbox,
  listSlackTicketThreads,
  ServiceNowTicket,
  SlackAccessRequest,
  SlackOutboxItem,
  SlackStatus,
  SlackTicketThread,
  WorkerHealth,
  testServiceNowConnection
} from "@/api";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from "@/components/ui/dialog";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Toaster } from "@/components/ui/sonner";
import { Input } from "@/components/ui/input";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

type Lookup = {
  applications: Map<string, Application>;
  agents: Map<string, Agent>;
};

type ServiceNowQueueFilter = {
  mode: "incoming" | "all" | "custom";
  statuses: string[];
};

type FlowTraceLookupMode = "ticket" | "job" | "slack-request";

type FlowTraceLookup = {
  mode: FlowTraceLookupMode;
  value: string;
};

const DASHBOARD_TABS = ["servicenow", "flow-trace", "queues-workers", "applications", "jobs", "bots", "slack"] as const;
const ACTIVE_BOT_STALE_MS = 5 * 60 * 1000;
const SERVICE_NOW_TERMINAL_STATUSES = [
  "closed",
  "completed",
  "escalated",
  "parse_failed",
  "cancelled",
  "canceled",
  "duplicate",
  "ignored"
];
const SERVICE_NOW_TERMINAL_STATUS_SET = new Set(SERVICE_NOW_TERMINAL_STATUSES.map(normalizeStatus));
const SERVICE_NOW_WRITEBACK_TERMINAL_STATUSES = ["complete", "completed", "closed", "escalated"];
const BOT_JOB_TERMINAL_STATUSES = [
  "already_absent",
  "already_present",
  "cancelled",
  "canceled",
  "escalated",
  "failed",
  "succeeded",
  "technical_error"
];
const DEFAULT_SERVICE_NOW_QUEUE_FILTER: ServiceNowQueueFilter = { mode: "incoming", statuses: [] };
const DEFAULT_FLOW_TRACE_LOOKUP: FlowTraceLookup = { mode: "ticket", value: "" };
const LOCAL_STORAGE_KEYS = {
  activeTab: "aap.dashboard.activeTab",
  serviceNowQueueFilter: "aap.dashboard.serviceNow.queueFilter",
  flowTraceLookup: "aap.dashboard.flowTrace.lookup"
};

export function App() {
  const queryClient = useQueryClient();
  const applications = useQuery({ queryKey: ["applications"], queryFn: listApplications });
  const agents = useQuery({ queryKey: ["agents"], queryFn: listAgents });
  const workers = useQuery({ queryKey: ["workers"], queryFn: listWorkers, refetchInterval: 5000 });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: listJobs, refetchInterval: 5000 });
  const health = useQuery({ queryKey: ["health"], queryFn: getHealthStatus, refetchInterval: 5000, retry: 1 });
  const snowConnection = useQuery({ queryKey: ["servicenow-connection"], queryFn: getServiceNowConnection });
  const snowTickets = useQuery({ queryKey: ["servicenow-tickets"], queryFn: listServiceNowTickets, refetchInterval: 7000 });
  const workerStatus = useQuery({ queryKey: ["servicenow-worker-status"], queryFn: getServiceNowWorkerStatus, refetchInterval: 5000 });
  const slackStatus = useQuery({ queryKey: ["slack-status"], queryFn: getSlackStatus, refetchInterval: 7000 });
  const slackAccessRequests = useQuery({ queryKey: ["slack-access-requests"], queryFn: listSlackAccessRequests, refetchInterval: 7000 });
  const slackOutbox = useQuery({ queryKey: ["slack-outbox"], queryFn: listSlackOutbox, refetchInterval: 7000 });
  const slackTicketThreads = useQuery({ queryKey: ["slack-ticket-threads"], queryFn: listSlackTicketThreads, refetchInterval: 7000 });

  const [applicationDialogId, setApplicationDialogId] = useState<string | null>(null);
  const [jobDialogId, setJobDialogId] = useState<string | null>(null);
  const [selectedTicketId, setSelectedTicketId] = useState<string | null>(null);
  const [selectedBotId, setSelectedBotId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = usePersistentState<string>(LOCAL_STORAGE_KEYS.activeTab, "servicenow");
  const [serviceNowQueueFilter, setServiceNowQueueFilter] = usePersistentState<ServiceNowQueueFilter>(
    LOCAL_STORAGE_KEYS.serviceNowQueueFilter,
    DEFAULT_SERVICE_NOW_QUEUE_FILTER
  );
  const [flowTraceLookup, setFlowTraceLookup] = usePersistentState<FlowTraceLookup>(
    LOCAL_STORAGE_KEYS.flowTraceLookup,
    DEFAULT_FLOW_TRACE_LOOKUP
  );

  const lookup = useMemo<Lookup>(() => ({
    applications: new Map((applications.data ?? []).map((app) => [app.id, app])),
    agents: new Map((agents.data ?? []).map((agent) => [agent.id, agent]))
  }), [applications.data, agents.data]);
  const visibleApplications = useMemo(
    () => (applications.data ?? []).filter(isVisibleApplication).sort((a, b) => a.display_name.localeCompare(b.display_name)),
    [applications.data]
  );
  const visibleJobs = useMemo(() => {
    const visibleApplicationIds = new Set(visibleApplications.map((app) => app.id));
    return (jobs.data ?? []).filter((job) => visibleApplicationIds.has(job.application_id));
  }, [jobs.data, visibleApplications]);
  const activeBots = useMemo(
    () => (agents.data ?? []).filter(isActiveBot).sort((a, b) => a.name.localeCompare(b.name)),
    [agents.data]
  );
  const sortedServiceNowTickets = useMemo(
    () => sortServiceNowTickets(snowTickets.data ?? []),
    [snowTickets.data]
  );
  const incomingServiceNowTicketCount = useMemo(
    () => sortedServiceNowTickets.filter(isIncomingServiceNowTicket).length,
    [sortedServiceNowTickets]
  );
  const filteredServiceNowTickets = useMemo(
    () => filterServiceNowTickets(sortedServiceNowTickets, serviceNowQueueFilter),
    [sortedServiceNowTickets, serviceNowQueueFilter]
  );
  const selectedTab = DASHBOARD_TABS.includes(activeTab as (typeof DASHBOARD_TABS)[number]) ? activeTab : "servicenow";

  const selectedApplication = applicationDialogId
    ? visibleApplications.find((app) => app.id === applicationDialogId) ?? null
    : null;
  const selectedJob = jobDialogId ? visibleJobs.find((job) => job.id === jobDialogId) ?? null : null;
  const selectedTicket = selectedTicketId
    ? filteredServiceNowTickets.find((ticket) => ticket.id === selectedTicketId) ?? filteredServiceNowTickets[0] ?? null
    : filteredServiceNowTickets[0] ?? null;
  const selectedBot = selectedBotId
    ? activeBots.find((agent) => agent.id === selectedBotId) ?? activeBots[0] ?? null
    : activeBots[0] ?? null;

  useEffect(() => {
    if (!selectedTicketId) return;
    if (filteredServiceNowTickets.some((ticket) => ticket.id === selectedTicketId)) return;
    setSelectedTicketId(filteredServiceNowTickets[0]?.id ?? null);
  }, [filteredServiceNowTickets, selectedTicketId]);

  const anyFetching =
    applications.isFetching ||
    agents.isFetching ||
    workers.isFetching ||
    jobs.isFetching ||
    snowConnection.isFetching ||
    snowTickets.isFetching ||
    workerStatus.isFetching ||
    slackStatus.isFetching ||
    slackAccessRequests.isFetching ||
    slackOutbox.isFetching ||
    slackTicketThreads.isFetching;
  const queryErrors = [
    { label: "Applications", error: applications.error },
    { label: "Bots", error: agents.error },
    { label: "Workers", error: workers.error },
    { label: "Jobs", error: jobs.error },
    { label: "ServiceNow connection", error: snowConnection.error },
    { label: "ServiceNow tickets", error: snowTickets.error },
    { label: "Worker status", error: workerStatus.error },
    { label: "Slack status", error: slackStatus.error },
    { label: "Slack access requests", error: slackAccessRequests.error },
    { label: "Slack outbox", error: slackOutbox.error },
    { label: "Slack ticket threads", error: slackTicketThreads.error }
  ].filter((item) => item.error);

  function refreshAll() {
    void queryClient.invalidateQueries();
  }

  function openFlowTrace(lookup: FlowTraceLookup) {
    setFlowTraceLookup(lookup);
    setActiveTab("flow-trace");
  }

  return (
    <>
      <main className="mx-auto flex w-[min(1500px,calc(100vw-28px))] flex-col gap-4 py-5">
        <header className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div className="flex flex-col gap-1">
            <h1 className="font-heading text-2xl font-semibold tracking-normal md:text-3xl">Access Automation Platform</h1>
            <p className="text-sm text-muted-foreground">
              ServiceNow intake, filtered bot queue, desktop execution, evidence, and writeback.
            </p>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <Button onClick={refreshAll} variant="outline" disabled={anyFetching}>
              <RefreshCw data-icon="inline-start" className={anyFetching ? "animate-spin" : undefined} />
              {anyFetching ? "Refreshing" : "Refresh"}
            </Button>
            <HealthPill
              checking={health.isFetching}
              error={health.error}
              status={health.data?.status ?? ""}
            />
          </div>
        </header>

        {queryErrors.length ? <QueryErrorBanner errors={queryErrors} /> : null}

        <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          <Metric icon={<Database />} label="Applications" value={visibleApplications.length} description="enabled apps" />
          <Metric icon={<Bot />} label="Bots" value={activeBots.length} description="recent automation bots" />
          <Metric
            icon={<TicketCheck />}
            label="Incoming Tickets"
            value={incomingServiceNowTicketCount}
            description={`${sortedServiceNowTickets.length} ServiceNow total`}
            testId="metric-servicenow-incoming"
          />
          <Metric icon={<ClipboardList />} label="Bot Queue" value={queuedCount(visibleJobs, visibleApplications)} description="active app jobs" />
          <Metric icon={<ServerCog />} label="Workers" value={workers.data?.length ?? 0} description="backend processes" />
        </section>

        <Tabs value={selectedTab} onValueChange={setActiveTab}>
          <TabsList>
            <TabsTrigger value="servicenow">ServiceNow</TabsTrigger>
            <TabsTrigger value="flow-trace">Flow Trace</TabsTrigger>
            <TabsTrigger value="queues-workers">Queues & Workers</TabsTrigger>
            <TabsTrigger value="applications">Applications</TabsTrigger>
            <TabsTrigger value="jobs">Jobs</TabsTrigger>
            <TabsTrigger value="bots">Bots</TabsTrigger>
            <TabsTrigger value="slack">Slack</TabsTrigger>
          </TabsList>

          <TabsContent value="servicenow" className="grid gap-4">
            <ServiceNowPanel
              configured={snowConnection.data?.configured ?? false}
              instanceUrl={snowConnection.data?.instance_url ?? ""}
              table={snowConnection.data?.table ?? ""}
              query={snowConnection.data?.assignment_query ?? ""}
              pollSeconds={workerStatus.data?.poll_interval_seconds ?? 10}
              serviceNowIntakeQueue={workerStatus.data?.service_now_intake_queue ?? workerStatus.data?.service_now_queue ?? {}}
              serviceNowWritebackQueue={workerStatus.data?.service_now_writeback_queue ?? {}}
              botJobQueue={workerStatus.data?.bot_job_queue ?? {}}
            />
            <div className="grid gap-4 xl:grid-cols-[1.25fr_0.75fr]">
              <Card>
                <CardHeader>
                  <CardTitle>ServiceNow Queue <span className="text-sm font-normal text-muted-foreground">service_now_queue</span></CardTitle>
                  <CardDescription>Latest incoming incidents first. Closed, escalated, and parse-failed history stays hidden until requested.</CardDescription>
                  <CardAction><LiveBadge refreshing={snowTickets.isFetching} /></CardAction>
                </CardHeader>
                <CardContent>
                  <ServiceNowTicketTable
                    tickets={filteredServiceNowTickets}
                    allTickets={sortedServiceNowTickets}
                    selectedTicketId={selectedTicket?.id ?? null}
                    onSelect={setSelectedTicketId}
                    loading={snowTickets.isLoading}
                    queueFilter={serviceNowQueueFilter}
                    onQueueFilterChange={setServiceNowQueueFilter}
                  />
                </CardContent>
              </Card>
              <ServiceNowTicketDetail
                ticket={selectedTicket}
                jobs={visibleJobs}
                onOpenFlowTrace={(ticketNumber) => openFlowTrace({ mode: "ticket", value: ticketNumber })}
              />
            </div>
          </TabsContent>

          <TabsContent value="flow-trace">
            <FlowTraceView
              lookup={flowTraceLookup}
              onLookupChange={setFlowTraceLookup}
              tickets={sortedServiceNowTickets}
              jobs={visibleJobs}
              slackAccessRequests={slackAccessRequests.data ?? []}
            />
          </TabsContent>

          <TabsContent value="queues-workers">
            <QueuesWorkersView
              workers={workers.data ?? []}
              workerLoading={workers.isLoading}
              workerRefreshing={workers.isFetching}
              configured={snowConnection.data?.configured ?? false}
              pollSeconds={workerStatus.data?.poll_interval_seconds ?? 10}
              serviceNowIntakeQueue={workerStatus.data?.service_now_intake_queue ?? workerStatus.data?.service_now_queue ?? {}}
              serviceNowWritebackQueue={workerStatus.data?.service_now_writeback_queue ?? {}}
              botJobQueue={workerStatus.data?.bot_job_queue ?? {}}
              slackOutboxCounts={slackStatus.data?.outbox_counts ?? {}}
              slackRequestCounts={slackStatus.data?.access_request_counts ?? {}}
            />
          </TabsContent>

          <TabsContent value="applications">
            <Card>
              <CardHeader>
                <CardTitle>Applications</CardTitle>
                <CardDescription>Payroll Management App recipes and bot assignment.</CardDescription>
                <CardAction><Badge variant="secondary">desktop_fla_ui</Badge></CardAction>
              </CardHeader>
              <CardContent>
                <ApplicationTable
                  applications={visibleApplications}
                  jobs={visibleJobs}
                  agents={activeBots}
                  loading={applications.isLoading}
                  onOpen={setApplicationDialogId}
                />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="jobs">
            <Card>
              <CardHeader>
                <CardTitle>bot_job_queue</CardTitle>
                <CardDescription>Common queue filtered server-side by bot support.</CardDescription>
                <CardAction><LiveBadge refreshing={jobs.isFetching} /></CardAction>
              </CardHeader>
              <CardContent>
                <JobTable
                  jobs={visibleJobs}
                  lookup={lookup}
                  loading={jobs.isLoading}
                  onOpen={setJobDialogId}
                />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="bots">
            <BotsView
              agents={activeBots}
              jobs={visibleJobs}
              applications={visibleApplications}
              selectedBot={selectedBot}
              onSelect={setSelectedBotId}
              loading={agents.isLoading}
            />
          </TabsContent>

          <TabsContent value="slack">
            <SlackView
              status={slackStatus.data ?? null}
              accessRequests={slackAccessRequests.data ?? []}
              outbox={slackOutbox.data ?? []}
              ticketThreads={slackTicketThreads.data ?? []}
              loading={slackStatus.isLoading || slackAccessRequests.isLoading || slackOutbox.isLoading || slackTicketThreads.isLoading}
            />
          </TabsContent>
        </Tabs>
      </main>

      <ApplicationDialog
        application={selectedApplication}
        jobs={visibleJobs}
        agents={activeBots}
        onOpenChange={(open) => {
          if (!open) setApplicationDialogId(null);
        }}
      />
      <JobDialog
        job={selectedJob}
        lookup={lookup}
        onOpenFlowTrace={(jobId) => openFlowTrace({ mode: "job", value: jobId })}
        onOpenChange={(open) => {
          if (!open) setJobDialogId(null);
        }}
      />
      <Toaster theme="light" position="top-center" richColors closeButton />
    </>
  );
}

function SlackView({
  status,
  accessRequests,
  outbox,
  ticketThreads,
  loading
}: {
  status: SlackStatus | null;
  accessRequests: SlackAccessRequest[];
  outbox: SlackOutboxItem[];
  ticketThreads: SlackTicketThread[];
  loading: boolean;
}) {
  if (loading) return <Skeleton className="h-64 w-full" />;
  const failedOutbox = outbox.filter((item) => item.status === "failed");

  return (
    <div className="grid gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Slack Surface</CardTitle>
          <CardDescription>Live feed, request intake state, and delivery health.</CardDescription>
          <CardAction><StatusBadge status={status?.configured ? "configured" : "missing_config"} /></CardAction>
        </CardHeader>
        <CardContent className="grid gap-4 lg:grid-cols-[0.8fr_1.2fr]">
          <div className="grid gap-3 md:grid-cols-3">
            <Info label="Enabled" value={status?.enabled ? "true" : "false"} />
            <Info label="Channel" value={status?.live_feed_channel_id || "Not configured"} />
            <Info label="Configured" value={status?.configured ? "true" : "false"} />
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <QueueCounts title="slack_outbox" counts={status?.outbox_counts ?? {}} />
            <QueueCounts title="slack_access_requests" counts={status?.access_request_counts ?? {}} />
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-4 xl:grid-cols-[1fr_1fr]">
        <Card>
          <CardHeader>
            <CardTitle>Slack Access Requests</CardTitle>
            <CardDescription>Pre-ticket drafts, confirmations, and ServiceNow handoff.</CardDescription>
          </CardHeader>
          <CardContent>
            <SlackAccessRequestTable requests={accessRequests} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Ticket Threads</CardTitle>
            <CardDescription>One Slack parent message/thread per platform-tracked ticket.</CardDescription>
          </CardHeader>
          <CardContent>
            <SlackTicketThreadTable threads={ticketThreads} />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Slack Outbox</CardTitle>
          <CardDescription>Durable Slack delivery queue. Failed items do not block automation.</CardDescription>
          <CardAction><Badge variant={failedOutbox.length ? "destructive" : "secondary"}>{failedOutbox.length} failed</Badge></CardAction>
        </CardHeader>
        <CardContent>
          <SlackOutboxTable items={outbox} />
        </CardContent>
      </Card>
    </div>
  );
}

function SlackAccessRequestTable({ requests }: { requests: SlackAccessRequest[] }) {
  return (
    <ScrollPanel size="normal" className="border bg-background/35" data-testid="slack-access-requests-scroll">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Status</TableHead>
            <TableHead>Requester</TableHead>
            <TableHead>ServiceNow</TableHead>
            <TableHead>Request</TableHead>
            <TableHead>Updated</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {requests.length ? requests.map((request) => (
            <TableRow key={request.id}>
              <TableCell><StatusBadge status={request.status} /></TableCell>
              <TableCell>
                <span className="font-medium">{request.user_name || request.user_id || "-"}</span>
                <div className="text-xs text-muted-foreground">{request.channel_name || request.channel_id || "-"}</div>
              </TableCell>
              <TableCell>{request.servicenow_number || request.servicenow_sys_id || "-"}</TableCell>
              <TableCell>{slackRequestSummary(request)}</TableCell>
              <TableCell>{formatDate(request.updated_at)}</TableCell>
            </TableRow>
          )) : <EmptyTableRow colSpan={5} message="No Slack access requests." />}
        </TableBody>
      </Table>
    </ScrollPanel>
  );
}

function SlackTicketThreadTable({ threads }: { threads: SlackTicketThread[] }) {
  return (
    <ScrollPanel size="normal" className="border bg-background/35" data-testid="slack-ticket-threads-scroll">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Ticket</TableHead>
            <TableHead>Origin</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Channel</TableHead>
            <TableHead>Thread</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {threads.length ? threads.map((thread) => (
            <TableRow key={thread.id}>
              <TableCell className="font-medium">{thread.ticket_number || thread.servicenow_sys_id || "-"}</TableCell>
              <TableCell>{thread.origin || "-"}</TableCell>
              <TableCell><StatusBadge status={thread.latest_status || "unknown"} /></TableCell>
              <TableCell>{thread.channel_id || "-"}</TableCell>
              <TableCell>{thread.thread_ts || thread.parent_message_ts || "pending"}</TableCell>
            </TableRow>
          )) : <EmptyTableRow colSpan={5} message="No Slack ticket threads." />}
        </TableBody>
      </Table>
    </ScrollPanel>
  );
}

function SlackOutboxTable({ items }: { items: SlackOutboxItem[] }) {
  return (
    <ScrollPanel size="normal" className="border bg-background/35" data-testid="slack-outbox-scroll">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Status</TableHead>
            <TableHead>Operation</TableHead>
            <TableHead>Ticket</TableHead>
            <TableHead>Attempts</TableHead>
            <TableHead>Error</TableHead>
            <TableHead>Created</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.length ? items.map((item) => (
            <TableRow key={item.id}>
              <TableCell><StatusBadge status={item.status} /></TableCell>
              <TableCell>{item.operation}</TableCell>
              <TableCell>{item.ticket_number || "-"}</TableCell>
              <TableCell>{item.attempts}</TableCell>
              <TableCell className="max-w-[260px] truncate">{item.last_error || "-"}</TableCell>
              <TableCell>{formatDate(item.created_at)}</TableCell>
            </TableRow>
          )) : <EmptyTableRow colSpan={6} message="No Slack outbox items." />}
        </TableBody>
      </Table>
    </ScrollPanel>
  );
}

function FlowTraceView({
  lookup,
  onLookupChange,
  tickets,
  jobs,
  slackAccessRequests
}: {
  lookup: FlowTraceLookup;
  onLookupChange: (lookup: FlowTraceLookup) => void;
  tickets: ServiceNowTicket[];
  jobs: Job[];
  slackAccessRequests: SlackAccessRequest[];
}) {
  const latestTicket = tickets[0] ?? null;
  const sortedJobs = useMemo(
    () => [...jobs].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)),
    [jobs]
  );
  const sortedSlackRequests = useMemo(
    () => [...slackAccessRequests].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)),
    [slackAccessRequests]
  );
  const activeMode = lookup.value ? lookup.mode : "ticket";
  const activeValue = lookup.value || latestTicket?.number || "";
  const [draftMode, setDraftMode] = useState<FlowTraceLookupMode>(activeMode);
  const [draftValue, setDraftValue] = useState(activeValue);

  useEffect(() => {
    setDraftMode(activeMode);
    setDraftValue(activeValue);
  }, [activeMode, activeValue]);

  const trace = useQuery({
    queryKey: ["flow-trace", activeMode, activeValue],
    queryFn: () => fetchFlowTrace(activeMode, activeValue),
    enabled: Boolean(activeValue),
    retry: 1,
    refetchInterval: activeValue ? 7000 : false
  });

  function submitLookup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = draftValue.trim();
    if (!value) return;
    onLookupChange({ mode: draftMode, value });
  }

  function setShortcut(next: FlowTraceLookup) {
    onLookupChange(next);
    setDraftMode(next.mode);
    setDraftValue(next.value);
  }

  return (
    <div className="grid gap-4" data-testid="flow-trace-view">
      <Card>
        <CardHeader>
          <CardTitle>Flow Trace</CardTitle>
          <CardDescription>One request journey across origin, ServiceNow, bot execution, evidence, writeback, and Slack notifications.</CardDescription>
          <CardAction>{trace.isFetching ? <Badge variant="secondary">Refreshing</Badge> : <Badge variant="outline">Read only</Badge>}</CardAction>
        </CardHeader>
        <CardContent className="grid gap-3">
          <form className="grid gap-2 md:grid-cols-[170px_1fr_auto]" onSubmit={submitLookup}>
            <NativeSelect
              value={draftMode}
              onChange={(event) => setDraftMode(event.currentTarget.value as FlowTraceLookupMode)}
              aria-label="Flow trace lookup type"
            >
              <NativeSelectOption value="ticket">Ticket number</NativeSelectOption>
              <NativeSelectOption value="job">Job id</NativeSelectOption>
              <NativeSelectOption value="slack-request">Slack request id</NativeSelectOption>
            </NativeSelect>
            <Input
              value={draftValue}
              onChange={(event) => setDraftValue(event.currentTarget.value)}
              placeholder={flowTracePlaceholder(draftMode)}
              aria-label="Flow trace lookup value"
            />
            <Button type="submit" disabled={!draftValue.trim()}>
              <Activity data-icon="inline-start" />
              Trace
            </Button>
          </form>
          <div className="flex flex-wrap gap-2">
            {latestTicket ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => setShortcut({ mode: "ticket", value: latestTicket.number })}
              >
                Latest ticket {latestTicket.number}
              </Button>
            ) : null}
            {sortedJobs[0] ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => setShortcut({ mode: "job", value: sortedJobs[0].id })}
              >
                Latest job {shortId(sortedJobs[0].id)}
              </Button>
            ) : null}
            {sortedSlackRequests[0] ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => setShortcut({ mode: "slack-request", value: sortedSlackRequests[0].id })}
              >
                Latest Slack request {shortId(sortedSlackRequests[0].id)}
              </Button>
            ) : null}
          </div>
          <div className="text-xs text-muted-foreground" data-testid="flow-trace-active-lookup">
            {activeValue ? `Tracing by ${flowTraceModeLabel(activeMode)}: ${activeValue}` : "No ticket, job, or Slack request available yet."}
          </div>
        </CardContent>
      </Card>

      {!activeValue ? (
        <Card>
          <CardContent className="py-6 text-sm text-muted-foreground">No synced requests are available to trace yet.</CardContent>
        </Card>
      ) : trace.isLoading ? (
        <Skeleton className="h-96 w-full" />
      ) : trace.error ? (
        <Alert variant="destructive">
          <AlertTitle>Flow trace failed to load</AlertTitle>
          <AlertDescription>{errorMessage(trace.error)}</AlertDescription>
        </Alert>
      ) : trace.data ? (
        <FlowTraceContent trace={trace.data} />
      ) : null}
    </div>
  );
}

function FlowTraceContent({ trace }: { trace: FlowTrace }) {
  const ticketNumber = trace.servicenow_ticket?.number || String(trace.origin_summary.ticket_number ?? "");
  const jobStatusEntries = Object.entries(trace.origin_summary.job_statuses ?? {});

  return (
    <div className="grid gap-4">
      <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <Info label="Origin" value={String(trace.origin_summary.origin ?? "unknown")} />
        <Info label="Ticket" value={ticketNumber || "-"} />
        <Info label="Writeback" value={String(trace.writeback_outcome.status ?? "-")} />
        <Info label="Jobs" value={String(trace.jobs.length)} />
        <Info label="Evidence" value={String(trace.evidence.length)} />
      </section>

      <div className="grid gap-4 xl:grid-cols-[0.78fr_1.22fr]">
        <Card>
          <CardHeader>
            <CardTitle>Request Snapshot</CardTitle>
            <CardDescription>Correlated records for the currently traced request.</CardDescription>
            <CardAction>{trace.servicenow_ticket ? <StatusBadge status={trace.servicenow_ticket.status} /> : <Badge variant="outline">No ticket</Badge>}</CardAction>
          </CardHeader>
          <CardContent className="grid gap-4">
            <div className="grid gap-3 md:grid-cols-2">
              <Info label="ServiceNow" value={ticketNumber || "-"} />
              <Info label="Source" value={String(trace.origin_summary.origin ?? "-")} />
              <Info label="Ticket Status" value={trace.servicenow_ticket?.status ?? "-"} />
              <Info label="Writeback Status" value={String(trace.writeback_outcome.status ?? "-")} />
            </div>
            <div className="grid gap-2">
              <h3 className="text-sm font-medium">Job Statuses</h3>
              <div className="flex flex-wrap gap-2" data-testid="flow-trace-job-statuses">
                {jobStatusEntries.length ? jobStatusEntries.map(([jobId, status]) => (
                  <Badge key={jobId} variant="outline">{shortId(jobId)}: {String(status)}</Badge>
                )) : <Badge variant="outline">no jobs</Badge>}
              </div>
            </div>
            <MiniJobList title="Automation Jobs" jobs={trace.jobs} />
            <FlowTraceResultList trace={trace} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Request Journey</CardTitle>
            <CardDescription>Backend-owned timeline from ticket intake through notifications.</CardDescription>
            <CardAction><Badge variant="secondary">{trace.timeline.length} events</Badge></CardAction>
          </CardHeader>
          <CardContent className="min-h-0">
            <FlowTraceTimeline trace={trace} />
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1fr_1fr]">
        <Card>
          <CardHeader>
            <CardTitle>Evidence</CardTitle>
            <CardDescription>Artifacts uploaded by the bot for this request.</CardDescription>
            <CardAction><Badge variant="outline" data-testid="flow-trace-evidence-count">{trace.evidence.length} artifacts</Badge></CardAction>
          </CardHeader>
          <CardContent className="min-h-0">
            <FlowTraceEvidenceList artifacts={trace.evidence} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Slack & Writeback</CardTitle>
            <CardDescription>Notification delivery and system-of-record outcome.</CardDescription>
            <CardAction>{trace.slack_ticket_thread ? <StatusBadge status={trace.slack_ticket_thread.latest_status} /> : <Badge variant="outline">No Slack thread</Badge>}</CardAction>
          </CardHeader>
          <CardContent className="grid gap-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Info label="Slack Request" value={trace.slack_request?.id ? shortId(trace.slack_request.id) : "-"} />
              <Info label="Slack Outbox" value={`${trace.slack_outbox.length} items`} />
              <Info label="Thread" value={trace.slack_ticket_thread?.thread_ts || trace.slack_ticket_thread?.parent_message_ts || "-"} />
              <Info label="Last Error" value={String(trace.writeback_outcome.last_error || "-")} />
            </div>
            <QueueCounts title="slack_outbox_by_status" counts={countSlackOutboxStatuses(trace)} />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function FlowTraceTimeline({ trace }: { trace: FlowTrace }) {
  if (!trace.timeline.length) return <p className="text-sm text-muted-foreground">No trace events recorded.</p>;
  return (
    <ScrollPanel size="trace" className="border bg-background/35 p-2" data-testid="flow-trace-request-journey-scroll">
      <ol className="flex flex-col gap-2">
        {trace.timeline.map((event, index) => (
          <li
            key={`${event.source}-${event.ref_id}-${event.event_type}-${event.created_at}-${index}`}
            className="grid grid-cols-1 gap-2 rounded-lg border bg-muted/20 p-2 sm:grid-cols-[210px_1fr]"
            data-testid="flow-trace-timeline-row"
          >
            <div className="flex flex-col gap-1">
              <div className="flex flex-wrap gap-1">
                <Badge variant="outline">{event.source}</Badge>
                <StatusBadge status={event.event_type} />
              </div>
              <span className="text-xs text-muted-foreground">{formatDate(event.created_at)}</span>
            </div>
            <p className="min-w-0 text-sm">{event.message || event.event_type}</p>
          </li>
        ))}
      </ol>
    </ScrollPanel>
  );
}

function FlowTraceResultList({ trace }: { trace: FlowTrace }) {
  if (!trace.automation_results.length) return <p className="text-sm text-muted-foreground">No automation result yet.</p>;
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Automation Results</h3>
      <ScrollPanel size="compact" className="bg-background/20 pr-1">
        <div className="grid gap-2">
          {trace.automation_results.map((result) => (
            <div key={result.id} className="grid gap-2 rounded-lg border bg-muted/20 p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <StatusBadge status={result.final_status} />
                <span className="text-xs text-muted-foreground">{formatDate(result.created_at)}</span>
              </div>
              <p>{result.message || result.final_status}</p>
            </div>
          ))}
        </div>
      </ScrollPanel>
    </div>
  );
}

function FlowTraceEvidenceList({ artifacts }: { artifacts: FlowTraceEvidence[] }) {
  if (!artifacts.length) return <p className="text-sm text-muted-foreground">No evidence uploaded yet.</p>;
  return (
    <ScrollPanel size="normal" className="bg-background/20 pr-1" data-testid="flow-trace-evidence-list">
      <div className="grid gap-2">
        {artifacts.map((artifact) => (
          <a
            key={artifact.id}
            href={getJobEvidenceContentUrl(artifact.job_id, artifact.id)}
            target="_blank"
            rel="noreferrer"
            className="grid gap-1 rounded-lg border bg-muted/20 p-3 text-sm transition hover:border-primary hover:bg-accent"
          >
            <span className="font-medium">{artifact.label || artifact.file_name}</span>
            <span className="text-xs text-muted-foreground">{artifact.file_name} / {artifact.content_type} / {formatBytes(artifact.size_bytes)}</span>
          </a>
        ))}
      </div>
    </ScrollPanel>
  );
}

function QueuesWorkersView({
  workers,
  workerLoading,
  workerRefreshing,
  configured,
  pollSeconds,
  serviceNowIntakeQueue,
  serviceNowWritebackQueue,
  botJobQueue,
  slackOutboxCounts,
  slackRequestCounts
}: {
  workers: WorkerHealth[];
  workerLoading: boolean;
  workerRefreshing: boolean;
  configured: boolean;
  pollSeconds: number;
  serviceNowIntakeQueue: Record<string, number>;
  serviceNowWritebackQueue: Record<string, number>;
  botJobQueue: Record<string, number>;
  slackOutboxCounts: Record<string, number>;
  slackRequestCounts: Record<string, number>;
}) {
  if (workerLoading) return <Skeleton className="h-72 w-full" />;
  const onlineWorkers = workers.filter((worker) => ["online", "idle", "running"].includes(worker.status)).length;

  return (
    <div className="grid gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Queue Operations</CardTitle>
          <CardDescription>Postgres-backed logical queues and backend worker liveness.</CardDescription>
          <CardAction><LiveBadge refreshing={workerRefreshing} /></CardAction>
        </CardHeader>
        <CardContent className="grid gap-4 lg:grid-cols-[0.85fr_1.15fr]">
          <div className="grid gap-3 md:grid-cols-3">
            <Info label="Workers Online" value={`${onlineWorkers}/${workers.length}`} />
            <Info label="ServiceNow Poll" value={`${pollSeconds}s`} />
            <Info label="ServiceNow Config" value={configured ? "configured" : "missing_config"} />
          </div>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <QueueCounts
              title="service_now_intake"
              counts={serviceNowIntakeQueue}
              focusLabel="incoming"
              hiddenStatuses={SERVICE_NOW_TERMINAL_STATUSES}
              emptyLabel="no incoming work"
            />
            <QueueCounts
              title="service_now_writeback"
              counts={serviceNowWritebackQueue}
              focusLabel="pending"
              hiddenStatuses={SERVICE_NOW_WRITEBACK_TERMINAL_STATUSES}
              emptyLabel="no pending writeback"
            />
            <QueueCounts
              title="bot_job_queue"
              counts={botJobQueue}
              focusLabel="active"
              hiddenStatuses={BOT_JOB_TERMINAL_STATUSES}
              emptyLabel="no active jobs"
            />
            <QueueCounts title="slack_outbox" counts={slackOutboxCounts} />
          </div>
          <div className="lg:col-span-2">
            <QueueCounts title="slack_access_requests" counts={slackRequestCounts} />
          </div>
          <div className="lg:col-span-2">
            <ServiceNowActions configured={configured} />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Worker Health</CardTitle>
          <CardDescription>Current process heartbeat, last run, and last observed result.</CardDescription>
          <CardAction><Badge variant="secondary">{workers.length} registered</Badge></CardAction>
        </CardHeader>
        <CardContent>
          <WorkerHealthTable workers={workers} />
        </CardContent>
      </Card>
    </div>
  );
}

function WorkerHealthTable({ workers }: { workers: WorkerHealth[] }) {
  return (
    <ScrollPanel size="normal" className="border bg-background/35" data-testid="worker-health-scroll">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Status</TableHead>
            <TableHead>Worker</TableHead>
            <TableHead>Type</TableHead>
            <TableHead>Last Heartbeat</TableHead>
            <TableHead>Last Run</TableHead>
            <TableHead>Last Result</TableHead>
            <TableHead>Error</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {workers.length ? workers.map((worker) => (
            <TableRow key={worker.id}>
              <TableCell><StatusBadge status={worker.status} /></TableCell>
              <TableCell>
                <span className="font-medium">{worker.worker_name}</span>
                <div className="text-xs text-muted-foreground">{worker.hostname || "-"} / pid {worker.process_id || "-"}</div>
              </TableCell>
              <TableCell>{worker.worker_type}</TableCell>
              <TableCell>
                {formatOptionalDate(worker.last_heartbeat_at)}
                <div className="text-xs text-muted-foreground">{worker.stale_seconds}s stale</div>
              </TableCell>
              <TableCell>{formatOptionalDate(worker.last_completed_at || worker.last_started_at)}</TableCell>
              <TableCell className="max-w-[300px] truncate">{workerResultSummary(worker)}</TableCell>
              <TableCell className="max-w-[260px] truncate">{worker.last_error || "-"}</TableCell>
            </TableRow>
          )) : <EmptyTableRow colSpan={7} message="No backend worker heartbeat has been recorded yet." />}
        </TableBody>
      </Table>
    </ScrollPanel>
  );
}

function ServiceNowActions({ configured }: { configured: boolean }) {
  const testMutation = useMutation({
    mutationFn: testServiceNowConnection,
    onSuccess: (data) => {
      toast.success("ServiceNow connection passed", { description: `${data.message} Records seen: ${data.records_seen}.` });
    },
    onError: (error) => {
      toast.error("ServiceNow connection failed", { description: errorMessage(error) });
    }
  });

  return (
    <div className="flex flex-col gap-2 rounded-lg border bg-muted/20 p-3 sm:flex-row">
      <Button onClick={() => testMutation.mutate()} disabled={testMutation.isPending || !configured}>
        <Activity data-icon="inline-start" className={testMutation.isPending ? "animate-pulse" : undefined} />
        {testMutation.isPending ? "Testing" : "Test ServiceNow"}
      </Button>
    </div>
  );
}

function ServiceNowPanel({
  configured,
  instanceUrl,
  table,
  query,
  pollSeconds,
  serviceNowIntakeQueue,
  serviceNowWritebackQueue,
  botJobQueue
}: {
  configured: boolean;
  instanceUrl: string;
  table: string;
  query: string;
  pollSeconds: number;
  serviceNowIntakeQueue: Record<string, number>;
  serviceNowWritebackQueue: Record<string, number>;
  botJobQueue: Record<string, number>;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>ServiceNow Workers</CardTitle>
        <CardDescription>Intake polls every {pollSeconds}s; writeback runs separately after bot completion.</CardDescription>
        <CardAction><StatusBadge status={configured ? "configured" : "missing_config"} /></CardAction>
      </CardHeader>
      <CardContent className="grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
        <div className="grid gap-3 md:grid-cols-3">
          <Info label="Instance" value={instanceUrl || "Not configured"} />
          <Info label="Table" value={table || "incident"} />
          <Info label="Query" value={query || "Not configured"} />
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          <QueueCounts
            title="service_now_intake"
            counts={serviceNowIntakeQueue}
            focusLabel="incoming"
            hiddenStatuses={SERVICE_NOW_TERMINAL_STATUSES}
            emptyLabel="no incoming work"
          />
          <QueueCounts
            title="service_now_writeback"
            counts={serviceNowWritebackQueue}
            focusLabel="pending"
            hiddenStatuses={SERVICE_NOW_WRITEBACK_TERMINAL_STATUSES}
            emptyLabel="no pending writeback"
          />
          <QueueCounts
            title="bot_job_queue"
            counts={botJobQueue}
            focusLabel="active"
            hiddenStatuses={BOT_JOB_TERMINAL_STATUSES}
            emptyLabel="no active jobs"
          />
        </div>
        <div className="lg:col-span-2">
          <ServiceNowActions configured={configured} />
        </div>
      </CardContent>
    </Card>
  );
}

function ApplicationTable({
  applications,
  jobs,
  agents,
  loading,
  onOpen
}: {
  applications: Application[];
  jobs: Job[];
  agents: Agent[];
  loading: boolean;
  onOpen: (id: string) => void;
}) {
  if (loading) return <Skeleton className="h-32 w-full" />;

  return (
    <ScrollPanel size="normal" className="border bg-background/35" data-testid="applications-scroll">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Application</TableHead>
            <TableHead>Assigned Bot</TableHead>
            <TableHead>Runtime</TableHead>
            <TableHead>Recipes</TableHead>
            <TableHead>Recent Jobs</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {applications.length ? applications.map((app) => {
            const assignedBot = String(app.config?.assigned_bot ?? "payroll-bot-01");
            const bot = agents.find((agent) => agent.name === assignedBot);
            const appJobs = jobs.filter((job) => job.application_id === app.id);
            return (
              <SelectableRow key={app.id} label={`Open ${app.display_name}`} onSelect={() => onOpen(app.id)}>
                <TableCell className="font-medium">{app.display_name}<div className="text-xs text-muted-foreground">{app.app_key}</div></TableCell>
                <TableCell>{bot?.name ?? assignedBot}</TableCell>
                <TableCell>{app.runtime_type}</TableCell>
                <TableCell>{recipes(app).length}</TableCell>
                <TableCell>{appJobs.length}</TableCell>
              </SelectableRow>
            );
          }) : <EmptyTableRow colSpan={5} message="No applications registered." />}
        </TableBody>
      </Table>
    </ScrollPanel>
  );
}

function JobTable({
  jobs,
  lookup,
  loading,
  onOpen
}: {
  jobs: Job[];
  lookup: Lookup;
  loading: boolean;
  onOpen: (id: string) => void;
}) {
  if (loading) return <Skeleton className="h-36 w-full" />;

  return (
    <ScrollPanel size="large" className="border bg-background/35" data-testid="jobs-scroll">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Status</TableHead>
            <TableHead>Ticket</TableHead>
            <TableHead>Bot</TableHead>
            <TableHead>Recipe</TableHead>
            <TableHead>User</TableHead>
            <TableHead>Role</TableHead>
            <TableHead>Created</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {jobs.length ? jobs.map((job) => {
            const app = lookup.applications.get(job.application_id);
            return (
              <SelectableRow key={job.id} label={`Open job ${job.id}`} onSelect={() => onOpen(job.id)} data-testid="job-row">
                <TableCell><StatusBadge status={job.status} /></TableCell>
                <TableCell>{ticketLabel(job)}</TableCell>
                <TableCell>{botLabel(job, lookup, app)}</TableCell>
                <TableCell>{job.recipe_key}</TableCell>
                <TableCell>{String(job.user_ref.employee_id ?? "")}</TableCell>
                <TableCell>{String(job.entitlement_ref.role ?? "account")}</TableCell>
                <TableCell>{formatDate(job.created_at)}</TableCell>
              </SelectableRow>
            );
          }) : <EmptyTableRow colSpan={7} message="No automation jobs queued." />}
        </TableBody>
      </Table>
    </ScrollPanel>
  );
}

function BotsView({
  agents,
  jobs,
  applications,
  selectedBot,
  onSelect,
  loading
}: {
  agents: Agent[];
  jobs: Job[];
  applications: Application[];
  selectedBot: Agent | null;
  onSelect: (id: string) => void;
  loading: boolean;
}) {
  if (loading) return <Skeleton className="h-64 w-full" />;
  const appById = new Map(applications.map((app) => [app.id, app]));
  const selectedJobs = selectedBot ? jobs.filter((job) => botCanRun(selectedBot, job, appById.get(job.application_id))) : [];
  const claimed = selectedBot ? jobs.filter((job) => job.claimed_by_agent_id === selectedBot.id) : [];

  return (
    <div className="grid gap-4 lg:grid-cols-[0.82fr_1.18fr]">
      <Card>
        <CardHeader>
          <CardTitle>Bots</CardTitle>
          <CardDescription>Status, capabilities, and current queue match.</CardDescription>
        </CardHeader>
        <CardContent className="min-h-0">
          {agents.length ? (
            <ScrollPanel size="large" className="pr-1" data-testid="bots-scroll">
              <div className="flex flex-col gap-2">
                {agents.map((agent) => {
                  const matchingQueue = jobs.filter((job) => isQueueStatus(job.status) && botCanRun(agent, job, appById.get(job.application_id))).length;
                  const selected = selectedBot?.id === agent.id;
                  return (
                    <button
                      key={agent.id}
                      className="grid min-h-20 w-full grid-cols-[1fr_auto] gap-2 rounded-lg border bg-card px-3 py-2 text-left transition hover:bg-muted/50 data-[selected=true]:border-primary"
                      data-selected={selected}
                      onClick={() => onSelect(agent.id)}
                    >
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{agent.name}</span>
                        <span className="block truncate text-xs text-muted-foreground">{agent.hostname}</span>
                        <span className="mt-2 flex flex-wrap gap-1">
                          {agent.capabilities.map((capability) => <Badge key={capability} variant="outline">{capability}</Badge>)}
                        </span>
                      </span>
                      <span className="flex flex-col items-end gap-1">
                        <StatusBadge status={agent.status} />
                        <span className="text-xs text-muted-foreground">{matchingQueue} queued</span>
                      </span>
                    </button>
                  );
                })}
              </div>
            </ScrollPanel>
          ) : <p className="text-sm text-muted-foreground">No bots registered.</p>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{selectedBot?.name ?? "No bot selected"}</CardTitle>
          <CardDescription>Supported apps, recipes, live activity, and ticket-linked work.</CardDescription>
          <CardAction>{selectedBot ? <StatusBadge status={selectedBot.status} /> : <Badge variant="outline">No bot</Badge>}</CardAction>
        </CardHeader>
        <CardContent className="min-h-0 flex flex-col gap-4">
          {selectedBot ? (
            <>
              <div className="grid gap-3 md:grid-cols-3">
                <Info label="Last Seen" value={selectedBot.last_seen_at ? formatDate(selectedBot.last_seen_at) : "Never"} />
                <Info label="Supported Apps" value={selectedBot.supported_app_keys.length ? selectedBot.supported_app_keys.join(", ") : "*"} />
                <Info label="Supported Recipes" value={selectedBot.supported_recipe_keys.length ? selectedBot.supported_recipe_keys.join(", ") : "*"} />
              </div>
              <Separator />
              <MiniJobList title="Claimed Jobs" jobs={claimed} />
              <MiniJobList title="Matching Queue" jobs={selectedJobs.filter((job) => isQueueStatus(job.status))} />
              <MiniJobList title="Per-Ticket Logs" jobs={selectedJobs.slice(0, 8)} />
            </>
          ) : (
            <p className="text-sm text-muted-foreground">Register payroll-bot-01 to see queue matches.</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function ServiceNowTicketTable({
  tickets,
  allTickets,
  selectedTicketId,
  onSelect,
  loading,
  queueFilter,
  onQueueFilterChange
}: {
  tickets: ServiceNowTicket[];
  allTickets: ServiceNowTicket[];
  selectedTicketId: string | null;
  onSelect: (id: string) => void;
  loading: boolean;
  queueFilter: ServiceNowQueueFilter;
  onQueueFilterChange: (filter: ServiceNowQueueFilter) => void;
}) {
  if (loading) return <Skeleton className="h-36 w-full" />;
  const statusCounts = countTicketStatuses(allTickets);
  const statusOptions = Object.entries(statusCounts).sort(([a], [b]) => a.localeCompare(b));
  const visibleStatusOptions = queueFilter.mode === "incoming"
    ? statusOptions.filter(([status]) => !isTerminalServiceNowStatus(status))
    : statusOptions;
  const incomingCount = allTickets.filter(isIncomingServiceNowTicket).length;
  const terminalCount = allTickets.length - incomingCount;
  const terminalStatusNames = statusOptions
    .filter(([status]) => isTerminalServiceNowStatus(status))
    .map(([status]) => status)
    .join(", ");

  function toggleStatus(status: string) {
    const current = queueFilter.mode === "custom" ? queueFilter.statuses : [];
    if (current.includes(status)) {
      const next = current.filter((item) => item !== status);
      onQueueFilterChange(next.length ? { mode: "custom", statuses: next } : { mode: "all", statuses: [] });
      return;
    }
    onQueueFilterChange({ mode: "custom", statuses: [...current, status].sort() });
  }

  return (
    <div className="grid gap-3">
      <div className="grid gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium uppercase text-muted-foreground">Queue View</span>
          <Button
            type="button"
            variant={queueFilter.mode === "incoming" ? "default" : "outline"}
            onClick={() => onQueueFilterChange(DEFAULT_SERVICE_NOW_QUEUE_FILTER)}
          >
            Incoming
          </Button>
          <Badge variant="outline">{incomingCount} open</Badge>
          <Button
            type="button"
            variant={queueFilter.mode === "all" ? "default" : "outline"}
            onClick={() => onQueueFilterChange({ mode: "all", statuses: [] })}
          >
            All
          </Button>
          <Badge variant="outline">{terminalCount} hidden terminal</Badge>
        </div>
        <div
          className="flex flex-wrap items-center gap-2 rounded-lg border bg-muted/20 px-3 py-2 text-xs text-muted-foreground"
          data-testid="servicenow-queue-summary"
        >
          <Badge variant={queueFilter.mode === "incoming" ? "secondary" : "outline"}>
            {tickets.length} shown
          </Badge>
          <span>{serviceNowQueueFilterLabel(queueFilter)}</span>
          <span>Latest first by ServiceNow created time and incident number.</span>
          {queueFilter.mode === "incoming" && terminalCount ? (
            <span>Hidden terminal: {terminalStatusNames || "closed, escalated, parse_failed"}.</span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2" data-testid="servicenow-status-filters">
          <span className="text-xs font-medium uppercase text-muted-foreground">
            {queueFilter.mode === "incoming" ? "Incoming Statuses" : "Status Filter"}
          </span>
          {visibleStatusOptions.length ? visibleStatusOptions.map(([status, count]) => (
            <button
              key={status}
              type="button"
              className="inline-flex h-8 items-center gap-1 rounded-lg border bg-card px-2 text-xs font-medium transition hover:border-primary data-[selected=true]:border-primary data-[selected=true]:bg-primary/10"
              data-selected={queueFilter.mode === "custom" && queueFilter.statuses.includes(status)}
              onClick={() => toggleStatus(status)}
            >
              <span>{status}</span>
              <Badge variant="outline">{count}</Badge>
            </button>
          )) : <Badge variant="outline">none</Badge>}
        </div>
      </div>
      <ScrollPanel size="large" className="border bg-background/35" data-testid="servicenow-queue-scroll">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Number</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Writeback</TableHead>
              <TableHead>Parsed Request</TableHead>
              <TableHead>Jobs</TableHead>
              <TableHead>Created</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tickets.length ? tickets.map((ticket) => {
              const selected = ticket.id === selectedTicketId;
              return (
                <TableRow
                  key={ticket.id}
                  aria-selected={selected}
                  aria-label={`Select ticket ${ticket.number}`}
                  className="cursor-pointer focus-visible:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  data-testid="servicenow-ticket-row"
                  data-state={selected ? "selected" : undefined}
                  onClick={() => onSelect(ticket.id)}
                  onKeyDown={(event) => onSelectableRowKeyDown(event, () => onSelect(ticket.id))}
                  tabIndex={0}
                >
                  <TableCell className="font-medium">{ticket.number}</TableCell>
                  <TableCell><StatusBadge status={ticket.status} /></TableCell>
                  <TableCell><StatusBadge status={ticket.writeback_status} /></TableCell>
                  <TableCell>{parsedSummary(ticket)}</TableCell>
                  <TableCell>{ticket.created_job_ids.length}</TableCell>
                  <TableCell>{formatDate(ticket.created_at)}</TableCell>
                </TableRow>
              );
            }) : <EmptyTableRow colSpan={6} message={emptyServiceNowQueueMessage(queueFilter)} />}
          </TableBody>
        </Table>
      </ScrollPanel>
    </div>
  );
}
function ServiceNowTicketDetail({
  ticket,
  jobs,
  onOpenFlowTrace
}: {
  ticket: ServiceNowTicket | null;
  jobs: Job[];
  onOpenFlowTrace: (ticketNumber: string) => void;
}) {
  const events = useQuery({
    queryKey: ["servicenow-ticket-events", ticket?.id],
    queryFn: () => getServiceNowTicketEvents(ticket!.id),
    enabled: Boolean(ticket)
  });
  const createdJobs = ticket ? jobs.filter((job) => ticket.created_job_ids.includes(job.id)) : [];
  const requestRows = ticket ? parsedRequests(ticket) : [];
  const attachmentRows = ticket ? ticketAttachments(ticket) : [];
  const visibleEvents = (events.data ?? []).filter((event) => event.event_type !== "synced");

  return (
    <Card>
      <CardHeader>
        <CardTitle>Ticket Trace</CardTitle>
        <CardDescription>Parsed payload, created jobs, and writeback state.</CardDescription>
        <CardAction>{ticket ? <StatusBadge status={ticket.status} /> : <Badge variant="outline">No ticket</Badge>}</CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {ticket ? (
          <>
            <Button type="button" variant="outline" onClick={() => onOpenFlowTrace(ticket.number)}>
              <Activity data-icon="inline-start" />
              Open Flow Trace
            </Button>
            <div className="grid gap-3 md:grid-cols-2">
              <Info label="Number" value={ticket.number} />
              <Info label="Sys ID" value={ticket.sys_id} />
              <Info label="Requestor" value={ticket.requestor || "Unknown"} />
              <Info label="Writeback" value={ticket.writeback_status} />
            </div>
            {requestRows.length ? <RequestList requests={requestRows} /> : null}
            {attachmentRows.length ? <AttachmentList attachments={attachmentRows} /> : null}
            <RawJsonDetails title="Raw Parsed Payload" data={ticket.parsed_payload} />
            <MiniJobList title="Created Jobs" jobs={createdJobs} />
            <Timeline rows={visibleEvents.map(toTimelineRow)} />
          </>
        ) : (
          <p className="text-sm text-muted-foreground">No selected ticket.</p>
        )}
      </CardContent>
    </Card>
  );
}

function RequestList({ requests }: { requests: Array<Record<string, unknown>> }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Parsed Requests</h3>
      <ScrollPanel size="compact" className="bg-background/20 pr-1">
        <div className="grid gap-2">
          {requests.map((request, index) => (
            <div key={`${request.employee_id ?? index}-${request.attachment_row ?? index}`} className="grid gap-2 rounded-lg border bg-muted/20 p-3 text-sm md:grid-cols-[1fr_1fr_1fr_auto]">
              <Info label="Employee" value={String(request.employee_id ?? "")} />
              <Info label="Action" value={String(request.action ?? "")} />
              <Info label="Role" value={String(request.role ?? "account")} />
              <StatusBadge status={String(request.recipe_key ?? "recipe")} />
            </div>
          ))}
        </div>
      </ScrollPanel>
    </div>
  );
}

function AttachmentList({ attachments }: { attachments: Array<Record<string, unknown>> }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Request Attachments</h3>
      <ScrollPanel size="compact" className="bg-background/20 pr-1">
        <div className="grid gap-2">
          {attachments.map((attachment, index) => (
            <div key={String(attachment.sys_id ?? index)} className="grid grid-cols-[1fr_auto] items-center gap-2 rounded-lg border bg-muted/20 p-3 text-sm">
              <span className="min-w-0 truncate font-medium">{String(attachment.file_name ?? "attachment")}</span>
              <Badge variant="outline">{formatBytes(Number(attachment.size_bytes ?? 0))}</Badge>
            </div>
          ))}
        </div>
      </ScrollPanel>
    </div>
  );
}

function ApplicationDialog({
  application,
  jobs,
  agents,
  onOpenChange
}: {
  application: Application | null;
  jobs: Job[];
  agents: Agent[];
  onOpenChange: (open: boolean) => void;
}) {
  const appJobs = application ? jobs.filter((job) => job.application_id === application.id) : [];
  const assignedBotName = application ? String(application.config?.assigned_bot ?? "payroll-bot-01") : "";
  const assignedBot = agents.find((agent) => agent.name === assignedBotName);

  return (
    <Dialog open={Boolean(application)} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] overflow-y-auto sm:max-w-3xl">
        {application ? (
          <>
            <DialogHeader>
              <DialogTitle>{application.display_name}</DialogTitle>
              <DialogDescription>{application.app_key}</DialogDescription>
            </DialogHeader>
            <div className="grid gap-4">
              <div className="grid gap-3 md:grid-cols-3">
                <Info label="Assigned Bot" value={assignedBot?.name ?? assignedBotName} />
                <Info label="Runtime" value={application.runtime_type} />
                <Info label="Capability" value={application.required_capability} />
              </div>
              <KeyValue title="Capabilities" data={{ supported: application.config?.capabilities ?? [application.required_capability] }} />
              <RecipeList recipes={recipes(application)} />
              <MiniJobList title="Recent Jobs" jobs={appJobs.slice(0, 8)} />
            </div>
            <DialogFooter showCloseButton />
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

function JobDialog({
  job,
  lookup,
  onOpenFlowTrace,
  onOpenChange
}: {
  job: Job | null;
  lookup: Lookup;
  onOpenFlowTrace: (jobId: string) => void;
  onOpenChange: (open: boolean) => void;
}) {
  const events = useQuery({
    queryKey: ["job-events", job?.id],
    queryFn: () => getJobEvents(job!.id),
    enabled: Boolean(job)
  });
  const evidence = useQuery({
    queryKey: ["job-evidence", job?.id],
    queryFn: () => getJobEvidence(job!.id),
    enabled: Boolean(job)
  });
  const app = job ? lookup.applications.get(job.application_id) : undefined;

  return (
    <Dialog open={Boolean(job)} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] overflow-y-auto border-border bg-popover shadow-2xl ring-2 ring-border sm:max-w-5xl">
        {job ? (
          <>
            <DialogHeader>
              <DialogTitle>{ticketLabel(job)} / {job.recipe_key}</DialogTitle>
              <DialogDescription>{job.id}</DialogDescription>
            </DialogHeader>
            <div className="grid gap-4">
              <div className="grid gap-3 md:grid-cols-4">
                <Info label="Status" value={job.status} />
                <Info label="Bot" value={botLabel(job, lookup, app)} />
                <Info label="Employee" value={String(job.user_ref.employee_id ?? "")} />
                <Info label="Role" value={String(job.entitlement_ref.role ?? "account")} />
              </div>
              <div className="grid gap-3 md:grid-cols-3">
                <Info label="Application" value={app?.display_name ?? job.application_id} />
                <Info label="Attempts" value={`${job.attempts}/${job.max_attempts}`} />
                <Info label="Completed" value={job.completed_at ? formatDate(job.completed_at) : "Not complete"} />
              </div>
              <Button type="button" variant="outline" onClick={() => onOpenFlowTrace(job.id)}>
                <Activity data-icon="inline-start" />
                Open Flow Trace
              </Button>
              <KeyValue title="Source Ticket" data={job.source_ref} />
              <KeyValue title="Result Summary" data={job.result_summary} />
              <Timeline rows={(events.data ?? []).map(toTimelineRow)} />
              <EvidenceTable artifacts={evidence.data ?? []} loading={evidence.isLoading} />
            </div>
            <DialogFooter showCloseButton />
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

function RecipeList({ recipes }: { recipes: Array<Record<string, unknown>> }) {
  if (!recipes.length) return <p className="text-sm text-muted-foreground">No recipe metadata.</p>;
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Recipes</h3>
      <ScrollPanel size="compact" className="bg-background/20 pr-1">
        <div className="grid gap-2 md:grid-cols-2">
          {recipes.map((recipe) => (
            <div key={String(recipe.key)} className="rounded-lg border bg-muted/25 p-3">
              <div className="flex items-start justify-between gap-2">
                <span className="font-medium">{String(recipe.label ?? recipe.key)}</span>
                {recipe.requires_confirmation ? <Badge variant="secondary">CONFIRM</Badge> : <Badge variant="outline">standard</Badge>}
              </div>
              <p className="mt-1 text-xs text-muted-foreground">{String(recipe.key)}</p>
            </div>
          ))}
        </div>
      </ScrollPanel>
    </div>
  );
}

function EvidenceTable({ artifacts, loading }: { artifacts: EvidenceArtifact[]; loading: boolean }) {
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null);
  if (loading) return <Skeleton className="h-24 w-full" />;
  if (!artifacts.length) return <p className="text-sm text-muted-foreground">No evidence uploaded.</p>;
  const selectedIndex = Math.max(0, artifacts.findIndex((artifact) => artifact.id === selectedArtifactId));
  const selectedArtifact = artifacts[selectedIndex] ?? artifacts[0];
  const selectedUrl = getJobEvidenceContentUrl(selectedArtifact.job_id, selectedArtifact.id);
  const previousIndex = selectedIndex <= 0 ? artifacts.length - 1 : selectedIndex - 1;
  const nextIndex = selectedIndex >= artifacts.length - 1 ? 0 : selectedIndex + 1;

  return (
    <div className="grid gap-3">
      <h3 className="text-sm font-medium">Evidence</h3>
      <div className="overflow-hidden rounded-lg border bg-card shadow-sm">
        <div className="flex flex-col gap-3 border-b bg-muted px-3 py-2 md:flex-row md:items-center md:justify-between">
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{selectedArtifact.label || selectedArtifact.file_name}</p>
            <p className="text-xs text-muted-foreground">
              {selectedIndex + 1} of {artifacts.length} / {selectedArtifact.file_name} / {formatBytes(selectedArtifact.size_bytes)}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="icon"
              title="Previous evidence"
              onClick={() => setSelectedArtifactId(artifacts[previousIndex].id)}
            >
              <ChevronLeft />
            </Button>
            <Button
              type="button"
              variant="outline"
              size="icon"
              title="Next evidence"
              onClick={() => setSelectedArtifactId(artifacts[nextIndex].id)}
            >
              <ChevronRight />
            </Button>
            <a
              href={selectedUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-7 items-center gap-1 rounded-lg border border-border bg-card px-2.5 text-[0.8rem] font-medium shadow-sm transition hover:border-primary hover:bg-accent"
            >
              <ExternalLink data-icon="inline-start" className="size-3.5" />
              Open
            </a>
          </div>
        </div>
        <ArtifactPreview artifact={selectedArtifact} url={selectedUrl} />
        <div className="flex gap-2 overflow-x-auto border-t bg-muted/30 p-2">
          {artifacts.map((artifact, index) => (
            <button
              key={artifact.id}
              type="button"
              className="flex min-w-40 items-center gap-2 rounded-md border bg-background px-2 py-1.5 text-left text-xs transition hover:border-primary data-[selected=true]:border-primary data-[selected=true]:bg-primary/10"
              data-selected={artifact.id === selectedArtifact.id}
              onClick={() => setSelectedArtifactId(artifact.id)}
            >
              {artifact.content_type.startsWith("image/") ? <span className="size-2 rounded-full bg-emerald-600" /> : <FileText className="size-4 text-muted-foreground" />}
              <span className="min-w-0">
                <span className="block truncate font-medium">{artifact.label || `Artifact ${index + 1}`}</span>
                <span className="block truncate text-muted-foreground">{artifact.file_name}</span>
              </span>
            </button>
          ))}
        </div>
      </div>
      <ScrollPanel size="normal" className="border bg-background/35">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>File</TableHead>
              <TableHead>Label</TableHead>
              <TableHead>Size</TableHead>
              <TableHead>Type</TableHead>
              <TableHead>SHA-256</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {artifacts.map((artifact) => (
              <TableRow key={artifact.id}>
                <TableCell className="font-medium">{artifact.file_name}</TableCell>
                <TableCell>{artifact.label || "screenshot"}</TableCell>
                <TableCell>{formatBytes(artifact.size_bytes)}</TableCell>
                <TableCell>{artifact.content_type}</TableCell>
                <TableCell className="max-w-[220px] truncate">{artifact.sha256}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </ScrollPanel>
    </div>
  );
}

function ArtifactPreview({ artifact, url }: { artifact: EvidenceArtifact; url: string }) {
  if (artifact.content_type.startsWith("image/")) {
    return (
      <div className="bg-background p-3">
        <img
          src={url}
          alt={`Evidence ${artifact.label || artifact.file_name}`}
          className="max-h-[58vh] w-full rounded-md border bg-black object-contain"
          loading="lazy"
        />
      </div>
    );
  }

  if (artifact.content_type.startsWith("text/")) {
    return <TextArtifactPreview artifact={artifact} url={url} />;
  }

  return (
    <div className="flex min-h-52 flex-col items-center justify-center gap-2 bg-background p-6 text-center">
      <FileText className="size-8 text-muted-foreground" />
      <p className="text-sm font-medium">Preview unavailable</p>
      <p className="text-xs text-muted-foreground">{artifact.content_type}</p>
    </div>
  );
}

function TextArtifactPreview({ artifact, url }: { artifact: EvidenceArtifact; url: string }) {
  const text = useQuery({
    queryKey: ["evidence-text", artifact.id],
    queryFn: async () => {
      const response = await fetch(url);
      if (!response.ok) throw new Error(response.statusText);
      return response.text();
    }
  });

  if (text.isLoading) return <Skeleton className="h-64 w-full" />;
  if (text.error) return <p className="bg-background p-4 text-sm text-destructive">{errorMessage(text.error)}</p>;

  return (
    <pre className="max-h-[58vh] overflow-auto bg-[#101812] p-4 font-mono text-xs leading-5 text-[#d7ffd7]">
      {text.data}
    </pre>
  );
}

type TimelineRow = {
  id: string;
  type: string;
  message: string;
  at: string;
};

type CompactedTimelineRow = TimelineRow & {
  count: number;
  firstAt: string;
  lastAt: string;
};

function Timeline({ rows }: { rows: TimelineRow[] }) {
  const compactedRows = compactTimelineRows(rows);
  if (!compactedRows.length) return <p className="text-sm text-muted-foreground">No events recorded.</p>;

  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Timeline</h3>
      <ScrollPanel size="large" className="border bg-background/35 p-2">
        <ol className="flex flex-col gap-2">
          {compactedRows.map((row) => (
            <li
              key={row.id}
              className="grid grid-cols-1 gap-2 rounded-lg border bg-muted/20 p-2 sm:grid-cols-[180px_1fr] sm:gap-3"
              data-testid="timeline-row"
            >
              <div className="flex flex-col gap-1">
                <div className="flex flex-wrap gap-1">
                  <StatusBadge status={row.type} />
                  {row.count > 1 ? <Badge variant="outline" data-testid="timeline-repeat-count">x{row.count}</Badge> : null}
                </div>
                <span className="text-xs text-muted-foreground">{formatTimelineRange(row)}</span>
              </div>
              <p className="min-w-0 text-sm">{row.message || row.type}</p>
            </li>
          ))}
        </ol>
      </ScrollPanel>
    </div>
  );
}

function compactTimelineRows(rows: TimelineRow[]): CompactedTimelineRow[] {
  return rows.reduce<CompactedTimelineRow[]>((items, row) => {
    const previous = items[items.length - 1];
    if (previous && previous.type === row.type && previous.message === row.message) {
      previous.count += 1;
      previous.lastAt = row.at;
      return items;
    }
    items.push({ ...row, count: 1, firstAt: row.at, lastAt: row.at });
    return items;
  }, []);
}

function formatTimelineRange(row: CompactedTimelineRow) {
  if (row.count === 1 || row.firstAt === row.lastAt) return formatDate(row.at);
  return `${formatDate(row.firstAt)} - ${formatDate(row.lastAt)}`;
}

function MiniJobList({ title, jobs }: { title: string; jobs: Job[] }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">{title}</h3>
      {jobs.length ? (
        <ScrollPanel size="compact" className="bg-background/20 pr-1">
          <div className="grid gap-2">
            {jobs.map((job) => (
              <div key={job.id} className="grid grid-cols-[auto_1fr_auto] items-center gap-2 rounded-lg border bg-muted/20 p-2 text-sm">
                <StatusBadge status={job.status} />
                <span className="min-w-0 truncate">
                  {ticketLabel(job)} · {String(job.user_ref.employee_id ?? "")} · {job.recipe_key}
                </span>
                <span className="text-xs text-muted-foreground">{formatDate(job.created_at)}</span>
              </div>
            ))}
          </div>
        </ScrollPanel>
      ) : (
        <p className="text-sm text-muted-foreground">None.</p>
      )}
    </div>
  );
}

function LiveBadge({ refreshing }: { refreshing: boolean }) {
  if (refreshing) return <Badge variant="secondary">Refreshing</Badge>;
  return <Badge className="border-emerald-800 bg-emerald-700 text-white shadow-sm">Live</Badge>;
}

function HealthPill({ checking, error, status }: { checking: boolean; error: unknown; status: string }) {
  const healthy = !error && status.toLowerCase() === "ok";
  const label = healthy ? "Health ok" : checking ? "Checking health" : "Health down";
  const dotClass = healthy
    ? "bg-emerald-600 ring-2 ring-emerald-100"
    : checking
      ? "animate-pulse bg-amber-500"
      : "bg-destructive";

  return (
    <div
      className="inline-flex h-8 items-center gap-2 rounded-lg border border-border bg-card px-2.5 text-sm font-medium shadow-sm"
      title={error ? errorMessage(error) : "Backend health endpoint"}
    >
      <span className={`size-2.5 rounded-full ${dotClass}`} />
      <span>{label}</span>
    </div>
  );
}

function Metric({
  icon,
  label,
  value,
  description,
  testId
}: {
  icon: ReactNode;
  label: string;
  value: number;
  description?: string;
  testId?: string;
}) {
  return (
    <Card size="sm" className="bg-card/80 shadow-sm" data-testid={testId}>
      <CardContent className="flex items-center gap-3">
        <div className="text-primary">{icon}</div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm text-muted-foreground">{label}</p>
          <p className="text-2xl font-semibold">{value}</p>
          {description ? <p className="truncate text-xs text-muted-foreground">{description}</p> : null}
        </div>
      </CardContent>
    </Card>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-h-16 flex-col gap-1 rounded-lg border bg-muted/25 p-3">
      <span className="text-xs font-medium uppercase text-muted-foreground">{label}</span>
      <span className="break-words text-sm">{value}</span>
    </div>
  );
}

function QueueCounts({
  title,
  counts,
  focusLabel,
  hiddenStatuses = [],
  emptyLabel = "empty",
  hiddenLabel = "terminal hidden"
}: {
  title: string;
  counts: Record<string, number>;
  focusLabel?: string;
  hiddenStatuses?: string[];
  emptyLabel?: string;
  hiddenLabel?: string;
}) {
  const rows = Object.entries(counts).sort(([a], [b]) => a.localeCompare(b));
  const hidden = new Set(hiddenStatuses.map(normalizeStatus));
  const visibleRows = rows.filter(([status]) => !hidden.has(normalizeStatus(status)));
  const visibleCount = visibleRows.reduce((total, [, count]) => total + count, 0);
  const hiddenCount = rows.filter(([status]) => hidden.has(normalizeStatus(status))).reduce((total, [, count]) => total + count, 0);
  return (
    <div className="rounded-lg border bg-muted/20 p-3">
      <h3 className="text-sm font-medium">{title}</h3>
      <div className="mt-2 flex flex-wrap gap-2">
        {focusLabel ? <Badge variant={visibleCount ? "secondary" : "outline"}>{focusLabel}: {visibleCount}</Badge> : null}
        {visibleRows.length ? visibleRows.map(([status, count]) => (
          <Badge key={status} variant="outline">{status}: {count}</Badge>
        )) : null}
        {hiddenCount ? <Badge variant="outline">{hiddenLabel}: {hiddenCount}</Badge> : null}
        {!visibleRows.length && !hiddenCount && !focusLabel ? <Badge variant="outline">{emptyLabel}</Badge> : null}
        {!visibleRows.length && !hiddenCount && focusLabel ? <Badge variant="outline">{emptyLabel}</Badge> : null}
      </div>
    </div>
  );
}

type ScrollPanelSize = "compact" | "normal" | "large" | "trace";

const SCROLL_PANEL_SIZE_CLASS: Record<ScrollPanelSize, string> = {
  compact: "max-h-64",
  normal: "max-h-[min(34rem,58vh)]",
  large: "max-h-[min(42rem,64vh)]",
  trace: "max-h-[min(48rem,68vh)]"
};

function ScrollPanel({
  children,
  className = "",
  size = "normal",
  "data-testid": dataTestId
}: {
  children: ReactNode;
  className?: string;
  size?: ScrollPanelSize;
  "data-testid"?: string;
}) {
  return (
    <div
      className={`scroll-panel min-h-0 overflow-auto rounded-lg ${SCROLL_PANEL_SIZE_CLASS[size]} ${className}`.trim()}
      data-scroll-panel="true"
      data-testid={dataTestId}
    >
      {children}
    </div>
  );
}

function KeyValue({ title, data }: { title: string; data: Record<string, unknown> }) {
  const entries = Object.entries(data ?? {}).filter(([, value]) => value !== "" && value !== null && value !== undefined);
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">{title}</h3>
      {entries.length ? (
        <div className="grid gap-2 md:grid-cols-2">
          {entries.map(([key, value]) => (
            <Info key={key} label={key} value={formatValue(value)} />
          ))}
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">None.</p>
      )}
    </div>
  );
}

function RawJsonDetails({ title, data }: { title: string; data: Record<string, unknown> }) {
  const entries = Object.entries(data ?? {}).filter(([, value]) => value !== "" && value !== null && value !== undefined);
  if (!entries.length) return null;

  return (
    <details className="group rounded-lg border bg-muted/20 p-3 text-sm" data-testid="raw-json-details">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 [&::-webkit-details-marker]:hidden">
        <span className="font-medium">{title}</span>
        <div className="flex items-center gap-2">
          <Badge variant="outline">debug</Badge>
          <ChevronRight className="h-4 w-4 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden="true" />
        </div>
      </summary>
      <pre className="mt-3 max-h-72 overflow-auto rounded-lg border bg-background p-3 font-mono text-xs leading-5 text-muted-foreground">
        {JSON.stringify(data, null, 2)}
      </pre>
    </details>
  );
}

function SelectableRow({
  children,
  label,
  onSelect,
  "data-testid": dataTestId
}: {
  children: ReactNode;
  label: string;
  onSelect: () => void;
  "data-testid"?: string;
}) {
  return (
    <TableRow
      aria-label={label}
      className="cursor-pointer focus-visible:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      data-testid={dataTestId}
      onClick={onSelect}
      onKeyDown={(event) => onSelectableRowKeyDown(event, onSelect)}
      tabIndex={0}
    >
      {children}
    </TableRow>
  );
}

function EmptyTableRow({ colSpan, message }: { colSpan: number; message: string }) {
  return (
    <TableRow>
      <TableCell colSpan={colSpan} className="py-4 text-center text-muted-foreground">
        {message}
      </TableCell>
    </TableRow>
  );
}

function QueryErrorBanner({ errors }: { errors: Array<{ label: string; error: unknown }> }) {
  return (
    <Alert variant="destructive">
      <AlertTitle>Some dashboard data failed to load</AlertTitle>
      <AlertDescription>
        {errors.map((item) => `${item.label}: ${errorMessage(item.error)}`).join(" | ")}
      </AlertDescription>
    </Alert>
  );
}

function StatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  const variant =
    normalized.includes("error") || normalized.includes("dead") || normalized.includes("failed") || normalized.includes("missing") || normalized.includes("offline") || normalized.includes("disabled") || normalized.includes("degraded")
      ? "destructive"
      : normalized.includes("running") || normalized.includes("claimed") || normalized.includes("queued") || normalized.includes("pending") || normalized.includes("waiting") || normalized.includes("in_progress")
        ? "secondary"
      : normalized.includes("succeeded") || normalized.includes("closed") || normalized.includes("online") || normalized.includes("idle") || normalized.includes("configured")
          ? "default"
          : "outline";

  return <Badge variant={variant}>{status}</Badge>;
}

function onSelectableRowKeyDown(event: KeyboardEvent<HTMLTableRowElement>, action: () => void) {
  if (event.key !== "Enter" && event.key !== " ") return;
  event.preventDefault();
  action();
}

function toTimelineRow(event: JobEvent | { id: string; event_type: string; message: string; created_at: string }) {
  return {
    id: event.id,
    type: event.event_type,
    message: event.message,
    at: event.created_at
  };
}

function recipes(app: Application): Array<Record<string, unknown>> {
  const value = app.config?.recipes;
  return Array.isArray(value) ? value.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object") : [];
}

function queuedCount(jobs: Job[], applications: Application[]) {
  const visibleApplicationIds = new Set(applications.map((app) => app.id));
  return jobs.filter((job) => visibleApplicationIds.has(job.application_id) && isQueueStatus(job.status)).length;
}

function isVisibleApplication(app: Application) {
  return app.enabled && app.app_key !== "legacy_desktop_app";
}

function isActiveBot(agent: Agent) {
  if (agent.status === "disabled" || agent.status === "offline") return false;
  if (!agent.supported_app_keys.length && !agent.supported_recipe_keys.length) return false;
  if (!agent.last_seen_at) return false;
  return Date.now() - Date.parse(agent.last_seen_at) <= ACTIVE_BOT_STALE_MS;
}

function sortServiceNowTickets(tickets: ServiceNowTicket[]) {
  return [...tickets].sort((a, b) => {
    const timeDelta = serviceNowTicketCreatedMs(b) - serviceNowTicketCreatedMs(a);
    if (timeDelta !== 0) return timeDelta;
    const numberDelta = ticketSequence(b.number) - ticketSequence(a.number);
    if (numberDelta !== 0) return numberDelta;
    return Date.parse(b.created_at) - Date.parse(a.created_at);
  });
}

function filterServiceNowTickets(tickets: ServiceNowTicket[], queueFilter: ServiceNowQueueFilter) {
  if (queueFilter.mode === "all") return tickets;
  if (queueFilter.mode === "incoming") return tickets.filter(isIncomingServiceNowTicket);
  if (!queueFilter.statuses.length) return tickets;
  const selected = new Set(queueFilter.statuses.map(normalizeStatus));
  return tickets.filter((ticket) => selected.has(normalizeStatus(ticket.status)));
}

function countTicketStatuses(tickets: ServiceNowTicket[]) {
  return tickets.reduce<Record<string, number>>((counts, ticket) => {
    counts[ticket.status] = (counts[ticket.status] ?? 0) + 1;
    return counts;
  }, {});
}

function isIncomingServiceNowTicket(ticket: ServiceNowTicket) {
  return !isTerminalServiceNowStatus(ticket.status);
}

function isTerminalServiceNowStatus(status: string) {
  return SERVICE_NOW_TERMINAL_STATUS_SET.has(normalizeStatus(status));
}

function emptyServiceNowQueueMessage(queueFilter: ServiceNowQueueFilter) {
  if (queueFilter.mode === "incoming") return "No incoming ServiceNow tickets. Closed, escalated, and parse-failed tickets are hidden by this view.";
  if (queueFilter.mode === "custom") return "No tickets match the selected status filters.";
  return "No ServiceNow tickets synced.";
}

function fetchFlowTrace(mode: FlowTraceLookupMode, value: string) {
  if (mode === "job") return getFlowTraceByJob(value);
  if (mode === "slack-request") return getFlowTraceBySlackRequest(value);
  return getFlowTraceByTicket(value);
}

function flowTracePlaceholder(mode: FlowTraceLookupMode) {
  if (mode === "job") return "15bf9c2f-ca59-49aa-801a-c00ec843af29";
  if (mode === "slack-request") return "slack access request id";
  return "INC0010042";
}

function flowTraceModeLabel(mode: FlowTraceLookupMode) {
  if (mode === "job") return "job id";
  if (mode === "slack-request") return "Slack request id";
  return "ticket number";
}

function serviceNowQueueFilterLabel(queueFilter: ServiceNowQueueFilter) {
  if (queueFilter.mode === "incoming") return "Showing incoming work only.";
  if (queueFilter.mode === "all") return "Showing all synced ServiceNow history.";
  return `Showing selected statuses: ${queueFilter.statuses.join(", ")}.`;
}

function ticketSequence(number: string) {
  const match = number.match(/(\d+)$/);
  return match ? Number(match[1]) : 0;
}

function serviceNowTicketCreatedMs(ticket: ServiceNowTicket) {
  const raw = ticket.raw?.sys_created_on;
  const rawValue = readServiceNowRawValue(raw);
  const parsed = Date.parse(rawValue.replace(" ", "T"));
  if (!Number.isNaN(parsed)) return parsed;
  return Date.parse(ticket.created_at) || 0;
}

function readServiceNowRawValue(value: unknown) {
  if (value && typeof value === "object") {
    const record = value as Record<string, unknown>;
    return String(record.value ?? record.display_value ?? "");
  }
  return String(value ?? "");
}

function normalizeStatus(status: string) {
  return status.trim().toLowerCase();
}

function countSlackOutboxStatuses(trace: FlowTrace) {
  return trace.slack_outbox.reduce<Record<string, number>>((counts, item) => {
    counts[item.status] = (counts[item.status] ?? 0) + 1;
    return counts;
  }, {});
}

function shortId(value: string) {
  return value.length > 8 ? value.slice(0, 8) : value;
}

function usePersistentState<T>(key: string, defaultValue: T): [T, (value: T) => void] {
  const [state, setState] = useState<T>(() => readPersistentState(key, defaultValue));
  function setPersistentState(value: T) {
    setState(value);
    if (typeof window === "undefined") return;
    window.localStorage.setItem(key, JSON.stringify(value));
  }
  return [state, setPersistentState];
}

function readPersistentState<T>(key: string, defaultValue: T): T {
  if (typeof window === "undefined") return defaultValue;
  try {
    const value = window.localStorage.getItem(key);
    return value ? JSON.parse(value) as T : defaultValue;
  } catch {
    return defaultValue;
  }
}

function isQueueStatus(status: string) {
  return status === "queued" || status === "retry_scheduled";
}

function botCanRun(bot: Agent, job: Job, app: Application | undefined) {
  if (!app) return false;
  if (!bot.capabilities.includes(app.required_capability)) return false;
  const apps = bot.supported_app_keys ?? [];
  if (apps.length && !apps.includes("*") && !apps.includes(app.app_key)) return false;
  const recipes = bot.supported_recipe_keys ?? [];
  if (recipes.length && !recipes.includes("*") && !recipes.includes(job.recipe_key) && !recipes.includes(`${app.app_key}:*`)) return false;
  return !job.target_agent_id || job.target_agent_id === bot.id;
}

function ticketLabel(job: Job) {
  return String(job.source_ref.number ?? job.source_ref.sys_id ?? job.source_type ?? "manual");
}

function slackRequestSummary(request: SlackAccessRequest) {
  const payload = request.normalized_payload ?? {};
  const app = String(payload.app_key ?? "app");
  const action = String(payload.action ?? "action");
  const user = String(payload.employee_id ?? "user");
  const role = String(payload.role ?? "account");
  return `${app} ${action} ${role || "account"} for ${user}`;
}

function botLabel(job: Job, lookup: Lookup, app?: Application) {
  const direct = job.claimed_by_agent_id ? lookup.agents.get(job.claimed_by_agent_id)?.name : "";
  const target = job.target_agent_id ? lookup.agents.get(job.target_agent_id)?.name : "";
  return direct || target || String(app?.config?.assigned_bot ?? "unassigned");
}

function parsedSummary(ticket: ServiceNowTicket) {
  const requests = parsedRequests(ticket);
  const first = requests[0];
  if (!first) return ticket.short_description;
  const employee = first.employee_id ? String(first.employee_id) : "";
  const action = first.action ? String(first.action) : "";
  const role = first.role ? String(first.role) : "";
  const suffix = requests.length > 1 ? ` +${requests.length - 1}` : "";
  return ([employee, action, role].filter(Boolean).join(" / ") || ticket.short_description) + suffix;
}

function parsedRequests(ticket: ServiceNowTicket): Array<Record<string, unknown>> {
  const payload = ticket.parsed_payload ?? {};
  if (Array.isArray(payload.requests)) {
    return payload.requests.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object");
  }
  if (payload.employee_id || payload.action || payload.role) {
    return [payload];
  }
  return [];
}

function ticketAttachments(ticket: ServiceNowTicket): Array<Record<string, unknown>> {
  const value = ticket.raw?.attachments;
  return Array.isArray(value) ? value.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object") : [];
}

function formatDate(value: string) {
  return new Date(value).toLocaleString();
}

function formatOptionalDate(value: string | null) {
  return value ? formatDate(value) : "Never";
}

function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function workerResultSummary(worker: WorkerHealth) {
  const entries = Object.entries(worker.last_result ?? {}).filter(([, value]) => value !== "" && value !== null && value !== undefined);
  if (!entries.length) return "-";
  return entries.slice(0, 5).map(([key, value]) => `${key}: ${formatValue(value)}`).join(" | ");
}

function formatValue(value: unknown): string {
  if (Array.isArray(value)) return value.map(formatValue).join(", ");
  if (value && typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function errorMessage(error: unknown) {
  if (error instanceof Error) return error.message;
  return String(error ?? "Unknown error");
}
