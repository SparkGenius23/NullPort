using System.Diagnostics;
using FlaUI.Core;
using FlaUI.Core.AutomationElements;
using FlaUI.Core.Capturing;
using FlaUI.Core.Definitions;
using FlaUI.UIA3;

var builder = WebApplication.CreateBuilder(args);
var options = SidecarOptions.FromArgs(args);
builder.WebHost.UseUrls(options.ListenUrl);

var app = builder.Build();

app.MapGet("/health", () => Results.Ok(new
{
    status = "ok",
    appPath = options.AppPath,
    evidenceDir = options.EvidenceDir,
}));

app.MapPost("/operation", (DesktopOperationRequest request) =>
{
    try
    {
        var driver = new LegacyAccessDriver(options with
        {
            AppPath = request.AppPath ?? options.AppPath,
            EvidenceDir = request.EvidenceDir ?? options.EvidenceDir,
        });
        return Results.Ok(driver.Execute(request));
    }
    catch (Exception ex)
    {
        return Results.Ok(DesktopOperationResponse.TechnicalError($"{ex.GetType().Name}: {ex.Message}"));
    }
});

app.Run();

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
            return DesktopOperationResponse.Success("logged in", raw: Snapshot(window));
        }
        if (request.Operation == "open_employee_list")
        {
            var evidence = CaptureEvidence(window, request, "employee-list");
            return DesktopOperationResponse.Success(
                "employee list open",
                evidencePath: evidence,
                evidencePaths: new[] { evidence },
                raw: Snapshot(window));
        }

        Search(window, request.EmployeeId);
        var searchEvidence = CaptureEvidence(window, request, "search");
        var status = Status(window);
        if (status.StartsWith("Ambiguous search:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Escalate(status);
        }
        if (status.StartsWith("User not found:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Success("user not found", userFound: false);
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
            "validate_user" => ValidateUser(window),
            "verify_permission" => DesktopOperationResponse.Success(
                HasRole(window, request.Role) ? "entitlement present" : "entitlement absent",
                present: HasRole(window, request.Role), accountType: AccountType(window),
                evidencePath: searchEvidence, evidencePaths: new[] { searchEvidence }, raw: Snapshot(window)),
            "pre_removal_checks" => PreRemovalChecks(window, request.Role),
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

    private static DesktopOperationResponse ValidateUser(Window window)
    {
        var employee = Text(window, "txtSelectedEmployee");
        if (string.IsNullOrWhiteSpace(employee))
        {
            return DesktopOperationResponse.Success("user not loaded", userValid: false);
        }

        var status = Text(window, "txtAccountStatus");
        var disabled = !status.Equals("Active", StringComparison.OrdinalIgnoreCase);
        return DesktopOperationResponse.Success(
            disabled ? $"user status is {status}" : "user is valid",
            userValid: !disabled,
            accountType: AccountType(window),
            raw: Snapshot(window));
    }

    private DesktopOperationResponse PreRemovalChecks(Window window, string role)
    {
        var accountType = AccountType(window);
        if (!accountType.Equals("Human", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Blocked(
                $"account type '{accountType}' requires manual removal", accountType);
        }

        if (role.Equals("Payroll Admin", StringComparison.OrdinalIgnoreCase)
            && int.TryParse(Text(window, "txtAdminCount"), out var adminCount)
            && adminCount <= 1)
        {
            return DesktopOperationResponse.Blocked(
                "refusing to remove the final Payroll Admin", accountType);
        }

        return DesktopOperationResponse.Success("removal safeguards passed", accountType: accountType);
    }

    private DesktopOperationResponse AddPermission(Application application, UIA3Automation automation, Window window, DesktopOperationRequest request)
    {
        var before = CaptureEvidence(window, request, "details-before");
        if (!request.Role.Equals(DefaultGrantRole(window), StringComparison.OrdinalIgnoreCase))
        {
            SelectCombo(window, "cmbGrantRole", request.Role);
        }
        Button(window, "btnGrantRole").Invoke();
        ConfirmIfDialog(application, automation);
        var status = Status(window);
        var after = CaptureEvidence(window, request, "details-after");
        var evidence = new[] { before, after };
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
        var before = CaptureEvidence(window, request, "details-before");
        SelectCombo(window, "cmbRemoveRole", request.Role);
        Button(window, "btnRemoveRole").Invoke();
        var status = Status(window);
        var after = CaptureEvidence(window, request, "details-after");
        var evidence = new[] { before, after };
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
        var before = CaptureEvidence(window, request, "details-before");
        Button(window, "btnDisableAccount").Invoke();
        ConfirmIfDialog(application, automation);
        var status = Status(window);
        var after = CaptureEvidence(window, request, "details-after");
        if (status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Blocked(status, AccountType(window));
        }
        return DesktopOperationResponse.Success(
            status,
            accountType: AccountType(window),
            evidencePath: after,
            evidencePaths: new[] { before, after },
            raw: Snapshot(window));
    }

    private DesktopOperationResponse ConfirmOnly(Application application, UIA3Automation automation, Window window, DesktopOperationRequest request)
    {
        ConfirmIfDialog(application, automation);
        var evidence = CaptureEvidence(window, request, "confirmation");
        return DesktopOperationResponse.Success("confirmation attempted", evidencePath: evidence, evidencePaths: new[] { evidence });
    }

    private static void Search(Window window, string employeeId)
    {
        var box = TextBox(window, "txtEmployeeSearch");
        box.Text = employeeId;
        Button(window, "btnSearch").Invoke();
        Thread.Sleep(150);
    }

    private static void LoginIfNeeded(Window window)
    {
        var username = window.FindFirstDescendant(cf => cf.ByAutomationId("txtUsername"));
        if (username is null)
        {
            var workspace = window.FindFirstDescendant(cf => cf.ByAutomationId("txtEmployeeSearch"));
            if (workspace is null)
            {
                throw new InvalidOperationException("Payroll Management App is not showing login or employee list.");
            }
            return;
        }

        username.AsTextBox().Text = "admin";
        TextBox(window, "txtPassword").Text = "admin";
        Button(window, "btnLogin").Invoke();
        Thread.Sleep(250);
        if (window.FindFirstDescendant(cf => cf.ByAutomationId("txtEmployeeSearch")) is null)
        {
            throw new InvalidOperationException("Payroll Management App login did not open the employee list.");
        }
    }

    private static void ConfirmIfDialog(Application application, UIA3Automation automation)
    {
        Thread.Sleep(250);
        var dialog = FindConfirmationDialog(application, automation);
        if (dialog is null)
        {
            return;
        }

        TextBox(dialog, "txtConfirmation").Text = "CONFIRM";
        Button(dialog, "btnConfirm").Invoke();
        Thread.Sleep(250);
    }

    private static void DismissStaleConfirmationDialogs(Application application, UIA3Automation automation)
    {
        var dialog = FindConfirmationDialog(application, automation);
        if (dialog is null)
        {
            return;
        }

        Button(dialog, "btnCancel").Invoke();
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

    private static string DefaultGrantRole(Window window)
    {
        var currentRoles = Roles(window).ToHashSet(StringComparer.OrdinalIgnoreCase);
        return AvailableRoles.FirstOrDefault(role => !currentRoles.Contains(role)) ?? "";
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

    private static void SelectCombo(Window window, string automationId, string value)
    {
        var combo = Element(window, automationId).AsComboBox();
        combo.Select(value);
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
