import { FormEvent, KeyboardEvent, ReactNode, useMemo, useState } from "react";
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
import { toast } from "sonner";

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
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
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

type RuntimeOption = {
  value: Application["runtime_type"];
  label: string;
  capability: string;
  defaultRecipe: string;
};

const runtimeOptions: RuntimeOption[] = [
  {
    value: "desktop_fla_ui",
    label: "Desktop (FlaUI)",
    capability: "desktop_fla_ui",
    defaultRecipe: "legacy-access-admin@0.1.0"
  },
  {
    value: "web_playwright",
    label: "Web (Playwright)",
    capability: "web_playwright",
    defaultRecipe: "web-playwright@0.1.0"
  },
  {
    value: "mainframe_3270",
    label: "Mainframe (3270)",
    capability: "mainframe_3270",
    defaultRecipe: "mainframe-3270@0.1.0"
  }
];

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
    () => selectedJobId ? jobs.data?.find((job) => job.id === selectedJobId) ?? null : jobs.data?.[0] ?? null,
    [jobs.data, selectedJobId]
  );
  const selectedTicket = useMemo(
    () => selectedTicketId ? snowTickets.data?.find((ticket) => ticket.id === selectedTicketId) ?? null : snowTickets.data?.[0] ?? null,
    [snowTickets.data, selectedTicketId]
  );
  const anyFetching = applications.isFetching || agents.isFetching || jobs.isFetching || snowConnection.isFetching || snowTickets.isFetching;
  const queryErrors = [
    { label: "Applications", error: applications.error },
    { label: "Agents", error: agents.error },
    { label: "Jobs", error: jobs.error },
    { label: "ServiceNow connection", error: snowConnection.error },
    { label: "ServiceNow tickets", error: snowTickets.error }
  ].filter((item) => item.error);

  function refreshAll() {
    void queryClient.invalidateQueries();
  }

  return (
    <>
      <main className="mx-auto flex w-[min(1480px,calc(100vw-32px))] flex-col gap-4 py-6">
        <header className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div className="flex flex-col gap-1">
            <h1 className="font-heading text-3xl font-semibold tracking-normal">Access Automation Platform</h1>
            <p className="text-sm text-muted-foreground">
              ServiceNow intake, agent execution, job evidence, and non-connected app automation.
            </p>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Button onClick={refreshAll} variant="outline" disabled={anyFetching}>
              <RefreshCw data-icon="inline-start" className={anyFetching ? "animate-spin" : undefined} />
              {anyFetching ? "Refreshing" : "Refresh"}
            </Button>
          </div>
        </header>

        {queryErrors.length ? <QueryErrorBanner errors={queryErrors} /> : null}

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
                  {(agents.data ?? []).length ? (
                    (agents.data ?? []).map((agent) => (
                      <TableRow key={agent.id}>
                        <TableCell className="font-medium">{agent.name}</TableCell>
                        <TableCell>{agent.hostname}</TableCell>
                        <TableCell><StatusBadge status={agent.status} /></TableCell>
                        <TableCell>{agent.capabilities.join(", ")}</TableCell>
                        <TableCell>{agent.last_seen_at ? new Date(agent.last_seen_at).toLocaleString() : "Never"}</TableCell>
                      </TableRow>
                    ))
                  ) : (
                    <EmptyTableRow colSpan={5} message="No agents registered yet." />
                  )}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
      </main>
      <Toaster theme="light" position="bottom-right" closeButton />
    </>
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

function QueryErrorBanner({ errors }: { errors: Array<{ label: string; error: Error | null }> }) {
  return (
    <Alert variant="destructive">
      <AlertTitle>Some dashboard data failed to load</AlertTitle>
      <AlertDescription>
        {errors.map((item) => `${item.label}: ${errorMessage(item.error)}`).join(" | ")}
      </AlertDescription>
    </Alert>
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
  const [serviceNowResult, setServiceNowResult] = useState<{
    title: string;
    message: string;
    variant?: "default" | "destructive";
  } | null>(null);
  const testMutation = useMutation({
    mutationFn: testServiceNowConnection,
    onMutate: () => {
      setServiceNowResult({ title: "Testing ServiceNow", message: "Checking the configured instance." });
    },
    onSuccess: (data) => {
      const message = `${data.message} Records seen: ${data.records_seen}.`;
      setServiceNowResult({ title: "Connection test passed", message });
      toast.success("ServiceNow connection passed", { description: data.message });
    },
    onError: (error) => {
      const message = errorMessage(error);
      setServiceNowResult({ title: "Connection test failed", message, variant: "destructive" });
      toast.error("ServiceNow connection failed", { description: message });
    }
  });
  const syncMutation = useMutation({
    mutationFn: syncServiceNowTickets,
    onMutate: () => {
      setServiceNowResult({ title: "Syncing ServiceNow tickets", message: "Fetching tickets from the configured assignment query." });
    },
    onSettled: (data, error) => {
      if (data) {
        const message = `Fetched ${data.fetched}; created ${data.created}; updated ${data.updated}.`;
        setServiceNowResult({ title: "Ticket sync complete", message });
        toast.success("ServiceNow tickets synced", { description: message });
      }
      if (error) {
        const message = errorMessage(error);
        setServiceNowResult({ title: "Ticket sync failed", message, variant: "destructive" });
        toast.error("ServiceNow sync failed", { description: message });
      }
      void queryClient.invalidateQueries({ queryKey: ["servicenow-tickets"] });
      void queryClient.invalidateQueries({ queryKey: ["servicenow-connection"] });
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    }
  });
  const serviceNowBusy = testMutation.isPending || syncMutation.isPending;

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
          <Button onClick={() => testMutation.mutate()} disabled={serviceNowBusy || !configured}>
            <Activity data-icon="inline-start" className={testMutation.isPending ? "animate-pulse" : undefined} />
            {testMutation.isPending ? "Testing" : "Test Connection"}
          </Button>
          <Button onClick={() => syncMutation.mutate()} disabled={serviceNowBusy || !configured} variant="outline">
            <RefreshCw data-icon="inline-start" className={syncMutation.isPending ? "animate-spin" : undefined} />
            {syncMutation.isPending ? "Syncing Tickets" : "Sync Tickets"}
          </Button>
        </div>
        <div aria-live="polite">
          {serviceNowResult ? (
            <Alert variant={serviceNowResult.variant}>
              <AlertTitle>{serviceNowResult.title}</AlertTitle>
              <AlertDescription>{serviceNowResult.message}</AlertDescription>
            </Alert>
          ) : null}
        </div>
        {!configured ? (
          <Alert variant="destructive">
            <AlertTitle>ServiceNow is not configured</AlertTitle>
            <AlertDescription>Set ServiceNow credentials before testing or syncing tickets.</AlertDescription>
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
  const [formError, setFormError] = useState("");
  const mutation = useMutation({ mutationFn: createApplication });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError("");
    const form = new FormData(event.currentTarget);
    const formElement = event.currentTarget;
    const runtime = String(form.get("runtime_type")) as Application["runtime_type"];
    const runtimeOption = runtimeOptions.find((option) => option.value === runtime) ?? runtimeOptions[0];
    const appKey = getFormString(form, "app_key");
    const displayName = getFormString(form, "display_name");
    const activeRecipe = getFormString(form, "active_recipe") || runtimeOption.defaultRecipe;
    if (!appKey || !displayName || !activeRecipe) {
      setFormError("App key, display name, and recipe are required.");
      return;
    }
    mutation.mutate({
      app_key: appKey,
      display_name: displayName,
      runtime_type: runtimeOption.value,
      required_capability: runtimeOption.capability,
      active_recipe: activeRecipe
    }, {
      onSuccess: () => {
        formElement.reset();
        onCreated();
        toast.success("Application added", { description: displayName });
      },
      onError: (error) => {
        toast.error("Could not add application", { description: errorMessage(error) });
      }
    });
  }

  return (
    <form onSubmit={submit}>
      <FieldGroup className="grid gap-3 lg:grid-cols-[1fr_1fr_1fr_1fr_auto]">
        <Field data-invalid={Boolean(formError)}>
          <FieldLabel htmlFor="app_key">App Key</FieldLabel>
          <Input id="app_key" name="app_key" placeholder="legacy_desktop_app" required aria-invalid={Boolean(formError)} />
        </Field>
        <Field data-invalid={Boolean(formError)}>
          <FieldLabel htmlFor="display_name">Display Name</FieldLabel>
          <Input id="display_name" name="display_name" placeholder="Legacy Desktop App" required aria-invalid={Boolean(formError)} />
        </Field>
        <Field>
          <FieldLabel htmlFor="runtime_type">Runtime</FieldLabel>
          <NativeSelect id="runtime_type" name="runtime_type" defaultValue="desktop_fla_ui" className="w-full">
            {runtimeOptions.map((option) => (
              <NativeSelectOption key={option.value} value={option.value}>{option.label}</NativeSelectOption>
            ))}
          </NativeSelect>
        </Field>
        <Field data-invalid={Boolean(formError)}>
          <FieldLabel htmlFor="active_recipe">Recipe</FieldLabel>
          <Input id="active_recipe" name="active_recipe" placeholder="legacy-access-admin@0.1.0" required aria-invalid={Boolean(formError)} />
        </Field>
        <Field className="justify-end">
          <Button type="submit" disabled={mutation.isPending}>
            <Plus data-icon="inline-start" />
            {mutation.isPending ? "Adding" : "Add"}
          </Button>
        </Field>
      </FieldGroup>
      {formError ? <FieldError className="mt-2">{formError}</FieldError> : null}
      {mutation.error ? <FieldError className="mt-2">{errorMessage(mutation.error)}</FieldError> : null}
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
        {applications.length ? (
          applications.map((app) => (
            <TableRow key={app.id}>
              <TableCell className="font-medium">{app.app_key}</TableCell>
              <TableCell>{app.display_name}</TableCell>
              <TableCell>{app.runtime_type}</TableCell>
              <TableCell>{app.active_recipe}</TableCell>
            </TableRow>
          ))
        ) : (
          <EmptyTableRow colSpan={4} message="No applications registered yet." />
        )}
      </TableBody>
    </Table>
  );
}

function JobForm({ applications, onCreated }: { applications: Application[]; onCreated: () => void }) {
  const [formError, setFormError] = useState("");
  const mutation = useMutation({ mutationFn: createJob });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError("");
    const form = new FormData(event.currentTarget);
    const formElement = event.currentTarget;
    const appKey = getFormString(form, "app_key");
    const action = getFormString(form, "action") as "grant" | "remove";
    const employeeId = getFormString(form, "employee_id");
    const role = getFormString(form, "role");
    if (!applications.length) {
      setFormError("Add an application before queueing a job.");
      return;
    }
    if (!appKey || !action || !employeeId || !role) {
      setFormError("Application, action, employee ID, and role are required.");
      return;
    }
    mutation.mutate({
      app_key: appKey,
      action,
      employee_id: employeeId,
      role
    }, {
      onSuccess: () => {
        formElement.reset();
        onCreated();
        toast.success("Job queued", { description: `${action} ${role} for ${employeeId}` });
      },
      onError: (error) => {
        toast.error("Could not queue job", { description: errorMessage(error) });
      }
    });
  }

  return (
    <form onSubmit={submit}>
      <FieldGroup>
        <Field data-disabled={!applications.length}>
          <FieldLabel htmlFor="job_app_key">Application</FieldLabel>
          <NativeSelect id="job_app_key" name="app_key" className="w-full" required disabled={!applications.length}>
            {applications.map((app) => (
              <NativeSelectOption key={app.id} value={app.app_key}>{app.display_name}</NativeSelectOption>
            ))}
          </NativeSelect>
          {!applications.length ? <FieldDescription>Add an application before queueing jobs.</FieldDescription> : null}
        </Field>
        <Field>
          <FieldLabel htmlFor="job_action">Action</FieldLabel>
          <NativeSelect id="job_action" name="action" className="w-full" required>
            <NativeSelectOption value="grant">Grant</NativeSelectOption>
            <NativeSelectOption value="remove">Remove</NativeSelectOption>
          </NativeSelect>
        </Field>
        <Field data-invalid={Boolean(formError)}>
          <FieldLabel htmlFor="employee_id">Employee ID</FieldLabel>
          <Input id="employee_id" name="employee_id" placeholder="E1001" required aria-invalid={Boolean(formError)} />
        </Field>
        <Field data-invalid={Boolean(formError)}>
          <FieldLabel htmlFor="role">Role</FieldLabel>
          <Input id="role" name="role" placeholder="Payroll Viewer" required aria-invalid={Boolean(formError)} />
        </Field>
        <Button type="submit" disabled={mutation.isPending || applications.length === 0}>
          <Plus data-icon="inline-start" />
          {mutation.isPending ? "Queueing" : "Queue Job"}
        </Button>
      </FieldGroup>
      {formError ? <FieldError className="mt-2">{formError}</FieldError> : null}
      {mutation.error ? <FieldError className="mt-2">{errorMessage(mutation.error)}</FieldError> : null}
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
        {jobs.length ? (
          jobs.map((job) => {
            const selected = job.id === selectedJobId;
            return (
              <TableRow
                key={job.id}
                aria-selected={selected}
                aria-label={`Select job ${job.id}`}
                className="cursor-pointer focus-visible:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                data-state={selected ? "selected" : undefined}
                onClick={() => onSelect(job.id)}
                onKeyDown={(event) => onSelectableRowKeyDown(event, () => onSelect(job.id))}
                tabIndex={0}
              >
                <TableCell><StatusBadge status={job.status} /></TableCell>
                <TableCell>{job.action}</TableCell>
                <TableCell>{String(job.user_ref.employee_id ?? "")}</TableCell>
                <TableCell>{String(job.entitlement_ref.role ?? "")}</TableCell>
                <TableCell>{job.attempts}/{job.max_attempts}</TableCell>
                <TableCell>{new Date(job.created_at).toLocaleString()}</TableCell>
              </TableRow>
            );
          })
        ) : (
          <EmptyTableRow colSpan={6} message="No jobs queued yet." />
        )}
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
          <p className="text-sm text-muted-foreground">No selected job is available.</p>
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
        {tickets.length ? (
          tickets.map((ticket) => {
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
                <TableCell>{ticket.state}</TableCell>
                <TableCell>{ticket.short_description}</TableCell>
                <TableCell>{new Date(ticket.last_seen_at).toLocaleString()}</TableCell>
              </TableRow>
            );
          })
        ) : (
          <EmptyTableRow colSpan={5} message="No ServiceNow tickets synced yet." />
        )}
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
            <TableCell>{formatBytes(artifact.size_bytes)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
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

function StatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  const variant =
    normalized.includes("error") || normalized.includes("dead") || normalized.includes("missing")
      ? "destructive"
      : normalized.includes("running") || normalized.includes("claimed") || normalized.includes("synced")
        ? "secondary"
        : normalized.includes("succeeded") || normalized.includes("completed") || normalized.includes("online") || normalized.includes("configured")
          ? "default"
          : "outline";

  return <Badge variant={variant}>{status}</Badge>;
}

function onSelectableRowKeyDown(event: KeyboardEvent<HTMLTableRowElement>, action: () => void) {
  if (event.key !== "Enter" && event.key !== " ") {
    return;
  }
  event.preventDefault();
  action();
}

function getFormString(form: FormData, key: string) {
  return String(form.get(key) ?? "").trim();
}

function errorMessage(error: unknown) {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error ?? "Unknown error");
}

function formatBytes(value: number) {
  if (value < 1024) {
    return `${value} B`;
  }
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KB`;
  }
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}
