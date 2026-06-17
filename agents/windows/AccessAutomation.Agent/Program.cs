using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;

var options = AgentOptions.FromEnvironment(args);
using var backend = new BackendClient(options);
using var sidecar = new SidecarClient(options.SidecarUrl);

Console.WriteLine($"Access Automation Agent starting as {options.AgentName}");
Console.WriteLine($"Backend: {options.BackendUrl}");
Console.WriteLine($"Sidecar: {options.SidecarUrl}");

do
{
    IReadOnlyList<AgentJob> jobs = Array.Empty<AgentJob>();
    var backendAvailable = true;
    try
    {
        await backend.HeartbeatAsync();
    }
    catch (Exception ex)
    {
        Console.Error.WriteLine($"heartbeat failed: {FormatLoopError(ex)}");
        backendAvailable = false;
    }

    if (backendAvailable)
    {
        try
        {
            jobs = await backend.ClaimJobsAsync(options.ClaimLimit);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"job claim failed: {FormatLoopError(ex)}");
        }
    }

    foreach (var job in jobs)
    {
        await ProcessJobAsync(job, backend, sidecar);
    }

    if (options.RunOnce)
    {
        break;
    }

    await Task.Delay(TimeSpan.FromSeconds(options.PollSeconds));
} while (true);

static async Task ProcessJobAsync(AgentJob job, BackendClient backend, SidecarClient sidecar)
{
    try
    {
        await backend.EventAsync(job.Id, "started", $"started {job.Action} for {job.EmployeeId}/{job.Role}");
        await EnsureReadyAsync(job, backend, sidecar);

        if (job.Action == "grant")
        {
            var result = await RunGrantAsync(job, backend, sidecar);
            await CompleteAsync(job, result, backend);
            return;
        }

        if (job.Action == "remove")
        {
            var result = await RunRemoveAsync(job, backend, sidecar);
            await CompleteAsync(job, result, backend);
            return;
        }

        if (job.Action == "disable")
        {
            var result = await RunDisableAsync(job, backend, sidecar);
            await CompleteAsync(job, result, backend);
            return;
        }

        await backend.FailAsync(job.Id, "business_error", $"unsupported action '{job.Action}'");
    }
    catch (Exception ex)
    {
        try
        {
            await backend.FailAsync(job.Id, "technical_error", $"{ex.GetType().Name}: {ex.Message}");
        }
        catch (Exception failEx)
        {
            Console.Error.WriteLine($"job failure writeback failed for {job.Id}: {FormatLoopError(failEx)}");
        }
    }
}

static async Task EnsureReadyAsync(AgentJob job, BackendClient backend, SidecarClient sidecar)
{
    await backend.EventAsync(job.Id, "step", "preamble: ensuring Payroll Management App is running and logged in");
    var login = await OperationAsync(job, "login", backend, sidecar);
    if (IsExceptional(login, out var loginStatus))
    {
        throw new InvalidOperationException($"login preamble failed: {loginStatus} - {login.Message}");
    }

    var list = await OperationAsync(job, "open_employee_list", backend, sidecar);
    if (IsExceptional(list, out var listStatus))
    {
        throw new InvalidOperationException($"employee list preamble failed: {listStatus} - {list.Message}");
    }
}

static async Task<RecipeResult> RunGrantAsync(AgentJob job, BackendClient backend, SidecarClient sidecar)
{
    var search = await OperationAsync(job, "search_user", backend, sidecar);
    if (search.UserFound == false)
    {
        return RecipeResult.BusinessError("user not found");
    }

    var valid = await OperationAsync(job, "validate_user", backend, sidecar);
    if (valid.UserValid == false)
    {
        return RecipeResult.BusinessError("user not in a provisionable state");
    }

    var before = await OperationAsync(job, "verify_permission", backend, sidecar);
    if (before.Present == true)
    {
        return RecipeResult.Complete("already_present", "access already present", true, true);
    }

    var action = await OperationAsync(job, "add_permission", backend, sidecar);
    if (IsExceptional(action, out var exceptionalStatus))
    {
        return RecipeResult.Complete(exceptionalStatus, action.Message, false, false);
    }

    var after = await OperationAsync(job, "verify_permission", backend, sidecar);
    if (after.Present != true)
    {
        return RecipeResult.Complete("escalated", "grant reported success but could not be verified", false, false);
    }

    var evidenceIds = await UploadEvidenceAsync(job, action, backend, "grant");
    return RecipeResult.Complete("succeeded", action.Message, false, true, evidenceIds);
}

static async Task<RecipeResult> RunRemoveAsync(AgentJob job, BackendClient backend, SidecarClient sidecar)
{
    var search = await OperationAsync(job, "search_user", backend, sidecar);
    if (search.UserFound == false)
    {
        return RecipeResult.BusinessError("user not found");
    }

    var before = await OperationAsync(job, "verify_permission", backend, sidecar);
    if (before.Present == false)
    {
        return RecipeResult.Complete("already_absent", "entitlement already absent", false, false);
    }

    var precheck = await OperationAsync(job, "pre_removal_checks", backend, sidecar);
    if (precheck.Status == "blocked")
    {
        return RecipeResult.Complete("blocked", precheck.Message, true, true);
    }
    if (IsExceptional(precheck, out var precheckStatus))
    {
        return RecipeResult.Complete(precheckStatus, precheck.Message, true, true);
    }

    var action = await OperationAsync(job, "remove_permission", backend, sidecar);
    if (IsExceptional(action, out var actionStatus))
    {
        return RecipeResult.Complete(actionStatus, action.Message, true, true);
    }

    var after = await OperationAsync(job, "verify_permission", backend, sidecar);
    if (after.Present == true)
    {
        return RecipeResult.Complete("escalated", "removal reported success but entitlement still present", true, true);
    }

    var evidenceIds = await UploadEvidenceAsync(job, action, backend, "remove");
    return RecipeResult.Complete("succeeded", action.Message, true, false, evidenceIds);
}

static async Task<RecipeResult> RunDisableAsync(AgentJob job, BackendClient backend, SidecarClient sidecar)
{
    var search = await OperationAsync(job, "search_user", backend, sidecar);
    if (search.UserFound == false)
    {
        return RecipeResult.BusinessError("user not found");
    }

    var valid = await OperationAsync(job, "validate_user", backend, sidecar);
    if (valid.UserValid == false)
    {
        return RecipeResult.Complete("already_absent", "account is already disabled", true, false);
    }

    var action = await OperationAsync(job, "disable_account", backend, sidecar);
    if (IsExceptional(action, out var actionStatus))
    {
        var evidence = await UploadEvidenceAsync(job, action, backend, "disable");
        return RecipeResult.Complete(actionStatus, action.Message, true, true, evidence);
    }

    var evidenceIds = await UploadEvidenceAsync(job, action, backend, "disable");
    return RecipeResult.Complete("succeeded", action.Message, true, false, evidenceIds);
}

static async Task<SidecarOperationResponse> OperationAsync(
    AgentJob job,
    string operation,
    BackendClient backend,
    SidecarClient sidecar)
{
    await backend.EventAsync(job.Id, "step", operation);
    var response = await sidecar.OperationAsync(new SidecarOperationRequest
    {
        Operation = operation,
        EmployeeId = job.EmployeeId,
        Role = job.Role,
    });
    await backend.EventAsync(job.Id, "step", $"{operation}: {response.Status} - {response.Message}");
    return response;
}

static bool IsExceptional(SidecarOperationResponse response, out string status)
{
    status = response.Status switch
    {
        "blocked" => "blocked",
        "business_error" => "business_error",
        "technical_error" => "technical_error",
        "escalate" => "escalated",
        _ => "",
    };
    return status.Length > 0;
}

static async Task<IReadOnlyList<string>> UploadEvidenceAsync(
    AgentJob job,
    SidecarOperationResponse response,
    BackendClient backend,
    string label)
{
    IEnumerable<string> evidencePaths = response.EvidencePaths ?? Enumerable.Empty<string>();
    var paths = evidencePaths
        .Concat(string.IsNullOrWhiteSpace(response.EvidencePath) ? Array.Empty<string>() : new[] { response.EvidencePath })
        .Where(File.Exists)
        .Distinct(StringComparer.OrdinalIgnoreCase)
        .ToList();
    if (paths.Count == 0)
    {
        return Array.Empty<string>();
    }

    var ids = new List<string>();
    for (var i = 0; i < paths.Count; i++)
    {
        var artifact = await backend.UploadEvidenceAsync(job.Id, paths[i], paths.Count == 1 ? label : $"{label}-{i + 1}");
        ids.Add(artifact.Id);
        await backend.EventAsync(job.Id, "screenshot", $"uploaded evidence {artifact.FileName}", new
        {
            artifact_id = artifact.Id,
            sha256 = artifact.Sha256,
            size_bytes = artifact.SizeBytes,
        });
    }
    return ids;
}

static async Task CompleteAsync(AgentJob job, RecipeResult result, BackendClient backend)
{
    if (result.Status == "technical_error")
    {
        await backend.FailAsync(job.Id, result.Status, result.Message);
        return;
    }

    await backend.CompleteAsync(job.Id, result);
}

static string FormatLoopError(Exception ex)
{
    return ex switch
    {
        HttpRequestException http when http.InnerException is not null => $"{http.Message} ({http.InnerException.Message}); retrying",
        TaskCanceledException => $"{ex.GetType().Name}: {ex.Message}; retrying",
        _ => $"{ex.GetType().Name}: {ex.Message}; retrying",
    };
}

internal sealed record AgentOptions
{
    public required Uri BackendUrl { get; init; }
    public required string AgentToken { get; init; }
    public required string AgentName { get; init; }
    public required Uri SidecarUrl { get; init; }
    public int PollSeconds { get; init; } = 5;
    public int ClaimLimit { get; init; } = 1;
    public bool RunOnce { get; init; }

    public static AgentOptions FromEnvironment(string[] args)
    {
        var backendUrl = Environment.GetEnvironmentVariable("AAP_BACKEND_URL") ?? "http://localhost:8000/api/v1";
        var token = Environment.GetEnvironmentVariable("AAP_AGENT_TOKEN") ?? "";
        var name = Environment.GetEnvironmentVariable("AAP_AGENT_NAME") ?? Environment.MachineName;
        var sidecarUrl = Environment.GetEnvironmentVariable("AAP_DESKTOP_SIDECAR_URL") ?? "http://localhost:5055";
        var pollSeconds = int.TryParse(Environment.GetEnvironmentVariable("AAP_POLL_SECONDS"), out var poll) ? poll : 5;
        var claimLimit = int.TryParse(Environment.GetEnvironmentVariable("AAP_CLAIM_LIMIT"), out var limit) ? limit : 1;

        if (string.IsNullOrWhiteSpace(token))
        {
            throw new InvalidOperationException("AAP_AGENT_TOKEN is required.");
        }

        return new AgentOptions
        {
            BackendUrl = new Uri(backendUrl.TrimEnd('/') + "/"),
            AgentToken = token,
            AgentName = name,
            SidecarUrl = new Uri(sidecarUrl.TrimEnd('/') + "/"),
            PollSeconds = pollSeconds,
            ClaimLimit = claimLimit,
            RunOnce = args.Contains("--once", StringComparer.OrdinalIgnoreCase),
        };
    }
}

internal sealed class BackendClient : IDisposable
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web)
    {
        PropertyNameCaseInsensitive = true,
    };

    private readonly HttpClient _client;

    public BackendClient(AgentOptions options)
    {
        _client = new HttpClient { BaseAddress = options.BackendUrl };
        _client.DefaultRequestHeaders.Add("X-Agent-Token", options.AgentToken);
    }

    public async Task HeartbeatAsync()
    {
        var response = await _client.PostAsJsonAsync("agent/heartbeat", new
        {
            status = "online",
            capabilities = new[] { "desktop_fla_ui" },
            supported_app_keys = new[] { "payroll_management" },
            supported_recipe_keys = new[]
            {
                "standard_grant_role",
                "standard_remove_role",
                "elevated_grant_payroll_admin_confirm",
                "disable_account_confirm",
            },
            details = new { process_id = Environment.ProcessId },
        }, JsonOptions);
        response.EnsureSuccessStatusCode();
    }

    public async Task<IReadOnlyList<AgentJob>> ClaimJobsAsync(int limit)
    {
        var response = await _client.PostAsJsonAsync("agent/jobs/claim", new { limit }, JsonOptions);
        response.EnsureSuccessStatusCode();
        var body = await response.Content.ReadFromJsonAsync<ClaimResponse>(JsonOptions);
        return body?.Jobs ?? [];
    }

    public async Task EventAsync(string jobId, string eventType, string message, object? payload = null)
    {
        var response = await _client.PostAsJsonAsync($"agent/jobs/{jobId}/events", new
        {
            event_type = eventType,
            message,
            payload = payload ?? new { },
        }, JsonOptions);
        response.EnsureSuccessStatusCode();
    }

    public async Task<EvidenceArtifact> UploadEvidenceAsync(string jobId, string path, string label)
    {
        using var form = new MultipartFormDataContent();
        await using var stream = File.OpenRead(path);
        using var file = new StreamContent(stream);
        file.Headers.ContentType = new MediaTypeHeaderValue("image/png");
        form.Add(file, "file", Path.GetFileName(path));

        var response = await _client.PostAsync($"agent/jobs/{jobId}/evidence?label={Uri.EscapeDataString(label)}", form);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadFromJsonAsync<EvidenceArtifact>(JsonOptions)
               ?? throw new InvalidOperationException("evidence upload returned no body");
    }

    public async Task CompleteAsync(string jobId, RecipeResult result)
    {
        var response = await _client.PostAsJsonAsync($"agent/jobs/{jobId}/complete", new
        {
            status = result.Status,
            message = result.Message,
            before_state = new { entitlement_present = result.PresentBefore },
            after_state = new { entitlement_present = result.PresentAfter },
            raw = new { },
            evidence_ids = result.EvidenceIds,
        }, JsonOptions);
        response.EnsureSuccessStatusCode();
    }

    public async Task FailAsync(string jobId, string status, string message)
    {
        var response = await _client.PostAsJsonAsync($"agent/jobs/{jobId}/fail", new
        {
            status,
            message,
            retry_after_seconds = 60,
            raw = new { },
        }, JsonOptions);
        response.EnsureSuccessStatusCode();
    }

    public void Dispose()
    {
        _client.Dispose();
    }
}

internal sealed class SidecarClient : IDisposable
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web)
    {
        PropertyNameCaseInsensitive = true,
    };

    private readonly HttpClient _client;

    public SidecarClient(Uri baseUrl)
    {
        _client = new HttpClient { BaseAddress = baseUrl };
    }

    public async Task<SidecarOperationResponse> OperationAsync(SidecarOperationRequest request)
    {
        var response = await _client.PostAsJsonAsync("operation", request, JsonOptions);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadFromJsonAsync<SidecarOperationResponse>(JsonOptions)
               ?? throw new InvalidOperationException("sidecar returned no body");
    }

    public void Dispose()
    {
        _client.Dispose();
    }
}

internal sealed record ClaimResponse
{
    [JsonPropertyName("jobs")]
    public List<AgentJob> Jobs { get; init; } = new();
}

internal sealed record AgentJob
{
    [JsonPropertyName("id")]
    public required string Id { get; init; }

    [JsonPropertyName("action")]
    public required string Action { get; init; }

    [JsonPropertyName("user_ref")]
    public Dictionary<string, JsonElement> UserRef { get; init; } = new();

    [JsonPropertyName("entitlement_ref")]
    public Dictionary<string, JsonElement> EntitlementRef { get; init; } = new();

    public string EmployeeId => ReadString(UserRef, "employee_id");
    public string Role => ReadString(EntitlementRef, "role");

    private static string ReadString(Dictionary<string, JsonElement> source, string key)
    {
        if (!source.TryGetValue(key, out var value))
        {
            throw new InvalidOperationException($"job payload missing '{key}'");
        }
        return value.GetString() ?? throw new InvalidOperationException($"job payload '{key}' is not a string");
    }
}

internal sealed record SidecarOperationRequest
{
    [JsonPropertyName("operation")]
    public required string Operation { get; init; }

    [JsonPropertyName("employeeId")]
    public required string EmployeeId { get; init; }

    [JsonPropertyName("role")]
    public required string Role { get; init; }
}

internal sealed record SidecarOperationResponse
{
    [JsonPropertyName("status")]
    public string Status { get; init; } = "technical_error";

    [JsonPropertyName("message")]
    public string Message { get; init; } = "";

    [JsonPropertyName("userFound")]
    public bool? UserFound { get; init; }

    [JsonPropertyName("userValid")]
    public bool? UserValid { get; init; }

    [JsonPropertyName("present")]
    public bool? Present { get; init; }

    [JsonPropertyName("evidencePath")]
    public string? EvidencePath { get; init; }

    [JsonPropertyName("evidencePaths")]
    public List<string>? EvidencePaths { get; init; }
}

internal sealed record EvidenceArtifact
{
    [JsonPropertyName("id")]
    public required string Id { get; init; }

    [JsonPropertyName("file_name")]
    public required string FileName { get; init; }

    [JsonPropertyName("sha256")]
    public required string Sha256 { get; init; }

    [JsonPropertyName("size_bytes")]
    public required int SizeBytes { get; init; }
}

internal sealed record RecipeResult(
    string Status,
    string Message,
    bool PresentBefore,
    bool PresentAfter,
    IReadOnlyList<string> EvidenceIds)
{
    public static RecipeResult Complete(
        string status,
        string message,
        bool presentBefore,
        bool presentAfter,
        IReadOnlyList<string>? evidenceIds = null)
    {
        return new RecipeResult(status, message, presentBefore, presentAfter, evidenceIds ?? Array.Empty<string>());
    }

    public static RecipeResult BusinessError(string message)
    {
        return Complete("business_error", message, false, false);
    }
}
