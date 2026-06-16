import { FormEvent, ReactNode, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  CheckCircle2,
  ClipboardList,
  Database,
  MonitorCog,
  Plus,
  RefreshCw,
  ServerCog,
  TicketCheck
} from "lucide-react";

import {
  Application,
  createApplication,
  createJob,
  getJobEvidence,
  getJobEvents,
  getServiceNowConnection,
  getServiceNowTicketEvents,
  Job,
  listAgents,
  listApplications,
  listJobs,
  listServiceNowTickets,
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
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export function App() {
  const queryClient = useQueryClient();
  const applications = useQuery({ queryKey: ["applications"], queryFn: listApplications });
  const agents = useQuery({ queryKey: ["agents"], queryFn: listAgents });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: listJobs });
  const snowConnection = useQuery({ queryKey: ["servicenow-connection"], queryFn: getServiceNowConnection });
  const snowTickets = useQuery({ queryKey: ["servicenow-tickets"], queryFn: listServiceNowTickets });
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [selectedTicketId, setSelectedTicketId] = useState<string | null>(null);

  const selectedJob = useMemo(
    () => jobs.data?.find((job) => job.id === selectedJobId) ?? jobs.data?.[0] ?? null,
    [jobs.data, selectedJobId]
  );
  const selectedTicket = useMemo(
    () => snowTickets.data?.find((ticket) => ticket.id === selectedTicketId) ?? snowTickets.data?.[0] ?? null,
    [snowTickets.data, selectedTicketId]
  );

  function refreshAll() {
    void queryClient.invalidateQueries();
  }

  return (
    <main className="mx-auto flex w-[min(1480px,calc(100vw-32px))] flex-col gap-4 py-6">
      <header className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div className="flex flex-col gap-1">
          <h1 className="font-heading text-3xl font-semibold tracking-normal">Access Automation Platform</h1>
          <p className="text-sm text-muted-foreground">
            ServiceNow intake, agent execution, job evidence, and non-connected app automation.
          </p>
        </div>
        <Button onClick={refreshAll} variant="outline">
          <RefreshCw data-icon="inline-start" />
          Refresh
        </Button>
      </header>

      <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <Metric icon={<Database />} label="Applications" value={applications.data?.length ?? 0} />
        <Metric icon={<ServerCog />} label="Agents" value={agents.data?.length ?? 0} />
        <Metric icon={<TicketCheck />} label="ServiceNow Tickets" value={snowTickets.data?.length ?? 0} />
        <Metric icon={<ClipboardList />} label="Jobs" value={jobs.data?.length ?? 0} />
        <Metric
          icon={<CheckCircle2 />}
          label="Completed"
          value={jobs.data?.filter((job) => Boolean(job.completed_at)).length ?? 0}
        />
      </section>

      <Tabs defaultValue="servicenow">
        <TabsList>
          <TabsTrigger value="servicenow">ServiceNow</TabsTrigger>
          <TabsTrigger value="automation">Automation</TabsTrigger>
          <TabsTrigger value="agents">Agents</TabsTrigger>
        </TabsList>

        <TabsContent value="servicenow" className="grid gap-4">
          <ServiceNowPanel
            configured={snowConnection.data?.configured ?? false}
            instanceUrl={snowConnection.data?.instance_url ?? ""}
            table={snowConnection.data?.table ?? ""}
            query={snowConnection.data?.assignment_query ?? ""}
          />
          <div className="grid gap-4 xl:grid-cols-[1.2fr_0.8fr]">
            <Card>
              <CardHeader>
                <CardTitle>ServiceNow Tickets</CardTitle>
                <CardDescription>Tickets discovered by the backend polling adapter.</CardDescription>
                <CardAction>
                  {snowTickets.isFetching ? <Badge variant="secondary">Refreshing</Badge> : <Badge variant="outline">Cached</Badge>}
                </CardAction>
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
            <ServiceNowTicketDetail ticket={selectedTicket} />
          </div>
        </TabsContent>

        <TabsContent value="automation" className="grid gap-4">
          <div className="grid gap-4 xl:grid-cols-[1.2fr_0.8fr]">
            <Card>
              <CardHeader>
                <CardTitle>Applications</CardTitle>
                <CardDescription>Target systems and their required runtime capabilities.</CardDescription>
                <CardAction><MonitorCog /></CardAction>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <ApplicationForm onCreated={refreshAll} />
                <ApplicationTable applications={applications.data ?? []} loading={applications.isLoading} />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Queue Manual Job</CardTitle>
                <CardDescription>Useful for validating the agent loop without waiting for intake.</CardDescription>
                <CardAction><Plus /></CardAction>
              </CardHeader>
              <CardContent>
                <JobForm applications={applications.data ?? []} onCreated={refreshAll} />
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Jobs</CardTitle>
              <CardDescription>One job equals one user, one app, one entitlement, and one action.</CardDescription>
              <CardAction>{jobs.isFetching ? <Badge variant="secondary">Refreshing</Badge> : <Badge variant="outline">Live</Badge>}</CardAction>
            </CardHeader>
            <CardContent>
              <JobTable jobs={jobs.data ?? []} selectedJobId={selectedJob?.id ?? null} onSelect={setSelectedJobId} loading={jobs.isLoading} />
            </CardContent>
          </Card>

          <JobDetail job={selectedJob} />
        </TabsContent>

        <TabsContent value="agents">
          <Card>
            <CardHeader>
              <CardTitle>Automation Agents</CardTitle>
              <CardDescription>Workers that claim jobs by runtime capability.</CardDescription>
              <CardAction>
                <Badge variant="secondary">{agents.data?.filter((agent) => agent.status === "online").length ?? 0} online</Badge>
              </CardAction>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead>Host</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Capabilities</TableHead>
                    <TableHead>Last Seen</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(agents.data ?? []).map((agent) => (
                    <TableRow key={agent.id}>
                      <TableCell className="font-medium">{agent.name}</TableCell>
                      <TableCell>{agent.hostname}</TableCell>
                      <TableCell><StatusBadge status={agent.status} /></TableCell>
                      <TableCell>{agent.capabilities.join(", ")}</TableCell>
                      <TableCell>{agent.last_seen_at ? new Date(agent.last_seen_at).toLocaleString() : "Never"}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </main>
  );
}

function Metric({ icon, label, value }: { icon: ReactNode; label: string; value: number }) {
  return (
    <Card size="sm">
      <CardContent className="flex items-center gap-3">
        <div className="text-muted-foreground">{icon}</div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm text-muted-foreground">{label}</p>
          <p className="text-2xl font-semibold">{value}</p>
        </div>
      </CardContent>
    </Card>
  );
}

function ServiceNowPanel({
  configured,
  instanceUrl,
  table,
  query
}: {
  configured: boolean;
  instanceUrl: string;
  table: string;
  query: string;
}) {
  const queryClient = useQueryClient();
  const testMutation = useMutation({ mutationFn: testServiceNowConnection });
  const syncMutation = useMutation({
    mutationFn: syncServiceNowTickets,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["servicenow-tickets"] });
    }
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>ServiceNow Connection</CardTitle>
        <CardDescription>Uses the same PDI credentials as the existing ServiceNow CLI.</CardDescription>
        <CardAction><StatusBadge status={configured ? "configured" : "missing_config"} /></CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="grid gap-3 md:grid-cols-3">
          <Info label="Instance" value={instanceUrl || "Not configured"} />
          <Info label="Table" value={table || "Not configured"} />
          <Info label="Query" value={query || "Not configured"} />
        </div>
        <div className="flex flex-col gap-2 md:flex-row">
          <Button onClick={() => testMutation.mutate()} disabled={testMutation.isPending || !configured}>
            <Activity data-icon="inline-start" />
            Test Connection
          </Button>
          <Button onClick={() => syncMutation.mutate()} disabled={syncMutation.isPending || !configured} variant="outline">
            <RefreshCw data-icon="inline-start" />
            Sync Tickets
          </Button>
        </div>
        {testMutation.data ? (
          <Alert>
            <AlertTitle>Connection test</AlertTitle>
            <AlertDescription>{testMutation.data.message}</AlertDescription>
          </Alert>
        ) : null}
        {syncMutation.data ? (
          <Alert>
            <AlertTitle>Ticket sync</AlertTitle>
            <AlertDescription>{syncMutation.data.message}</AlertDescription>
          </Alert>
        ) : null}
        {testMutation.error || syncMutation.error ? (
          <Alert variant="destructive">
            <AlertTitle>ServiceNow request failed</AlertTitle>
            <AlertDescription>{String((testMutation.error ?? syncMutation.error)?.message)}</AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-h-16 flex-col gap-1 rounded-lg border bg-muted/30 p-3">
      <span className="text-xs font-medium uppercase text-muted-foreground">{label}</span>
      <span className="break-words text-sm">{value}</span>
    </div>
  );
}

function ApplicationForm({ onCreated }: { onCreated: () => void }) {
  const mutation = useMutation({
    mutationFn: createApplication,
    onSuccess: onCreated
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    mutation.mutate({
      app_key: String(form.get("app_key")),
      display_name: String(form.get("display_name")),
      runtime_type: "desktop_fla_ui",
      required_capability: "desktop_fla_ui",
      active_recipe: String(form.get("active_recipe"))
    });
    event.currentTarget.reset();
  }

  return (
    <form onSubmit={submit}>
      <FieldGroup className="grid gap-3 lg:grid-cols-[1fr_1fr_1fr_auto]">
        <Field>
          <FieldLabel htmlFor="app_key">App Key</FieldLabel>
          <Input id="app_key" name="app_key" placeholder="legacy_desktop_app" required />
        </Field>
        <Field>
          <FieldLabel htmlFor="display_name">Display Name</FieldLabel>
          <Input id="display_name" name="display_name" placeholder="Legacy Desktop App" required />
        </Field>
        <Field>
          <FieldLabel htmlFor="active_recipe">Recipe</FieldLabel>
          <Input id="active_recipe" name="active_recipe" placeholder="legacy-access-admin@0.1.0" required />
        </Field>
        <Field className="justify-end">
          <Button type="submit" disabled={mutation.isPending}>
            <Plus data-icon="inline-start" />
            Add
          </Button>
        </Field>
      </FieldGroup>
      {mutation.error ? <p className="mt-2 text-sm text-destructive">{mutation.error.message}</p> : null}
    </form>
  );
}

function ApplicationTable({ applications, loading }: { applications: Application[]; loading: boolean }) {
  if (loading) {
    return <Skeleton className="h-28 w-full" />;
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Key</TableHead>
          <TableHead>Name</TableHead>
          <TableHead>Runtime</TableHead>
          <TableHead>Recipe</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {applications.map((app) => (
          <TableRow key={app.id}>
            <TableCell className="font-medium">{app.app_key}</TableCell>
            <TableCell>{app.display_name}</TableCell>
            <TableCell>{app.runtime_type}</TableCell>
            <TableCell>{app.active_recipe}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function JobForm({ applications, onCreated }: { applications: Application[]; onCreated: () => void }) {
  const mutation = useMutation({
    mutationFn: createJob,
    onSuccess: onCreated
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    mutation.mutate({
      app_key: String(form.get("app_key")),
      action: String(form.get("action")) as "grant" | "remove",
      employee_id: String(form.get("employee_id")),
      role: String(form.get("role"))
    });
  }

  return (
    <form onSubmit={submit}>
      <FieldGroup>
        <Field>
          <FieldLabel htmlFor="job_app_key">Application</FieldLabel>
          <NativeSelect id="job_app_key" name="app_key" className="w-full" required>
            {applications.map((app) => (
              <NativeSelectOption key={app.id} value={app.app_key}>{app.display_name}</NativeSelectOption>
            ))}
          </NativeSelect>
        </Field>
        <Field>
          <FieldLabel htmlFor="job_action">Action</FieldLabel>
          <NativeSelect id="job_action" name="action" className="w-full" required>
            <NativeSelectOption value="grant">Grant</NativeSelectOption>
            <NativeSelectOption value="remove">Remove</NativeSelectOption>
          </NativeSelect>
        </Field>
        <Field>
          <FieldLabel htmlFor="employee_id">Employee ID</FieldLabel>
          <Input id="employee_id" name="employee_id" placeholder="E1001" required />
        </Field>
        <Field>
          <FieldLabel htmlFor="role">Role</FieldLabel>
          <Input id="role" name="role" placeholder="Payroll Viewer" required />
        </Field>
        <Button type="submit" disabled={mutation.isPending || applications.length === 0}>
          <Plus data-icon="inline-start" />
          Queue Job
        </Button>
      </FieldGroup>
      {mutation.error ? <p className="mt-2 text-sm text-destructive">{mutation.error.message}</p> : null}
    </form>
  );
}

function JobTable({
  jobs,
  selectedJobId,
  onSelect,
  loading
}: {
  jobs: Job[];
  selectedJobId: string | null;
  onSelect: (id: string) => void;
  loading: boolean;
}) {
  if (loading) {
    return <Skeleton className="h-32 w-full" />;
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Status</TableHead>
          <TableHead>Action</TableHead>
          <TableHead>User</TableHead>
          <TableHead>Role</TableHead>
          <TableHead>Attempts</TableHead>
          <TableHead>Created</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {jobs.map((job) => (
          <TableRow
            key={job.id}
            data-state={job.id === selectedJobId ? "selected" : undefined}
            onClick={() => onSelect(job.id)}
          >
            <TableCell><StatusBadge status={job.status} /></TableCell>
            <TableCell>{job.action}</TableCell>
            <TableCell>{String(job.user_ref.employee_id ?? "")}</TableCell>
            <TableCell>{String(job.entitlement_ref.role ?? "")}</TableCell>
            <TableCell>{job.attempts}/{job.max_attempts}</TableCell>
            <TableCell>{new Date(job.created_at).toLocaleString()}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function JobDetail({ job }: { job: Job | null }) {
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

  return (
    <Card>
      <CardHeader>
        <CardTitle>Job Execution Trace</CardTitle>
        <CardDescription>Agent events, before/after result state, and uploaded evidence.</CardDescription>
        <CardAction>{job ? <StatusBadge status={job.status} /> : <Badge variant="outline">No job</Badge>}</CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {job ? (
          <>
            <div className="grid gap-3 md:grid-cols-4">
              <Info label="Job ID" value={job.id} />
              <Info label="User" value={String(job.user_ref.employee_id ?? "")} />
              <Info label="Role" value={String(job.entitlement_ref.role ?? "")} />
              <Info label="Last Error" value={job.last_error || "None"} />
            </div>
            <Separator />
            <Timeline
              rows={(events.data ?? []).map((event) => ({
                id: event.id,
                type: event.event_type,
                message: event.message,
                at: event.created_at
              }))}
            />
            <EvidenceTable artifacts={evidence.data ?? []} />
          </>
        ) : (
          <p className="text-sm text-muted-foreground">Select a job to inspect execution events and evidence.</p>
        )}
      </CardContent>
    </Card>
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
  if (loading) {
    return <Skeleton className="h-32 w-full" />;
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Number</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>State</TableHead>
          <TableHead>Description</TableHead>
          <TableHead>Last Seen</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {tickets.map((ticket) => (
          <TableRow
            key={ticket.id}
            data-state={ticket.id === selectedTicketId ? "selected" : undefined}
            onClick={() => onSelect(ticket.id)}
          >
            <TableCell className="font-medium">{ticket.number}</TableCell>
            <TableCell><StatusBadge status={ticket.status} /></TableCell>
            <TableCell>{ticket.state}</TableCell>
            <TableCell>{ticket.short_description}</TableCell>
            <TableCell>{new Date(ticket.last_seen_at).toLocaleString()}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function ServiceNowTicketDetail({ ticket }: { ticket: ServiceNowTicket | null }) {
  const events = useQuery({
    queryKey: ["servicenow-ticket-events", ticket?.id],
    queryFn: () => getServiceNowTicketEvents(ticket!.id),
    enabled: Boolean(ticket)
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Ticket Intake Trace</CardTitle>
        <CardDescription>How the ServiceNow ticket moved through backend intake.</CardDescription>
        <CardAction>{ticket ? <StatusBadge status={ticket.status} /> : <Badge variant="outline">No ticket</Badge>}</CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {ticket ? (
          <>
            <div className="grid gap-3 md:grid-cols-2">
              <Info label="Number" value={ticket.number} />
              <Info label="Sys ID" value={ticket.sys_id} />
              <Info label="Requestor" value={ticket.requestor || "Unknown"} />
              <Info label="Assignment Group" value={ticket.assignment_group || "None"} />
            </div>
            <Separator />
            <Timeline
              rows={(events.data ?? []).map((event) => ({
                id: event.id,
                type: event.event_type,
                message: event.message,
                at: event.created_at
              }))}
            />
          </>
        ) : (
          <p className="text-sm text-muted-foreground">Sync ServiceNow tickets, then select one to inspect intake events.</p>
        )}
      </CardContent>
    </Card>
  );
}

function Timeline({ rows }: { rows: Array<{ id: string; type: string; message: string; at: string }> }) {
  if (!rows.length) {
    return <p className="text-sm text-muted-foreground">No events recorded yet.</p>;
  }

  return (
    <ol className="flex flex-col gap-3">
      {rows.map((row) => (
        <li key={row.id} className="grid grid-cols-[120px_1fr] gap-3">
          <div className="flex flex-col gap-1">
            <StatusBadge status={row.type} />
            <span className="text-xs text-muted-foreground">{new Date(row.at).toLocaleTimeString()}</span>
          </div>
          <p className="text-sm">{row.message}</p>
        </li>
      ))}
    </ol>
  );
}

function EvidenceTable({ artifacts }: { artifacts: Array<{ id: string; file_name: string; label: string; size_bytes: number }> }) {
  if (!artifacts.length) {
    return <p className="text-sm text-muted-foreground">No evidence artifacts uploaded yet.</p>;
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>File</TableHead>
          <TableHead>Label</TableHead>
          <TableHead>Size</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {artifacts.map((artifact) => (
          <TableRow key={artifact.id}>
            <TableCell>{artifact.file_name}</TableCell>
            <TableCell>{artifact.label}</TableCell>
            <TableCell>{artifact.size_bytes} B</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function StatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  const variant =
    normalized.includes("error") || normalized.includes("dead") || normalized.includes("missing")
      ? "destructive"
      : normalized.includes("running") || normalized.includes("claimed") || normalized.includes("synced")
        ? "secondary"
        : normalized.includes("succeeded") || normalized.includes("online") || normalized.includes("configured")
          ? "default"
          : "outline";

  return <Badge variant={variant}>{status}</Badge>;
}
