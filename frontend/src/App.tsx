import { KeyboardEvent, ReactNode, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Bot,
  CheckCircle2,
  ClipboardList,
  Database,
  RefreshCw,
  ServerCog,
  TicketCheck
} from "lucide-react";
import { toast } from "sonner";

import {
  Agent,
  Application,
  EvidenceArtifact,
  getHealthStatus,
  getJobEvidence,
  getJobEvidenceContentUrl,
  getJobEvents,
  getServiceNowConnection,
  getServiceNowTicketEvents,
  getServiceNowWorkerStatus,
  Job,
  JobEvent,
  listAgents,
  listApplications,
  listJobs,
  listServiceNowTickets,
  runServiceNowWriteback,
  ServiceNowTicket,
  syncServiceNowTickets,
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

export function App() {
  const queryClient = useQueryClient();
  const applications = useQuery({ queryKey: ["applications"], queryFn: listApplications });
  const agents = useQuery({ queryKey: ["agents"], queryFn: listAgents });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: listJobs, refetchInterval: 5000 });
  const health = useQuery({ queryKey: ["health"], queryFn: getHealthStatus, refetchInterval: 5000, retry: 1 });
  const snowConnection = useQuery({ queryKey: ["servicenow-connection"], queryFn: getServiceNowConnection });
  const snowTickets = useQuery({ queryKey: ["servicenow-tickets"], queryFn: listServiceNowTickets, refetchInterval: 7000 });
  const workerStatus = useQuery({ queryKey: ["servicenow-worker-status"], queryFn: getServiceNowWorkerStatus, refetchInterval: 5000 });

  const [applicationDialogId, setApplicationDialogId] = useState<string | null>(null);
  const [jobDialogId, setJobDialogId] = useState<string | null>(null);
  const [selectedTicketId, setSelectedTicketId] = useState<string | null>(null);
  const [selectedBotId, setSelectedBotId] = useState<string | null>(null);

  const lookup = useMemo<Lookup>(() => ({
    applications: new Map((applications.data ?? []).map((app) => [app.id, app])),
    agents: new Map((agents.data ?? []).map((agent) => [agent.id, agent]))
  }), [applications.data, agents.data]);

  const selectedApplication = applicationDialogId
    ? applications.data?.find((app) => app.id === applicationDialogId) ?? null
    : null;
  const selectedJob = jobDialogId ? jobs.data?.find((job) => job.id === jobDialogId) ?? null : null;
  const selectedTicket = selectedTicketId
    ? snowTickets.data?.find((ticket) => ticket.id === selectedTicketId) ?? null
    : snowTickets.data?.[0] ?? null;
  const selectedBot = selectedBotId
    ? agents.data?.find((agent) => agent.id === selectedBotId) ?? null
    : agents.data?.[0] ?? null;

  const anyFetching =
    applications.isFetching ||
    agents.isFetching ||
    jobs.isFetching ||
    snowConnection.isFetching ||
    snowTickets.isFetching ||
    workerStatus.isFetching;
  const queryErrors = [
    { label: "Applications", error: applications.error },
    { label: "Bots", error: agents.error },
    { label: "Jobs", error: jobs.error },
    { label: "ServiceNow connection", error: snowConnection.error },
    { label: "ServiceNow tickets", error: snowTickets.error },
    { label: "Worker status", error: workerStatus.error }
  ].filter((item) => item.error);

  function refreshAll() {
    void queryClient.invalidateQueries();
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
          <Metric icon={<Database />} label="Applications" value={applications.data?.length ?? 0} />
          <Metric icon={<Bot />} label="Bots" value={agents.data?.length ?? 0} />
          <Metric icon={<TicketCheck />} label="ServiceNow" value={snowTickets.data?.length ?? 0} />
          <Metric icon={<ClipboardList />} label="Bot Queue" value={queuedCount(jobs.data ?? [])} />
          <Metric icon={<CheckCircle2 />} label="Completed" value={(jobs.data ?? []).filter((job) => Boolean(job.completed_at)).length} />
        </section>

        <Tabs defaultValue="servicenow">
          <TabsList>
            <TabsTrigger value="servicenow">ServiceNow</TabsTrigger>
            <TabsTrigger value="applications">Applications</TabsTrigger>
            <TabsTrigger value="jobs">Jobs</TabsTrigger>
            <TabsTrigger value="bots">Bots</TabsTrigger>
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
                  <CardTitle>service_now_queue</CardTitle>
                  <CardDescription>Incidents discovered, parsed, queued, and written back.</CardDescription>
                  <CardAction><LiveBadge refreshing={snowTickets.isFetching} /></CardAction>
                </CardHeader>
                <CardContent>
                  <ServiceNowTicketTable
                    tickets={snowTickets.data ?? []}
                    selectedTicketId={selectedTicket?.id ?? null}
                    onSelect={setSelectedTicketId}
                    loading={snowTickets.isLoading}
                  />
                </CardContent>
              </Card>
              <ServiceNowTicketDetail ticket={selectedTicket} jobs={jobs.data ?? []} />
            </div>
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
                  applications={applications.data ?? []}
                  jobs={jobs.data ?? []}
                  agents={agents.data ?? []}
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
                  jobs={jobs.data ?? []}
                  lookup={lookup}
                  loading={jobs.isLoading}
                  onOpen={setJobDialogId}
                />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="bots">
            <BotsView
              agents={agents.data ?? []}
              jobs={jobs.data ?? []}
              applications={applications.data ?? []}
              selectedBot={selectedBot}
              onSelect={setSelectedBotId}
              loading={agents.isLoading}
            />
          </TabsContent>
        </Tabs>
      </main>

      <ApplicationDialog
        application={selectedApplication}
        jobs={jobs.data ?? []}
        agents={agents.data ?? []}
        onOpenChange={(open) => {
          if (!open) setApplicationDialogId(null);
        }}
      />
      <JobDialog
        job={selectedJob}
        lookup={lookup}
        onOpenChange={(open) => {
          if (!open) setJobDialogId(null);
        }}
      />
      <Toaster theme="light" position="top-center" richColors closeButton />
    </>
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
  const queryClient = useQueryClient();
  const testMutation = useMutation({
    mutationFn: testServiceNowConnection,
    onSuccess: (data) => {
      toast.success("ServiceNow connection passed", { description: `${data.message} Records seen: ${data.records_seen}.` });
    },
    onError: (error) => {
      toast.error("ServiceNow connection failed", { description: errorMessage(error) });
    }
  });
  const syncMutation = useMutation({
    mutationFn: syncServiceNowTickets,
    onSuccess: (data) => {
      toast.success("ServiceNow intake complete", {
        description: `Fetched ${data.fetched}; parsed ${data.parsed}; queued ${data.queued}.`
      });
    },
    onError: (error) => {
      toast.error("ServiceNow sync failed", { description: errorMessage(error) });
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["servicenow-tickets"] });
      void queryClient.invalidateQueries({ queryKey: ["servicenow-worker-status"] });
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    }
  });
  const writebackMutation = useMutation({
    mutationFn: runServiceNowWriteback,
    onSuccess: (data) => {
      toast.success("ServiceNow writeback complete", {
        description: `Processed ${data.writebacks} upstream update(s).`
      });
    },
    onError: (error) => {
      toast.error("ServiceNow writeback failed", { description: errorMessage(error) });
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["servicenow-tickets"] });
      void queryClient.invalidateQueries({ queryKey: ["servicenow-worker-status"] });
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    }
  });
  const busy = testMutation.isPending || syncMutation.isPending || writebackMutation.isPending;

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
          <QueueCounts title="service_now_intake" counts={serviceNowIntakeQueue} />
          <QueueCounts title="service_now_writeback" counts={serviceNowWritebackQueue} />
          <QueueCounts title="bot_job_queue" counts={botJobQueue} />
        </div>
        <div className="flex flex-col gap-2 sm:flex-row lg:col-span-2">
          <Button onClick={() => testMutation.mutate()} disabled={busy || !configured}>
            <Activity data-icon="inline-start" className={testMutation.isPending ? "animate-pulse" : undefined} />
            {testMutation.isPending ? "Testing" : "Test"}
          </Button>
          <Button onClick={() => syncMutation.mutate()} disabled={busy || !configured} variant="outline">
            <RefreshCw data-icon="inline-start" className={syncMutation.isPending ? "animate-spin" : undefined} />
            {syncMutation.isPending ? "Running Intake" : "Run Intake"}
          </Button>
          <Button onClick={() => writebackMutation.mutate()} disabled={busy || !configured} variant="outline">
            <RefreshCw data-icon="inline-start" className={writebackMutation.isPending ? "animate-spin" : undefined} />
            {writebackMutation.isPending ? "Running Writeback" : "Run Writeback"}
          </Button>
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
            <SelectableRow key={job.id} label={`Open job ${job.id}`} onSelect={() => onOpen(job.id)}>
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
        <CardContent className="flex flex-col gap-2">
          {agents.length ? agents.map((agent) => {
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
          }) : <p className="text-sm text-muted-foreground">No bots registered.</p>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{selectedBot?.name ?? "No bot selected"}</CardTitle>
          <CardDescription>Supported apps, recipes, live activity, and ticket-linked work.</CardDescription>
          <CardAction>{selectedBot ? <StatusBadge status={selectedBot.status} /> : <Badge variant="outline">No bot</Badge>}</CardAction>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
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
  selectedTicketId,
  onSelect,
  loading
}: {
  tickets: ServiceNowTicket[];
  selectedTicketId: string | null;
  onSelect: (id: string) => void;
  loading: boolean;
}) {
  if (loading) return <Skeleton className="h-36 w-full" />;

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Number</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Writeback</TableHead>
          <TableHead>Parsed Request</TableHead>
          <TableHead>Jobs</TableHead>
          <TableHead>Last Seen</TableHead>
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
              <TableCell>{formatDate(ticket.last_seen_at)}</TableCell>
            </TableRow>
          );
        }) : <EmptyTableRow colSpan={6} message="No ServiceNow tickets synced." />}
      </TableBody>
    </Table>
  );
}

function ServiceNowTicketDetail({ ticket, jobs }: { ticket: ServiceNowTicket | null; jobs: Job[] }) {
  const events = useQuery({
    queryKey: ["servicenow-ticket-events", ticket?.id],
    queryFn: () => getServiceNowTicketEvents(ticket!.id),
    enabled: Boolean(ticket)
  });
  const createdJobs = ticket ? jobs.filter((job) => ticket.created_job_ids.includes(job.id)) : [];
  const requestRows = ticket ? parsedRequests(ticket) : [];
  const attachmentRows = ticket ? ticketAttachments(ticket) : [];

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
            <div className="grid gap-3 md:grid-cols-2">
              <Info label="Number" value={ticket.number} />
              <Info label="Sys ID" value={ticket.sys_id} />
              <Info label="Requestor" value={ticket.requestor || "Unknown"} />
              <Info label="Writeback" value={ticket.writeback_status} />
            </div>
            {requestRows.length ? <RequestList requests={requestRows} /> : null}
            {attachmentRows.length ? <AttachmentList attachments={attachmentRows} /> : null}
            <KeyValue title="Parsed Request" data={ticket.parsed_payload} />
            <MiniJobList title="Created Jobs" jobs={createdJobs} />
            <Timeline rows={(events.data ?? []).map(toTimelineRow)} />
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
    </div>
  );
}

function AttachmentList({ attachments }: { attachments: Array<Record<string, unknown>> }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Request Attachments</h3>
      <div className="grid gap-2">
        {attachments.map((attachment, index) => (
          <div key={String(attachment.sys_id ?? index)} className="grid grid-cols-[1fr_auto] items-center gap-2 rounded-lg border bg-muted/20 p-3 text-sm">
            <span className="min-w-0 truncate font-medium">{String(attachment.file_name ?? "attachment")}</span>
            <Badge variant="outline">{formatBytes(Number(attachment.size_bytes ?? 0))}</Badge>
          </div>
        ))}
      </div>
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
  onOpenChange
}: {
  job: Job | null;
  lookup: Lookup;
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
    </div>
  );
}

function EvidenceTable({ artifacts, loading }: { artifacts: EvidenceArtifact[]; loading: boolean }) {
  if (loading) return <Skeleton className="h-24 w-full" />;
  if (!artifacts.length) return <p className="text-sm text-muted-foreground">No evidence uploaded.</p>;
  const imageArtifacts = artifacts.filter((artifact) => artifact.content_type.startsWith("image/"));

  return (
    <div className="grid gap-3">
      <h3 className="text-sm font-medium">Evidence</h3>
      {imageArtifacts.length ? (
        <div className="grid gap-3 md:grid-cols-2">
          {imageArtifacts.map((artifact) => {
            const imageUrl = getJobEvidenceContentUrl(artifact.job_id, artifact.id);
            return (
              <a
                key={artifact.id}
                href={imageUrl}
                target="_blank"
                rel="noreferrer"
                className="group overflow-hidden rounded-lg border bg-card shadow-sm transition hover:border-primary"
              >
                <div className="flex items-center justify-between gap-3 border-b bg-muted px-3 py-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{artifact.file_name}</p>
                    <p className="text-xs text-muted-foreground">{artifact.label || "screenshot"} / {formatBytes(artifact.size_bytes)}</p>
                  </div>
                  <Badge variant="outline">open</Badge>
                </div>
                <div className="bg-background p-2">
                  <img
                    src={imageUrl}
                    alt={`Evidence screenshot ${artifact.file_name}`}
                    className="aspect-video w-full rounded-md border object-contain"
                    loading="lazy"
                  />
                </div>
              </a>
            );
          })}
        </div>
      ) : null}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>File</TableHead>
            <TableHead>Label</TableHead>
            <TableHead>Size</TableHead>
            <TableHead>SHA-256</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {artifacts.map((artifact) => (
            <TableRow key={artifact.id}>
              <TableCell className="font-medium">{artifact.file_name}</TableCell>
              <TableCell>{artifact.label || "screenshot"}</TableCell>
              <TableCell>{formatBytes(artifact.size_bytes)}</TableCell>
              <TableCell className="max-w-[220px] truncate">{artifact.sha256}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function Timeline({ rows }: { rows: Array<{ id: string; type: string; message: string; at: string }> }) {
  if (!rows.length) return <p className="text-sm text-muted-foreground">No events recorded.</p>;

  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Timeline</h3>
      <ol className="flex flex-col gap-2">
        {rows.map((row) => (
          <li key={row.id} className="grid grid-cols-[128px_1fr] gap-3 rounded-lg border bg-muted/20 p-2">
            <div className="flex flex-col gap-1">
              <StatusBadge status={row.type} />
              <span className="text-xs text-muted-foreground">{formatDate(row.at)}</span>
            </div>
            <p className="text-sm">{row.message || row.type}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function MiniJobList({ title, jobs }: { title: string; jobs: Job[] }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">{title}</h3>
      {jobs.length ? (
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

function Metric({ icon, label, value }: { icon: ReactNode; label: string; value: number }) {
  return (
    <Card size="sm" className="bg-card/80 shadow-sm">
      <CardContent className="flex items-center gap-3">
        <div className="text-primary">{icon}</div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm text-muted-foreground">{label}</p>
          <p className="text-2xl font-semibold">{value}</p>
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

function QueueCounts({ title, counts }: { title: string; counts: Record<string, number> }) {
  const rows = Object.entries(counts).sort(([a], [b]) => a.localeCompare(b));
  return (
    <div className="rounded-lg border bg-muted/20 p-3">
      <h3 className="text-sm font-medium">{title}</h3>
      <div className="mt-2 flex flex-wrap gap-2">
        {rows.length ? rows.map(([status, count]) => (
          <Badge key={status} variant="outline">{status}: {count}</Badge>
        )) : <Badge variant="outline">empty</Badge>}
      </div>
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

function SelectableRow({ children, label, onSelect }: { children: ReactNode; label: string; onSelect: () => void }) {
  return (
    <TableRow
      aria-label={label}
      className="cursor-pointer focus-visible:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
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
    normalized.includes("error") || normalized.includes("dead") || normalized.includes("failed") || normalized.includes("missing")
      ? "destructive"
      : normalized.includes("running") || normalized.includes("claimed") || normalized.includes("queued") || normalized.includes("pending") || normalized.includes("waiting") || normalized.includes("in_progress")
        ? "secondary"
      : normalized.includes("succeeded") || normalized.includes("closed") || normalized.includes("online") || normalized.includes("configured")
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

function queuedCount(jobs: Job[]) {
  return jobs.filter((job) => isQueueStatus(job.status)).length;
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

function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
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
