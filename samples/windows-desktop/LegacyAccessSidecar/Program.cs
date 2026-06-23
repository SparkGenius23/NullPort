using System.Diagnostics;
using FlaUI.Core;
using FlaUI.Core.AutomationElements;
using FlaUI.Core.Capturing;
using FlaUI.Core.Definitions;
using FlaUI.Core.Input;
using FlaUI.Core.WindowsAPI;
using FlaUI.UIA3;

var builder = WebApplication.CreateBuilder(args);
var options = SidecarOptions.FromArgs(args);
builder.WebHost.UseUrls(options.ListenUrl);

var app = builder.Build();

Console.WriteLine($"{Timestamp()} FlaUI sidecar starting on {options.ListenUrl}");
Console.WriteLine($"{Timestamp()} App path: {options.AppPath}");
Console.WriteLine($"{Timestamp()} Evidence dir: {options.EvidenceDir}");

app.MapGet("/health", () => Results.Ok(new
{
    status = "ok",
    appPath = options.AppPath,
    evidenceDir = options.EvidenceDir,
}));

app.MapPost("/operation", (DesktopOperationRequest request) =>
{
    var stopwatch = Stopwatch.StartNew();
    Console.WriteLine($"{Timestamp()} operation start: {request.Operation} employee={request.EmployeeId} role={request.Role}");
    try
    {
        var driver = new LegacyAccessDriver(options with
        {
            AppPath = request.AppPath ?? options.AppPath,
            EvidenceDir = request.EvidenceDir ?? options.EvidenceDir,
        });
        var response = driver.Execute(request);
        Console.WriteLine($"{Timestamp()} operation done: {request.Operation} -> {response.Status} - {response.Message} ({stopwatch.ElapsedMilliseconds}ms)");
        return Results.Ok(response);
    }
    catch (Exception ex)
    {
        Console.Error.WriteLine($"{Timestamp()} operation failed: {request.Operation} -> {ex.GetType().Name}: {ex.Message} ({stopwatch.ElapsedMilliseconds}ms)");
        return Results.Ok(DesktopOperationResponse.TechnicalError($"{ex.GetType().Name}: {ex.Message}"));
    }
});

app.Run();

static string Timestamp()
{
    return DateTimeOffset.Now.ToString("HH:mm:ss");
}

internal sealed record SidecarOptions(string ListenUrl, string AppPath, string EvidenceDir)
{
    public static SidecarOptions FromArgs(string[] args)
    {
        var listenUrl = "http://0.0.0.0:5055";
        var appPath = @"Z:\access-automation-platform\samples\windows-desktop\LegacyAccessAdmin\bin\Debug\net8.0-windows\LegacyAccessAdmin.exe";
        var evidenceDir = @"Z:\evidence";

        for (var i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--listen" when i + 1 < args.Length:
                    listenUrl = args[++i];
                    break;
                case "--app-path" when i + 1 < args.Length:
                    appPath = args[++i];
                    break;
                case "--evidence-dir" when i + 1 < args.Length:
                    evidenceDir = args[++i];
                    break;
            }
        }

        Directory.CreateDirectory(evidenceDir);
        return new SidecarOptions(listenUrl, appPath, evidenceDir);
    }
}

internal sealed record DesktopOperationRequest(
    string Operation,
    string EmployeeId,
    string Role,
    string? AppPath = null,
    string? EvidenceDir = null);

internal sealed record DesktopOperationResponse(
    string Status,
    string Message,
    bool? UserFound = null,
    bool? UserValid = null,
    bool? Present = null,
    string? AccountType = null,
    string? EvidencePath = null,
    IReadOnlyList<string>? EvidencePaths = null,
    Dictionary<string, object?>? Raw = null)
{
    public static DesktopOperationResponse Success(
        string message, bool? userFound = null, bool? userValid = null,
        bool? present = null, string? accountType = null, string? evidencePath = null,
        IReadOnlyList<string>? evidencePaths = null,
        Dictionary<string, object?>? raw = null)
    {
        return new DesktopOperationResponse(
            "success", message, userFound, userValid, present, accountType, evidencePath, evidencePaths, raw);
    }

    public static DesktopOperationResponse BusinessError(string message)
    {
        return new DesktopOperationResponse("business_error", message);
    }

    public static DesktopOperationResponse Blocked(string message, string? accountType = null)
    {
        return new DesktopOperationResponse("blocked", message, AccountType: accountType);
    }

    public static DesktopOperationResponse Escalate(string message)
    {
        return new DesktopOperationResponse("escalate", message);
    }

    public static DesktopOperationResponse TechnicalError(string message)
    {
        return new DesktopOperationResponse("technical_error", message);
    }
}

internal sealed class LegacyAccessDriver
{
    private static readonly string[] AvailableRoles =
    {
        "Payroll Viewer",
        "Payroll Processor",
        "Payroll Approver",
        "Payroll Auditor",
        "Payroll Admin",
    };

    private readonly SidecarOptions _options;

    public LegacyAccessDriver(SidecarOptions options)
    {
        _options = options;
    }

    public DesktopOperationResponse Execute(DesktopOperationRequest request)
    {
        using var application = AttachOrLaunch();
        using var automation = new UIA3Automation();
        var window = application.GetMainWindow(automation, TimeSpan.FromSeconds(10))
                     ?? throw new InvalidOperationException("Payroll Management App main window not found.");

        window.Focus();
        DismissStaleConfirmationDialogs(application, automation);
        LoginIfNeeded(window);
        if (request.Operation == "login")
        {
            NavigateToList(window);
            return DesktopOperationResponse.Success("logged in", raw: ListSnapshot(window));
        }
        if (request.Operation == "open_employee_list")
        {
            NavigateToList(window);
            var evidence = CaptureEvidence(window, request, "employee-list");
            return DesktopOperationResponse.Success(
                "employee list open",
                evidencePath: evidence,
                evidencePaths: new[] { evidence },
                raw: ListSnapshot(window));
        }

        Search(window, request.EmployeeId);
        var searchEvidence = CaptureEvidence(window, request, "search");
        var status = Status(window);
        if (status.StartsWith("Ambiguous search:", StringComparison.OrdinalIgnoreCase))
        {
            return new DesktopOperationResponse(
                "escalate",
                status,
                EvidencePath: searchEvidence,
                EvidencePaths: new[] { searchEvidence });
        }
        if (status.StartsWith("User not found:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Success(
                "user not found",
                userFound: false,
                evidencePath: searchEvidence,
                evidencePaths: new[] { searchEvidence });
        }

        return request.Operation switch
        {
            "search_user" => DesktopOperationResponse.Success(
                $"loaded {request.EmployeeId}", userFound: true, accountType: AccountType(window),
                evidencePath: searchEvidence, evidencePaths: new[] { searchEvidence }, raw: Snapshot(window)),
            "search_employee" => DesktopOperationResponse.Success(
                $"loaded {request.EmployeeId}", userFound: true, accountType: AccountType(window),
                evidencePath: searchEvidence, evidencePaths: new[] { searchEvidence }, raw: Snapshot(window)),
            "open_details" => DesktopOperationResponse.Success(
                $"opened details for {request.EmployeeId}", userFound: true, accountType: AccountType(window),
                evidencePath: searchEvidence, evidencePaths: new[] { searchEvidence }, raw: Snapshot(window)),
            "validate_user" => ValidateUser(window, request),
            "verify_permission" => DesktopOperationResponse.Success(
                HasRole(window, request.Role) ? "entitlement present" : "entitlement absent",
                present: HasRole(window, request.Role), accountType: AccountType(window),
                evidencePath: searchEvidence, evidencePaths: new[] { searchEvidence }, raw: Snapshot(window)),
            "pre_removal_checks" => PreRemovalChecks(window, request),
            "add_permission" => AddPermission(application, automation, window, request),
            "grant_role" => AddPermission(application, automation, window, request),
            "confirm_elevated_grant" => ConfirmOnly(application, automation, window, request),
            "remove_permission" => RemovePermission(window, request),
            "remove_role" => RemovePermission(window, request),
            "disable_account" => DisableAccount(application, automation, window, request),
            _ => DesktopOperationResponse.TechnicalError($"unknown operation '{request.Operation}'"),
        };
    }

    private Application AttachOrLaunch()
    {
        var processName = Path.GetFileNameWithoutExtension(_options.AppPath);
        var existing = Process.GetProcessesByName(processName).FirstOrDefault();
        if (existing is not null)
        {
            return Application.Attach(existing);
        }

        if (!File.Exists(_options.AppPath))
        {
            throw new FileNotFoundException("Payroll Management App executable not found.", _options.AppPath);
        }

        return Application.Launch(_options.AppPath);
    }

    private DesktopOperationResponse ValidateUser(Window window, DesktopOperationRequest request)
    {
        NavigateToDetail(window);
        var evidence = CaptureEvidence(window, request, "validate-user");
        var employee = Text(window, "txtSelectedEmployee");
        if (string.IsNullOrWhiteSpace(employee))
        {
            return DesktopOperationResponse.Success(
                "user not loaded",
                userValid: false,
                evidencePath: evidence,
                evidencePaths: new[] { evidence },
                raw: Snapshot(window));
        }

        var status = Text(window, "txtAccountStatus");
        var disabled = !status.Equals("Active", StringComparison.OrdinalIgnoreCase);
        return DesktopOperationResponse.Success(
            disabled ? $"user status is {status}" : "user is valid",
            userValid: !disabled,
            accountType: AccountType(window),
            evidencePath: evidence,
            evidencePaths: new[] { evidence },
            raw: Snapshot(window));
    }

    private DesktopOperationResponse PreRemovalChecks(Window window, DesktopOperationRequest request)
    {
        NavigateToDetail(window);
        var evidence = CaptureEvidence(window, request, "pre-removal-checks");
        var accountType = AccountType(window);
        if (!accountType.Equals("Human", StringComparison.OrdinalIgnoreCase))
        {
            return new DesktopOperationResponse(
                "blocked",
                $"account type '{accountType}' requires manual removal",
                AccountType: accountType,
                EvidencePath: evidence,
                EvidencePaths: new[] { evidence },
                Raw: Snapshot(window));
        }

        if (request.Role.Equals("Payroll Admin", StringComparison.OrdinalIgnoreCase)
            && int.TryParse(Text(window, "txtAdminCount"), out var adminCount)
            && adminCount <= 1)
        {
            return new DesktopOperationResponse(
                "blocked",
                "refusing to remove the final Payroll Admin",
                AccountType: accountType,
                EvidencePath: evidence,
                EvidencePaths: new[] { evidence },
                Raw: Snapshot(window));
        }

        return DesktopOperationResponse.Success(
            "removal safeguards passed",
            accountType: accountType,
            evidencePath: evidence,
            evidencePaths: new[] { evidence },
            raw: Snapshot(window));
    }

    private DesktopOperationResponse AddPermission(Application application, UIA3Automation automation, Window window, DesktopOperationRequest request)
    {
        NavigateToDetail(window);
        var before = CaptureEvidence(window, request, "details-before");
        var currentRoles = Roles(window);
        NavigateToEdit(window);
        var edit = CaptureEvidence(window, request, "edit-access");
        SelectGrantRole(window, currentRoles, request.Role);
        Button(window, "btnGrantRole").Invoke();
        var stagedStatus = Status(window);
        if (IsTerminalUiStatus(stagedStatus))
        {
            return TerminalUiResponse(window, request, stagedStatus, edit, new[] { before, edit });
        }
        AssertReviewRole(window, request.Role);
        var review = CaptureEvidence(window, request, "review-change");
        InvokeSaveAndConfirmIfDialog(window, ExpectsElevatedConfirmation(request));
        var final = CaptureEvidence(window, request, "save-confirmation");
        var status = Status(window);
        NavigateToDetail(window);
        var after = CaptureEvidence(window, request, "details-after");
        var evidence = new[] { before, edit, review, final, after };
        if (status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Blocked(status, AccountType(window));
        }
        if (status.StartsWith("Already present:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Success(status, present: true, evidencePath: after, evidencePaths: evidence, raw: Snapshot(window));
        }

        return DesktopOperationResponse.Success(
            status, present: HasRole(window, request.Role), accountType: AccountType(window),
            evidencePath: after, evidencePaths: evidence, raw: Snapshot(window));
    }

    private DesktopOperationResponse RemovePermission(Window window, DesktopOperationRequest request)
    {
        NavigateToDetail(window);
        var before = CaptureEvidence(window, request, "details-before");
        var currentRoles = Roles(window);
        NavigateToEdit(window);
        var edit = CaptureEvidence(window, request, "edit-access");
        SelectRemoveRole(window, currentRoles, request.Role);
        Button(window, "btnRemoveRole").Invoke();
        var stagedStatus = Status(window);
        if (IsTerminalUiStatus(stagedStatus))
        {
            return TerminalUiResponse(window, request, stagedStatus, edit, new[] { before, edit });
        }
        AssertReviewRole(window, request.Role);
        var review = CaptureEvidence(window, request, "review-change");
        Button(window, "btnSaveAccessChange").Invoke();
        var final = CaptureEvidence(window, request, "save-confirmation");
        var status = Status(window);
        NavigateToDetail(window);
        var after = CaptureEvidence(window, request, "details-after");
        var evidence = new[] { before, edit, review, final, after };
        if (status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Blocked(status, AccountType(window));
        }
        if (status.StartsWith("Already absent:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Success(status, present: false, evidencePath: after, evidencePaths: evidence, raw: Snapshot(window));
        }

        return DesktopOperationResponse.Success(
            status, present: HasRole(window, request.Role), accountType: AccountType(window),
            evidencePath: after, evidencePaths: evidence, raw: Snapshot(window));
    }

    private DesktopOperationResponse DisableAccount(Application application, UIA3Automation automation, Window window, DesktopOperationRequest request)
    {
        NavigateToDetail(window);
        var before = CaptureEvidence(window, request, "details-before");
        NavigateToEdit(window);
        var edit = CaptureEvidence(window, request, "edit-access");
        Button(window, "btnDisableAccount").Invoke();
        var stagedStatus = Status(window);
        if (IsTerminalUiStatus(stagedStatus))
        {
            return TerminalUiResponse(window, request, stagedStatus, edit, new[] { before, edit });
        }
        var review = CaptureEvidence(window, request, "review-change");
        InvokeSaveAndConfirmIfDialog(window, expectsConfirmation: true);
        var final = CaptureEvidence(window, request, "save-confirmation");
        var status = Status(window);
        NavigateToDetail(window);
        var after = CaptureEvidence(window, request, "details-after");
        if (status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Blocked(status, AccountType(window));
        }
        return DesktopOperationResponse.Success(
            status,
            accountType: AccountType(window),
            evidencePath: after,
            evidencePaths: new[] { before, edit, review, final, after },
            raw: Snapshot(window));
    }

    private DesktopOperationResponse ConfirmOnly(Application application, UIA3Automation automation, Window window, DesktopOperationRequest request)
    {
        InvokeSaveAndConfirmIfDialog(window, expectsConfirmation: true);
        var evidence = CaptureEvidence(window, request, "confirmation");
        return DesktopOperationResponse.Success("confirmation attempted", evidencePath: evidence, evidencePaths: new[] { evidence });
    }

    private static DesktopOperationResponse TerminalUiResponse(
        Window window,
        DesktopOperationRequest request,
        string status,
        string evidencePath,
        IReadOnlyList<string> evidencePaths)
    {
        NavigateToDetail(window);
        if (status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase))
        {
            return new DesktopOperationResponse(
                "blocked",
                status,
                AccountType: AccountType(window),
                EvidencePath: evidencePath,
                EvidencePaths: evidencePaths,
                Raw: Snapshot(window));
        }
        return DesktopOperationResponse.Success(
            status,
            present: request.Role.Equals("account", StringComparison.OrdinalIgnoreCase) ? null : HasRole(window, request.Role),
            accountType: AccountType(window),
            evidencePath: evidencePath,
            evidencePaths: evidencePaths,
            raw: Snapshot(window));
    }

    private static bool IsTerminalUiStatus(string status)
    {
        return status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase)
               || status.StartsWith("Already present:", StringComparison.OrdinalIgnoreCase)
               || status.StartsWith("Already absent:", StringComparison.OrdinalIgnoreCase)
               || status.StartsWith("Already disabled:", StringComparison.OrdinalIgnoreCase);
    }

    private static void NavigateToList(Window window)
    {
        Button(window, "btnNavEmployeeList").Invoke();
        Thread.Sleep(120);
    }

    private static void NavigateToDetail(Window window)
    {
        Button(window, "btnNavEmployeeDetail").Invoke();
        Thread.Sleep(120);
    }

    private static void NavigateToEdit(Window window)
    {
        Button(window, "btnNavEditAccess").Invoke();
        Thread.Sleep(120);
    }

    private static void Search(Window window, string employeeId)
    {
        NavigateToList(window);
        var box = TextBox(window, "txtEmployeeSearch");
        box.Text = employeeId;
        Button(window, "btnSearch").Invoke();
        Thread.Sleep(250);
    }

    private static void LoginIfNeeded(Window window)
    {
        var username = window.FindFirstDescendant(cf => cf.ByAutomationId("txtUsername"));
        if (username is null)
        {
            var workspace = window.FindFirstDescendant(cf => cf.ByAutomationId("btnNavEmployeeList"));
            if (workspace is null)
            {
                throw new InvalidOperationException("Payroll Management App is not showing login or employee list.");
            }
            NavigateToList(window);
            return;
        }

        username.AsTextBox().Text = "admin";
        TextBox(window, "txtPassword").Text = "admin";
        Button(window, "btnLogin").Invoke();
        Thread.Sleep(250);
        if (window.FindFirstDescendant(cf => cf.ByAutomationId("btnNavEmployeeList")) is null)
        {
            throw new InvalidOperationException("Payroll Management App login did not open the employee list.");
        }
    }

    private static void InvokeSaveAndConfirmIfDialog(Window window, bool expectsConfirmation)
    {
        var save = Button(window, "btnSaveAccessChange");
        if (!expectsConfirmation)
        {
            save.Invoke();
            Thread.Sleep(250);
            return;
        }

        Exception? invokeException = null;
        var invokeTask = Task.Run(() =>
        {
            try
            {
                save.Invoke();
            }
            catch (Exception ex)
            {
                invokeException = ex;
            }
        });

        Thread.Sleep(450);
        if (!invokeTask.IsCompleted)
        {
            Keyboard.Type("CONFIRM");
            Keyboard.Press(VirtualKeyShort.RETURN);
        }

        if (!invokeTask.Wait(TimeSpan.FromSeconds(15)))
        {
            throw new TimeoutException("Save Change did not complete after confirmation handling.");
        }
        if (invokeException is not null)
        {
            throw new InvalidOperationException("Save Change failed.", invokeException);
        }
    }

    private static bool ExpectsElevatedConfirmation(DesktopOperationRequest request)
    {
        return request.Role.Equals("Payroll Admin", StringComparison.OrdinalIgnoreCase);
    }

    private static void DismissStaleConfirmationDialogs(Application application, UIA3Automation automation)
    {
        Keyboard.Press(VirtualKeyShort.ESCAPE);
        Thread.Sleep(150);
        var dialog = FindConfirmationDialog(application, automation);
        if (dialog is null)
        {
            return;
        }

        try
        {
            Button(dialog, "btnCancel").Invoke();
        }
        catch
        {
            Keyboard.Press(VirtualKeyShort.ESCAPE);
        }
        Thread.Sleep(250);
    }

    private static Window? FindConfirmationDialog(Application application, UIA3Automation automation)
    {
        return application.GetAllTopLevelWindows(automation)
            .FirstOrDefault(w => string.Equals(w.AutomationId, "dlgElevatedConfirmation", StringComparison.OrdinalIgnoreCase)
                                 || string.Equals(w.Name, "Grant Payroll Admin", StringComparison.OrdinalIgnoreCase)
                                 || string.Equals(w.Name, "Disable Account", StringComparison.OrdinalIgnoreCase));
    }

    private string CaptureEvidence(Window window, DesktopOperationRequest request, string label)
    {
        Directory.CreateDirectory(_options.EvidenceDir);
        var safeRole = request.Role.Replace(" ", "_").Replace("/", "_");
        var path = Path.Combine(
            _options.EvidenceDir,
            $"{request.EmployeeId}_{safeRole}_{label}_{DateTimeOffset.UtcNow:yyyyMMddHHmmssfff}.png");
        var image = Capture.Element(window);
        image.ToFile(path);
        return path;
    }

    private static bool HasRole(Window window, string role)
    {
        return Roles(window).Contains(role, StringComparer.OrdinalIgnoreCase);
    }

    private static IReadOnlyList<string> Roles(Window window)
    {
        return Text(window, "txtCurrentRoles")
            .Split(new[] { "\r\n", "\n" }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
    }

    private static Dictionary<string, object?> Snapshot(Window window)
    {
        return new Dictionary<string, object?>
        {
            ["employee_id"] = Text(window, "txtSelectedEmployee"),
            ["email"] = Text(window, "txtEmail"),
            ["display_name"] = Text(window, "txtDisplayName"),
            ["department"] = Text(window, "txtDepartment"),
            ["manager"] = Text(window, "txtManager"),
            ["status"] = Text(window, "txtAccountStatus"),
            ["account_type"] = AccountType(window),
            ["admin_count"] = Text(window, "txtAdminCount"),
            ["roles"] = Roles(window),
            ["activity_log"] = ActivityLog(window),
            ["message"] = Status(window),
        };
    }

    private static Dictionary<string, object?> ListSnapshot(Window window)
    {
        return new Dictionary<string, object?>
        {
            ["employee_list_visible"] = window.FindFirstDescendant(cf => cf.ByAutomationId("txtEmployeeSearch")) is not null,
            ["message"] = Status(window),
            ["activity_log"] = ActivityLog(window),
        };
    }

    private static IReadOnlyList<string> ActivityLog(Window window)
    {
        var element = window.FindFirstDescendant(cf => cf.ByAutomationId("txtActivityLog"));
        if (element is null)
        {
            return [];
        }

        var text = element.AsTextBox().Text ?? "";
        return text.Split(new[] { "\r\n", "\n" }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
    }

    private static string AccountType(Window window) => Text(window, "txtAccountType");

    private static string Status(Window window)
    {
        return Element(window, "lblStatus").Name ?? "";
    }

    private static string Text(Window window, string automationId)
    {
        return TextBox(window, automationId).Text ?? "";
    }

    private static TextBox TextBox(Window window, string automationId)
    {
        return Element(window, automationId).AsTextBox();
    }

    private static Button Button(Window window, string automationId)
    {
        return Element(window, automationId).AsButton();
    }

    private static void SelectGrantRole(Window window, IReadOnlyList<string> currentRoles, string role)
    {
        var grantable = AvailableRoles
            .Where(candidate => !currentRoles.Contains(candidate, StringComparer.OrdinalIgnoreCase))
            .ToList();
        var index = grantable.FindIndex(candidate => string.Equals(candidate, role, StringComparison.OrdinalIgnoreCase));
        if (index < 0)
        {
            throw new InvalidOperationException(
                $"Grant role '{role}' is not available. Grantable roles: {string.Join(", ", grantable)}");
        }
        SelectComboIndex(window, "cmbGrantRole", index);
    }

    private static void SelectRemoveRole(Window window, IReadOnlyList<string> currentRoles, string role)
    {
        var removable = currentRoles
            .OrderBy(candidate => candidate, StringComparer.OrdinalIgnoreCase)
            .ToList();
        var index = removable.FindIndex(candidate => string.Equals(candidate, role, StringComparison.OrdinalIgnoreCase));
        if (index < 0)
        {
            throw new InvalidOperationException(
                $"Remove role '{role}' is not available. Removable roles: {string.Join(", ", removable)}");
        }
        SelectComboIndex(window, "cmbRemoveRole", index);
    }

    private static void SelectComboIndex(Window window, string automationId, int index)
    {
        var combo = Element(window, automationId).AsComboBox();
        combo.Focus();
        combo.Expand();
        Thread.Sleep(120);
        Keyboard.Press(VirtualKeyShort.HOME);
        Thread.Sleep(80);
        for (var i = 0; i < index; i++)
        {
            Keyboard.Press(VirtualKeyShort.DOWN);
            Thread.Sleep(60);
        }
        Keyboard.Press(VirtualKeyShort.RETURN);
        Thread.Sleep(160);
        combo.Collapse();
    }

    private static void AssertReviewRole(Window window, string role)
    {
        var reviewedRole = Text(window, "txtReviewRole");
        if (!string.Equals(reviewedRole, role, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                $"Review staged role '{reviewedRole}' instead of requested role '{role}'.");
        }
    }

    private static AutomationElement Element(Window window, string automationId)
    {
        var element = window.FindFirstDescendant(cf => cf.ByAutomationId(automationId));
        if (element is null)
        {
            throw new InvalidOperationException($"Element not found: {automationId}");
        }
        return element;
    }
}
