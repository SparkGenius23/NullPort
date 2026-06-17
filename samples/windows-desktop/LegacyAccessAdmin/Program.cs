using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace LegacyAccessAdmin;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new MainForm());
    }
}

internal sealed class MainForm : Form
{
    private static readonly string[] AvailableRoles =
    {
        "Payroll Viewer",
        "Payroll Processor",
        "Payroll Approver",
        "Payroll Auditor",
        "Payroll Admin",
    };

    private readonly string _dataPath;
    private readonly BindingSource _employeeBinding = new();
    private List<UserRecord> _users = new();

    private Panel _loginPanel = null!;
    private TextBox _username = null!;
    private TextBox _password = null!;
    private Label _loginStatus = null!;
    private Panel _workspace = null!;
    private TextBox _search = null!;
    private DataGridView _employeeGrid = null!;
    private TextBox _employee = null!;
    private TextBox _email = null!;
    private TextBox _displayName = null!;
    private TextBox _department = null!;
    private TextBox _manager = null!;
    private TextBox _accountStatus = null!;
    private TextBox _accountType = null!;
    private TextBox _adminCount = null!;
    private TextBox _currentRoles = null!;
    private TextBox _activityLog = null!;
    private ComboBox _grantRole = null!;
    private ComboBox _removeRole = null!;
    private Button _grantButton = null!;
    private Button _removeButton = null!;
    private Button _disableButton = null!;
    private Label _status = null!;

    private UserRecord? _selected;

    public MainForm()
    {
        Text = "Payroll Management App";
        Name = "frmPayrollManagementApp";
        AccessibleName = "Payroll Management App";
        StartPosition = FormStartPosition.CenterScreen;
        Size = new Size(1120, 720);
        MinimumSize = new Size(980, 620);
        _dataPath = DemoData.FindRuntimeCsv();
        BuildUi();
        LoadUsers();
    }

    private void BuildUi()
    {
        _loginPanel = new Panel
        {
            Name = "pnlLogin",
            AccessibleName = "pnlLogin",
            Dock = DockStyle.Fill,
            Padding = new Padding(36),
        };
        Controls.Add(_loginPanel);

        var loginBox = new TableLayoutPanel
        {
            Width = 420,
            Height = 260,
            Anchor = AnchorStyles.None,
            ColumnCount = 2,
            RowCount = 5,
        };
        loginBox.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 110));
        loginBox.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        loginBox.RowStyles.Add(new RowStyle(SizeType.Absolute, 70));
        loginBox.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
        loginBox.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
        loginBox.RowStyles.Add(new RowStyle(SizeType.Absolute, 46));
        loginBox.RowStyles.Add(new RowStyle(SizeType.Absolute, 44));
        _loginPanel.Controls.Add(loginBox);
        _loginPanel.Resize += (_, _) =>
        {
            loginBox.Left = (_loginPanel.ClientSize.Width - loginBox.Width) / 2;
            loginBox.Top = (_loginPanel.ClientSize.Height - loginBox.Height) / 2;
        };

        var title = new Label
        {
            Text = "Payroll Management App",
            Dock = DockStyle.Fill,
            Font = new Font(Font.FontFamily, 18, FontStyle.Bold),
            TextAlign = ContentAlignment.MiddleLeft,
        };
        loginBox.SetColumnSpan(title, 2);
        loginBox.Controls.Add(title, 0, 0);

        loginBox.Controls.Add(new Label { Text = "Username", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft }, 0, 1);
        _username = TextBox("txtUsername");
        loginBox.Controls.Add(_username, 1, 1);

        loginBox.Controls.Add(new Label { Text = "Password", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft }, 0, 2);
        _password = TextBox("txtPassword");
        _password.PasswordChar = '*';
        loginBox.Controls.Add(_password, 1, 2);

        var login = Button("btnLogin", "Login", 110);
        login.Click += (_, _) => Login();
        loginBox.Controls.Add(login, 1, 3);
        _loginStatus = StatusLabel("lblLoginStatus");
        loginBox.SetColumnSpan(_loginStatus, 2);
        loginBox.Controls.Add(_loginStatus, 0, 4);

        _workspace = new Panel
        {
            Name = "pnlWorkspace",
            AccessibleName = "pnlWorkspace",
            Dock = DockStyle.Fill,
            Padding = new Padding(18),
            Visible = false,
        };
        Controls.Add(_workspace);

        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            RowCount = 4,
            ColumnCount = 1,
        };
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 54));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 82));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
        _workspace.Controls.Add(root);

        var header = new Label
        {
            Text = "Payroll Management App",
            Dock = DockStyle.Fill,
            Font = new Font(Font.FontFamily, 18, FontStyle.Bold),
            TextAlign = ContentAlignment.MiddleLeft,
        };
        root.Controls.Add(header, 0, 0);

        var body = new SplitContainer
        {
            Dock = DockStyle.Fill,
            SplitterDistance = 430,
            FixedPanel = FixedPanel.None,
        };
        root.Controls.Add(body, 0, 1);

        BuildEmployeeList(body.Panel1);
        BuildEmployeeDetail(body.Panel2);
        BuildRolePanel(root);

        _status = StatusLabel("lblStatus");
        root.Controls.Add(_status, 0, 3);

        AcceptButton = login;
    }

    private void BuildEmployeeList(Control parent)
    {
        var panel = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            RowCount = 2,
            Padding = new Padding(0, 0, 12, 0),
        };
        panel.RowStyles.Add(new RowStyle(SizeType.Absolute, 48));
        panel.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        parent.Controls.Add(panel);

        var searchFlow = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
        };
        panel.Controls.Add(searchFlow, 0, 0);
        _search = TextBox("txtEmployeeSearch", width: 220);
        searchFlow.Controls.Add(_search);
        var searchButton = Button("btnSearch", "Search", 90);
        searchButton.Click += (_, _) => SearchUser();
        searchFlow.Controls.Add(searchButton);
        var showAll = Button("btnShowAllEmployees", "All", 70);
        showAll.Click += (_, _) => BindEmployees(_users);
        searchFlow.Controls.Add(showAll);

        _employeeGrid = new DataGridView
        {
            Name = "dgvEmployees",
            AccessibleName = "dgvEmployees",
            Dock = DockStyle.Fill,
            ReadOnly = true,
            SelectionMode = DataGridViewSelectionMode.FullRowSelect,
            MultiSelect = false,
            AutoGenerateColumns = false,
            AllowUserToAddRows = false,
            AllowUserToDeleteRows = false,
            RowHeadersVisible = false,
        };
        _employeeGrid.Columns.Add(new DataGridViewTextBoxColumn { DataPropertyName = nameof(UserRecord.EmployeeId), HeaderText = "ID", Width = 74 });
        _employeeGrid.Columns.Add(new DataGridViewTextBoxColumn { DataPropertyName = nameof(UserRecord.DisplayName), HeaderText = "Employee", Width = 150 });
        _employeeGrid.Columns.Add(new DataGridViewTextBoxColumn { DataPropertyName = nameof(UserRecord.Department), HeaderText = "Department", Width = 110 });
        _employeeGrid.Columns.Add(new DataGridViewTextBoxColumn { DataPropertyName = nameof(UserRecord.Status), HeaderText = "Status", Width = 80 });
        _employeeGrid.DataSource = _employeeBinding;
        _employeeGrid.SelectionChanged += (_, _) => SelectGridEmployee();
        panel.Controls.Add(_employeeGrid, 0, 1);
    }

    private void BuildEmployeeDetail(Control parent)
    {
        var details = new GroupBox { Text = "Employee Detail", Dock = DockStyle.Fill };
        parent.Controls.Add(details);
        var grid = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(12),
            ColumnCount = 4,
            RowCount = 6,
        };
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 120));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 120));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
        grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
        grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
        grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
        grid.RowStyles.Add(new RowStyle(SizeType.Percent, 45));
        grid.RowStyles.Add(new RowStyle(SizeType.Percent, 55));
        details.Controls.Add(grid);

        AddReadOnlyField(grid, "Employee", out _employee, "txtSelectedEmployee", 0, 0);
        AddReadOnlyField(grid, "Email", out _email, "txtEmail", 2, 0);
        AddReadOnlyField(grid, "Name", out _displayName, "txtDisplayName", 0, 1);
        AddReadOnlyField(grid, "Department", out _department, "txtDepartment", 2, 1);
        AddReadOnlyField(grid, "Manager", out _manager, "txtManager", 0, 2);
        AddReadOnlyField(grid, "Status", out _accountStatus, "txtAccountStatus", 2, 2);
        AddReadOnlyField(grid, "Account Type", out _accountType, "txtAccountType", 0, 3);
        AddReadOnlyField(grid, "Admin Count", out _adminCount, "txtAdminCount", 2, 3);

        grid.Controls.Add(new Label { Text = "Current Roles", Dock = DockStyle.Fill }, 0, 4);
        _currentRoles = TextBox("txtCurrentRoles", multiline: true);
        _currentRoles.ReadOnly = true;
        _currentRoles.ScrollBars = ScrollBars.Vertical;
        grid.SetColumnSpan(_currentRoles, 3);
        grid.Controls.Add(_currentRoles, 1, 4);

        grid.Controls.Add(new Label { Text = "Activity Log", Dock = DockStyle.Fill }, 0, 5);
        _activityLog = TextBox("txtActivityLog", multiline: true);
        _activityLog.ReadOnly = true;
        _activityLog.ScrollBars = ScrollBars.Vertical;
        grid.SetColumnSpan(_activityLog, 3);
        grid.Controls.Add(_activityLog, 1, 5);
    }

    private void BuildRolePanel(TableLayoutPanel root)
    {
        var rolePanel = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 3,
        };
        rolePanel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 36));
        rolePanel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 36));
        rolePanel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 28));
        root.Controls.Add(rolePanel, 0, 2);

        var grant = new GroupBox { Text = "Grant Role", Dock = DockStyle.Fill };
        var grantFlow = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12, 18, 12, 10) };
        grant.Controls.Add(grantFlow);
        _grantRole = Combo("cmbGrantRole", AvailableRoles);
        _grantButton = Button("btnGrantRole", "Grant Role", 130);
        _grantButton.Click += (_, _) => GrantRole();
        grantFlow.Controls.Add(_grantRole);
        grantFlow.Controls.Add(_grantButton);
        rolePanel.Controls.Add(grant, 0, 0);

        var remove = new GroupBox { Text = "Remove Role", Dock = DockStyle.Fill };
        var removeFlow = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12, 18, 12, 10) };
        remove.Controls.Add(removeFlow);
        _removeRole = Combo("cmbRemoveRole", Array.Empty<string>());
        _removeButton = Button("btnRemoveRole", "Remove Role", 130);
        _removeButton.Click += (_, _) => RemoveRole();
        removeFlow.Controls.Add(_removeRole);
        removeFlow.Controls.Add(_removeButton);
        rolePanel.Controls.Add(remove, 1, 0);

        var account = new GroupBox { Text = "Account", Dock = DockStyle.Fill };
        var accountFlow = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12, 18, 12, 10) };
        account.Controls.Add(accountFlow);
        _disableButton = Button("btnDisableAccount", "Disable Account", 150);
        _disableButton.Click += (_, _) => DisableAccount();
        accountFlow.Controls.Add(_disableButton);
        rolePanel.Controls.Add(account, 2, 0);
    }

    private void LoadUsers()
    {
        _users = DemoData.Load(_dataPath);
        BindEmployees(_users);
        ClearDetails();
        SetStatus($"Loaded {_users.Count} payroll employees from {Path.GetFileName(_dataPath)}.");
    }

    private void Login()
    {
        if (_username.Text == "admin" && _password.Text == "admin")
        {
            _loginPanel.Visible = false;
            _workspace.Visible = true;
            AcceptButton = null;
            SetStatus("Ready.");
            return;
        }

        _loginStatus.Text = "Invalid login. Use admin / admin.";
        _loginStatus.AccessibleDescription = _loginStatus.Text;
    }

    private void BindEmployees(IEnumerable<UserRecord> users)
    {
        _employeeBinding.DataSource = users.OrderBy(user => user.EmployeeId).ToList();
    }

    private void SearchUser()
    {
        var query = _search.Text.Trim();
        if (query.Length == 0)
        {
            BindEmployees(_users);
            SetStatus("Showing all employees.");
            return;
        }

        var matches = _users
            .Where(u => u.EmployeeId.Equals(query, StringComparison.OrdinalIgnoreCase)
                        || u.EmployeeId.StartsWith(query, StringComparison.OrdinalIgnoreCase)
                        || u.Email.Equals(query, StringComparison.OrdinalIgnoreCase)
                        || u.DisplayName.Contains(query, StringComparison.OrdinalIgnoreCase))
            .ToList();
        BindEmployees(matches);

        var exact = matches.FirstOrDefault(u => u.EmployeeId.Equals(query, StringComparison.OrdinalIgnoreCase)
                                                || u.Email.Equals(query, StringComparison.OrdinalIgnoreCase));
        if (exact is not null)
        {
            SelectUser(exact);
            SetStatus($"Loaded {exact.EmployeeId}.");
            return;
        }

        if (matches.Count == 0)
        {
            _selected = null;
            ClearDetails();
            SetStatus($"User not found: {query}");
            return;
        }

        SetStatus($"Found {matches.Count} employee(s). Select a row.");
    }

    private void SelectGridEmployee()
    {
        if (_employeeGrid.CurrentRow?.DataBoundItem is UserRecord user)
        {
            SelectUser(user);
        }
    }

    private void SelectUser(UserRecord user)
    {
        if (_selected?.EmployeeId != user.EmployeeId && _activityLog is not null)
        {
            _activityLog.Text = "";
        }
        _selected = user;
        RenderSelected();
    }

    private void GrantRole()
    {
        if (!RequireSelected(out var user)) return;
        var role = (_grantRole.SelectedItem as string) ?? "";
        if (role.Length == 0)
        {
            SetStatus("Select a role to grant.");
            return;
        }
        if (!user.Status.Equals("Active", StringComparison.OrdinalIgnoreCase))
        {
            SetStatus($"Blocked: {user.EmployeeId} status is {user.Status}.");
            return;
        }
        if (user.Roles.Contains(role))
        {
            SetStatus($"Already present: {role}.");
            return;
        }
        if (role.Equals("Payroll Admin", StringComparison.OrdinalIgnoreCase)
            && !Confirm("Grant Payroll Admin", $"Grant Payroll Admin to {user.EmployeeId}?"))
        {
            SetStatus("Blocked: elevated grant was not confirmed.");
            return;
        }

        user.Roles.Add(role);
        SaveAndRender();
        SetStatus($"Granted {role} to {user.EmployeeId}.");
    }

    private void RemoveRole()
    {
        if (!RequireSelected(out var user)) return;
        var role = (_removeRole.SelectedItem as string) ?? "";
        if (role.Length == 0)
        {
            SetStatus("Select a role to remove.");
            return;
        }
        if (!user.Roles.Contains(role))
        {
            SetStatus($"Already absent: {role}.");
            return;
        }
        if (!user.AccountType.Equals("Human", StringComparison.OrdinalIgnoreCase))
        {
            SetStatus($"Blocked: {user.EmployeeId} is a {user.AccountType} account.");
            return;
        }
        if (role.Equals("Payroll Admin", StringComparison.OrdinalIgnoreCase) && ActiveAdminCount() <= 1)
        {
            SetStatus("Blocked: refusing to remove the final Payroll Admin.");
            return;
        }

        user.Roles.Remove(role);
        SaveAndRender();
        SetStatus($"Removed {role} from {user.EmployeeId}.");
    }

    private void DisableAccount()
    {
        if (!RequireSelected(out var user)) return;
        if (!user.AccountType.Equals("Human", StringComparison.OrdinalIgnoreCase))
        {
            SetStatus($"Blocked: disable for {user.AccountType} accounts requires manual handling.");
            return;
        }
        if (!user.Status.Equals("Active", StringComparison.OrdinalIgnoreCase))
        {
            SetStatus($"Already disabled: {user.EmployeeId}.");
            return;
        }
        if (user.Roles.Contains("Payroll Admin") && ActiveAdminCount() <= 1)
        {
            SetStatus("Blocked: refusing to disable the final Payroll Admin.");
            return;
        }
        if (!Confirm("Disable Account", $"Disable {user.EmployeeId}?"))
        {
            SetStatus("Blocked: disable account was not confirmed.");
            return;
        }

        user.Status = "Disabled";
        SaveAndRender();
        SetStatus($"Disabled {user.EmployeeId}.");
    }

    private bool Confirm(string title, string prompt)
    {
        using var dialog = new ConfirmDialog(title, prompt);
        return dialog.ShowDialog(this) == DialogResult.OK;
    }

    private void SaveAndRender()
    {
        DemoData.Save(_dataPath, _users);
        RenderSelected();
        BindEmployees(_users);
    }

    private bool RequireSelected(out UserRecord user)
    {
        if (_selected is null)
        {
            user = null!;
            SetStatus("Search and load an employee before acting.");
            return false;
        }

        user = _selected;
        return true;
    }

    private void RenderSelected()
    {
        if (_selected is null)
        {
            ClearDetails();
            return;
        }

        _employee.Text = _selected.EmployeeId;
        _email.Text = _selected.Email;
        _displayName.Text = _selected.DisplayName;
        _department.Text = _selected.Department;
        _manager.Text = _selected.Manager;
        _accountStatus.Text = _selected.Status;
        _accountType.Text = _selected.AccountType;
        _adminCount.Text = ActiveAdminCount().ToString(CultureInfo.InvariantCulture);
        _currentRoles.Text = string.Join(Environment.NewLine, _selected.Roles.OrderBy(r => r));
        RefreshRoleControls();
    }

    private void RefreshRoleControls()
    {
        if (_selected is null)
        {
            _grantRole.Items.Clear();
            _removeRole.Items.Clear();
            _grantButton.Enabled = false;
            _removeButton.Enabled = false;
            _disableButton.Enabled = false;
            return;
        }

        var currentRoles = _selected.Roles.ToHashSet(StringComparer.OrdinalIgnoreCase);
        var grantable = AvailableRoles
            .Where(role => !currentRoles.Contains(role))
            .Cast<object>()
            .ToArray();
        var removable = _selected.Roles
            .OrderBy(role => role)
            .Cast<object>()
            .ToArray();

        _grantRole.Items.Clear();
        _grantRole.Items.AddRange(grantable);
        if (_grantRole.Items.Count > 0) _grantRole.SelectedIndex = 0;

        _removeRole.Items.Clear();
        _removeRole.Items.AddRange(removable);
        if (_removeRole.Items.Count > 0) _removeRole.SelectedIndex = 0;

        var activeHuman = _selected.Status.Equals("Active", StringComparison.OrdinalIgnoreCase)
                          && _selected.AccountType.Equals("Human", StringComparison.OrdinalIgnoreCase);
        _grantButton.Enabled = activeHuman && _grantRole.Items.Count > 0;
        _removeButton.Enabled = activeHuman && _removeRole.Items.Count > 0;
        _disableButton.Enabled = activeHuman;
    }

    private void ClearDetails()
    {
        foreach (var box in new[] { _employee, _email, _displayName, _department, _manager, _accountStatus, _accountType, _adminCount, _currentRoles })
        {
            box.Text = "";
        }
        _activityLog.Text = "";
        RefreshRoleControls();
    }

    private int ActiveAdminCount()
    {
        return _users.Count(u => u.Status.Equals("Active", StringComparison.OrdinalIgnoreCase)
                                 && u.Roles.Contains("Payroll Admin"));
    }

    private void SetStatus(string message)
    {
        _status.Text = message;
        _status.AccessibleName = message;
        _status.AccessibleDescription = message;
        AddActivity(message);
    }

    private void AddActivity(string message)
    {
        if (_activityLog is null)
        {
            return;
        }

        var line = $"{DateTime.Now:HH:mm:ss}  {message}";
        _activityLog.AppendText((_activityLog.TextLength == 0 ? "" : Environment.NewLine) + line);
    }

    private static TextBox TextBox(string name, int width = 240, bool multiline = false)
    {
        return new TextBox
        {
            Name = name,
            AccessibleName = name,
            Width = width,
            Multiline = multiline,
            Height = multiline ? 120 : 28,
        };
    }

    private static Label StatusLabel(string name)
    {
        return new Label
        {
            Name = name,
            AccessibleName = name,
            BorderStyle = BorderStyle.FixedSingle,
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleLeft,
            Padding = new Padding(8, 0, 0, 0),
        };
    }

    private static Button Button(string name, string text, int width)
    {
        return new Button
        {
            Name = name,
            AccessibleName = name,
            Text = text,
            Width = width,
            Height = 32,
        };
    }

    private static ComboBox Combo(string name, IEnumerable<string> values)
    {
        var combo = new ComboBox
        {
            Name = name,
            AccessibleName = name,
            DropDownStyle = ComboBoxStyle.DropDownList,
            Width = 220,
        };
        combo.Items.AddRange(values.Cast<object>().ToArray());
        if (combo.Items.Count > 0) combo.SelectedIndex = 0;
        return combo;
    }

    private static void AddReadOnlyField(TableLayoutPanel grid, string label, out TextBox value, string name, int col, int row)
    {
        grid.Controls.Add(new Label { Text = label, Dock = DockStyle.Fill }, col, row);
        value = TextBox(name);
        value.ReadOnly = true;
        value.Dock = DockStyle.Fill;
        grid.Controls.Add(value, col + 1, row);
    }
}

internal sealed class ConfirmDialog : Form
{
    private readonly TextBox _confirmation;

    public ConfirmDialog(string title, string prompt)
    {
        Text = title;
        Name = "dlgElevatedConfirmation";
        AccessibleName = "dlgElevatedConfirmation";
        StartPosition = FormStartPosition.CenterParent;
        Size = new Size(420, 210);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;

        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(16),
            RowCount = 4,
            ColumnCount = 1,
        };
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 48));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
        Controls.Add(root);

        root.Controls.Add(new Label { Text = prompt, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft }, 0, 0);
        root.Controls.Add(new Label { Text = "Type CONFIRM", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft }, 0, 1);
        _confirmation = new TextBox
        {
            Name = "txtConfirmation",
            AccessibleName = "txtConfirmation",
            Dock = DockStyle.Fill,
        };
        root.Controls.Add(_confirmation, 0, 2);

        var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft };
        var confirm = new Button { Name = "btnConfirm", AccessibleName = "btnConfirm", Text = "Confirm", Width = 100 };
        confirm.Click += (_, _) =>
        {
            DialogResult = _confirmation.Text == "CONFIRM" ? DialogResult.OK : DialogResult.Cancel;
            Close();
        };
        var cancel = new Button { Name = "btnCancel", AccessibleName = "btnCancel", Text = "Cancel", Width = 100 };
        cancel.Click += (_, _) =>
        {
            DialogResult = DialogResult.Cancel;
            Close();
        };
        buttons.Controls.Add(confirm);
        buttons.Controls.Add(cancel);
        root.Controls.Add(buttons, 0, 3);
        AcceptButton = confirm;
        CancelButton = cancel;
    }
}

internal sealed class UserRecord
{
    public required string EmployeeId { get; init; }
    public required string Email { get; init; }
    public required string DisplayName { get; init; }
    public required string Department { get; init; }
    public required string Manager { get; init; }
    public required string AccountType { get; init; }
    public required HashSet<string> Roles { get; init; }
    public string Status { get; set; } = "Active";
}

internal static class DemoData
{
    private const string RuntimeFileName = "payroll-users.csv";

    public static string FindRuntimeCsv()
    {
        var explicitPath = Environment.GetEnvironmentVariable("AAP_PAYROLL_USERS_CSV");
        if (!string.IsNullOrWhiteSpace(explicitPath))
        {
            EnsureRuntimeFile(explicitPath);
            return explicitPath;
        }

        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null)
        {
            var candidate = Path.Combine(directory.FullName, RuntimeFileName);
            if (File.Exists(candidate))
            {
                return candidate;
            }
            directory = directory.Parent;
        }

        var current = Path.Combine(Directory.GetCurrentDirectory(), RuntimeFileName);
        EnsureRuntimeFile(current);
        return current;
    }

    public static List<UserRecord> Load(string path)
    {
        EnsureRuntimeFile(path);
        return File.ReadAllLines(path)
            .Skip(1)
            .Where(line => !string.IsNullOrWhiteSpace(line))
            .Select(Parse)
            .ToList();
    }

    public static void Save(string path, IEnumerable<UserRecord> users)
    {
        var lines = new List<string>
        {
            "employee_id,email,display_name,department,manager,status,account_type,roles",
        };
        lines.AddRange(users.OrderBy(user => user.EmployeeId).Select(ToCsv));
        File.WriteAllLines(path, lines, Encoding.UTF8);
    }

    private static void EnsureRuntimeFile(string path)
    {
        if (File.Exists(path))
        {
            return;
        }

        var seed = FindSeedCsv(path);
        Directory.CreateDirectory(Path.GetDirectoryName(path) ?? ".");
        File.Copy(seed, path);
    }

    private static string FindSeedCsv(string runtimePath)
    {
        var fileName = "payroll-users.seed.csv";
        var runtimeDir = Path.GetDirectoryName(runtimePath);
        if (!string.IsNullOrWhiteSpace(runtimeDir))
        {
            var sibling = Path.Combine(runtimeDir, fileName);
            if (File.Exists(sibling))
            {
                return sibling;
            }
        }

        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null)
        {
            var candidate = Path.Combine(directory.FullName, fileName);
            if (File.Exists(candidate))
            {
                return candidate;
            }
            directory = directory.Parent;
        }

        throw new FileNotFoundException("Payroll seed CSV not found.", fileName);
    }

    private static UserRecord Parse(string line)
    {
        var cells = SplitCsv(line);
        return new UserRecord
        {
            EmployeeId = cells[0],
            Email = cells[1],
            DisplayName = cells[2],
            Department = cells[3],
            Manager = cells[4],
            Status = cells[5],
            AccountType = cells[6],
            Roles = cells[7].Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
                .ToHashSet(StringComparer.OrdinalIgnoreCase),
        };
    }

    private static string ToCsv(UserRecord user)
    {
        var roles = string.Join(";", user.Roles.OrderBy(role => role));
        return string.Join(",", new[]
        {
            Escape(user.EmployeeId),
            Escape(user.Email),
            Escape(user.DisplayName),
            Escape(user.Department),
            Escape(user.Manager),
            Escape(user.Status),
            Escape(user.AccountType),
            Escape(roles),
        });
    }

    private static string[] SplitCsv(string line)
    {
        var values = new List<string>();
        var current = new StringBuilder();
        var inQuotes = false;
        for (var i = 0; i < line.Length; i++)
        {
            var ch = line[i];
            if (ch == '"')
            {
                if (inQuotes && i + 1 < line.Length && line[i + 1] == '"')
                {
                    current.Append('"');
                    i++;
                }
                else
                {
                    inQuotes = !inQuotes;
                }
                continue;
            }
            if (ch == ',' && !inQuotes)
            {
                values.Add(current.ToString());
                current.Clear();
                continue;
            }
            current.Append(ch);
        }
        values.Add(current.ToString());
        return values.ToArray();
    }

    private static string Escape(string value)
    {
        if (!value.Contains(',') && !value.Contains('"') && !value.Contains('\n'))
        {
            return value;
        }

        return "\"" + value.Replace("\"", "\"\"") + "\"";
    }
}
