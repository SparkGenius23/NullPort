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
    Dictionary<string, object?>? Raw = null)
{
    public static DesktopOperationResponse Success(
        string message, bool? userFound = null, bool? userValid = null,
        bool? present = null, string? accountType = null, string? evidencePath = null,
        Dictionary<string, object?>? raw = null)
    {
        return new DesktopOperationResponse(
            "success", message, userFound, userValid, present, accountType, evidencePath, raw);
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
                     ?? throw new InvalidOperationException("Legacy Access Admin main window not found.");

        window.Focus();
        Search(window, request.EmployeeId);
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
                raw: Snapshot(window)),
            "validate_user" => ValidateUser(window),
            "verify_permission" => DesktopOperationResponse.Success(
                HasRole(window, request.Role) ? "entitlement present" : "entitlement absent",
                present: HasRole(window, request.Role), accountType: AccountType(window),
                raw: Snapshot(window)),
            "pre_removal_checks" => PreRemovalChecks(window, request.Role),
            "add_permission" => AddPermission(window, request),
            "remove_permission" => RemovePermission(window, request),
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
            throw new FileNotFoundException("Legacy Access Admin executable not found.", _options.AppPath);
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

        var name = Text(window, "txtDisplayName");
        var disabled = name.Contains("(disabled)", StringComparison.OrdinalIgnoreCase);
        return DesktopOperationResponse.Success(
            disabled ? "user is disabled" : "user is valid",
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

        if (role.Equals("System Admin", StringComparison.OrdinalIgnoreCase)
            && int.TryParse(Text(window, "txtAdminCount"), out var adminCount)
            && adminCount <= 1)
        {
            return DesktopOperationResponse.Blocked(
                "refusing to remove the final System Admin", accountType);
        }

        return DesktopOperationResponse.Success("removal safeguards passed", accountType: accountType);
    }

    private DesktopOperationResponse AddPermission(Window window, DesktopOperationRequest request)
    {
        SelectCombo(window, "cmbGrantRole", request.Role);
        Button(window, "btnGrantRole").Invoke();
        var status = Status(window);
        var evidence = CaptureEvidence(window, request, "grant");
        if (status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Blocked(status, AccountType(window));
        }
        if (status.StartsWith("Already present:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Success(status, present: true, evidencePath: evidence);
        }

        return DesktopOperationResponse.Success(
            status, present: HasRole(window, request.Role), accountType: AccountType(window),
            evidencePath: evidence, raw: Snapshot(window));
    }

    private DesktopOperationResponse RemovePermission(Window window, DesktopOperationRequest request)
    {
        SelectCombo(window, "cmbRemoveRole", request.Role);
        Button(window, "btnRemoveRole").Invoke();
        var status = Status(window);
        var evidence = CaptureEvidence(window, request, "remove");
        if (status.StartsWith("Blocked:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Blocked(status, AccountType(window));
        }
        if (status.StartsWith("Already absent:", StringComparison.OrdinalIgnoreCase))
        {
            return DesktopOperationResponse.Success(status, present: false, evidencePath: evidence);
        }

        return DesktopOperationResponse.Success(
            status, present: HasRole(window, request.Role), accountType: AccountType(window),
            evidencePath: evidence, raw: Snapshot(window));
    }

    private static void Search(Window window, string employeeId)
    {
        var box = TextBox(window, "txtEmployeeId");
        box.Text = employeeId;
        Button(window, "btnSearch").Invoke();
        Thread.Sleep(150);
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
            ["display_name"] = Text(window, "txtDisplayName"),
            ["department"] = Text(window, "txtDepartment"),
            ["account_type"] = AccountType(window),
            ["admin_count"] = Text(window, "txtAdminCount"),
            ["roles"] = Roles(window),
            ["status"] = Status(window),
        };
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
