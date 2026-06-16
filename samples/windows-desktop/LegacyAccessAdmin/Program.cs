using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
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
    private readonly Dictionary<string, UserRecord> _users = SeedUsers();
    private readonly string[] _availableRoles =
    {
        "Payroll Viewer",
        "Inventory Clerk",
        "Finance Approver",
        "System Admin",
    };

    private TextBox _search = null!;
    private Button _searchButton = null!;
    private TextBox _employee = null!;
    private TextBox _displayName = null!;
    private TextBox _department = null!;
    private TextBox _accountType = null!;
    private TextBox _adminCount = null!;
    private TextBox _currentRoles = null!;
    private ComboBox _grantRole = null!;
    private ComboBox _removeRole = null!;
    private Button _grantButton = null!;
    private Button _removeButton = null!;
    private Button _disableButton = null!;
    private Label _status = null!;

    private UserRecord? _selected;

    public MainForm()
    {
        Text = "Legacy Access Admin";
        Name = "frmLegacyAccessAdmin";
        StartPosition = FormStartPosition.CenterScreen;
        Size = new Size(940, 620);
        MinimumSize = new Size(850, 560);
        BuildUi();
        ShowWelcomeState();
    }

    private void BuildUi()
    {
        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(18),
            RowCount = 6,
            ColumnCount = 1,
        };
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 54));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 120));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 72));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 72));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
        Controls.Add(root);

        var header = new Label
        {
            Text = "Legacy Access Admin",
            Dock = DockStyle.Fill,
            Font = new Font(Font.FontFamily, 18, FontStyle.Bold),
            TextAlign = ContentAlignment.MiddleLeft,
        };
        root.Controls.Add(header, 0, 0);

        var searchPanel = new GroupBox { Text = "User Search", Dock = DockStyle.Fill };
        var searchLayout = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.LeftToRight,
            Padding = new Padding(12, 20, 12, 10),
            WrapContents = false,
        };
        searchPanel.Controls.Add(searchLayout);
        root.Controls.Add(searchPanel, 0, 1);

        searchLayout.Controls.Add(new Label
        {
            Text = "Employee ID",
            Width = 95,
            TextAlign = ContentAlignment.MiddleLeft,
        });
        _search = TextBox("txtEmployeeId", width: 180);
        searchLayout.Controls.Add(_search);
        _searchButton = Button("btnSearch", "Search", width: 120);
        _searchButton.Click += (_, _) => SearchUser();
        searchLayout.Controls.Add(_searchButton);

        var details = new GroupBox { Text = "Access Record", Dock = DockStyle.Fill };
        var grid = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(12),
            ColumnCount = 4,
            RowCount = 5,
        };
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 120));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 120));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        details.Controls.Add(grid);
        root.Controls.Add(details, 0, 2);

        AddReadOnlyField(grid, "Employee", out _employee, "txtSelectedEmployee", 0, 0);
        AddReadOnlyField(grid, "Name", out _displayName, "txtDisplayName", 2, 0);
        AddReadOnlyField(grid, "Department", out _department, "txtDepartment", 0, 1);
        AddReadOnlyField(grid, "Account Type", out _accountType, "txtAccountType", 2, 1);
        AddReadOnlyField(grid, "Admin Count", out _adminCount, "txtAdminCount", 0, 2);

        grid.Controls.Add(new Label { Text = "Current Roles", Dock = DockStyle.Fill }, 0, 3);
        _currentRoles = TextBox("txtCurrentRoles", multiline: true);
        _currentRoles.ReadOnly = true;
        _currentRoles.ScrollBars = ScrollBars.Vertical;
        grid.SetColumnSpan(_currentRoles, 3);
        grid.Controls.Add(_currentRoles, 1, 3);

        var grantPanel = new GroupBox { Text = "Grant Access", Dock = DockStyle.Fill };
        var grantFlow = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12, 18, 12, 10) };
        grantPanel.Controls.Add(grantFlow);
        _grantRole = Combo("cmbGrantRole", _availableRoles);
        _grantButton = Button("btnGrantRole", "Grant Role", width: 140);
        _grantButton.Click += (_, _) => GrantRole();
        grantFlow.Controls.Add(_grantRole);
        grantFlow.Controls.Add(_grantButton);
        root.Controls.Add(grantPanel, 0, 3);

        var removePanel = new GroupBox { Text = "Remove Access", Dock = DockStyle.Fill };
        var removeFlow = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12, 18, 12, 10) };
        removePanel.Controls.Add(removeFlow);
        _removeRole = Combo("cmbRemoveRole", Array.Empty<string>());
        _removeButton = Button("btnRemoveRole", "Remove Role", width: 140);
        _removeButton.Click += (_, _) => RemoveRole();
        _disableButton = Button("btnDisableAccount", "Disable Account", width: 150);
        _disableButton.Click += (_, _) => DisableAccount();
        removeFlow.Controls.Add(_removeRole);
        removeFlow.Controls.Add(_removeButton);
        removeFlow.Controls.Add(_disableButton);
        root.Controls.Add(removePanel, 0, 4);

        _status = new Label
        {
            Name = "lblStatus",
            AccessibleName = "lblStatus",
            BorderStyle = BorderStyle.FixedSingle,
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleLeft,
            Padding = new Padding(8, 0, 0, 0),
        };
        root.Controls.Add(_status, 0, 5);

        AcceptButton = _searchButton;
    }

    private void SearchUser()
    {
        var query = _search.Text.Trim();
        if (query.Length == 0)
        {
            ShowWelcomeState();
            SetStatus("Enter an employee ID.");
            return;
        }

        var matches = _users.Values
            .Where(u => u.EmployeeId.Equals(query, StringComparison.OrdinalIgnoreCase)
                        || u.EmployeeId.StartsWith(query, StringComparison.OrdinalIgnoreCase))
            .ToList();
        if (matches.Count == 0)
        {
            _selected = null;
            ClearDetails();
            SetStatus($"User not found: {query}");
            return;
        }

        var exact = matches
            .Where(u => u.EmployeeId.Equals(query, StringComparison.OrdinalIgnoreCase))
            .ToList();
        if (exact.Count == 1)
        {
            _selected = exact[0];
            RenderSelected();
            SetStatus($"Loaded {_selected.EmployeeId}.");
            return;
        }

        _selected = null;
        ClearDetails();
        SetStatus($"Ambiguous search: {matches.Count} users matched {query}.");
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
        if (user.Disabled)
        {
            SetStatus($"Blocked: {user.EmployeeId} is disabled.");
            return;
        }
        if (user.Roles.Contains(role))
        {
            SetStatus($"Already present: {role}.");
            return;
        }

        user.Roles.Add(role);
        RenderSelected();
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
        if (role == "System Admin" && ActiveAdminCount() <= 1)
        {
            SetStatus("Blocked: refusing to remove the final System Admin.");
            return;
        }

        user.Roles.Remove(role);
        RenderSelected();
        SetStatus($"Removed {role} from {user.EmployeeId}.");
    }

    private void DisableAccount()
    {
        if (!RequireSelected(out var user)) return;
        if (user.AccountType != "Human")
        {
            SetStatus($"Blocked: disable for {user.AccountType} accounts requires manual handling.");
            return;
        }
        if (user.Roles.Contains("System Admin") && ActiveAdminCount() <= 1)
        {
            SetStatus("Blocked: refusing to disable the final System Admin.");
            return;
        }

        user.Disabled = true;
        RenderSelected();
        SetStatus($"Disabled {user.EmployeeId}.");
    }

    private bool RequireSelected(out UserRecord user)
    {
        if (_selected is null)
        {
            user = null!;
            SetStatus("Search and load a user before acting.");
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
        _displayName.Text = _selected.DisplayName + (_selected.Disabled ? " (disabled)" : "");
        _department.Text = _selected.Department;
        _accountType.Text = _selected.AccountType;
        _adminCount.Text = ActiveAdminCount().ToString();
        _currentRoles.Text = string.Join(Environment.NewLine, _selected.Roles.OrderBy(r => r));
        _removeRole.Items.Clear();
        _removeRole.Items.AddRange(_selected.Roles.OrderBy(r => r).Cast<object>().ToArray());
        if (_removeRole.Items.Count > 0) _removeRole.SelectedIndex = 0;
        if (_grantRole.Items.Count > 0 && _grantRole.SelectedIndex < 0) _grantRole.SelectedIndex = 0;
    }

    private void ClearDetails()
    {
        foreach (var box in new[] { _employee, _displayName, _department, _accountType, _adminCount, _currentRoles })
        {
            box.Text = "";
        }
        _removeRole.Items.Clear();
    }

    private void ShowWelcomeState()
    {
        ClearDetails();
        SetStatus("Ready. Try E1001, E1002, ADM001, or SVC_PAYROLL.");
    }

    private int ActiveAdminCount()
    {
        return _users.Values.Count(u => !u.Disabled && u.Roles.Contains("System Admin"));
    }

    private void SetStatus(string message)
    {
        _status.Text = message;
        _status.AccessibleDescription = message;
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
            Width = 240,
        };
        combo.Items.AddRange(values.Cast<object>().ToArray());
        if (combo.Items.Count > 0) combo.SelectedIndex = 0;
        return combo;
    }

    private static void AddReadOnlyField(
        TableLayoutPanel grid, string label, out TextBox value, string name, int col, int row)
    {
        grid.Controls.Add(new Label { Text = label, Dock = DockStyle.Fill }, col, row);
        value = TextBox(name);
        value.ReadOnly = true;
        value.Dock = DockStyle.Fill;
        grid.Controls.Add(value, col + 1, row);
    }

    private static Dictionary<string, UserRecord> SeedUsers()
    {
        return new[]
        {
            new UserRecord("E1001", "Anika Rao", "Payroll", "Human", new[] { "Inventory Clerk" }),
            new UserRecord("E1002", "Ben Carter", "Operations", "Human", new[] { "Inventory Clerk", "Payroll Viewer" }),
            new UserRecord("E1003", "Cara Singh", "Finance", "Human", new[] { "Finance Approver" }),
            new UserRecord("ADM001", "Pat Admin", "Platform", "Human", new[] { "System Admin" }),
            new UserRecord("SVC_PAYROLL", "Payroll Batch Job", "Payroll", "Service", new[] { "Payroll Viewer" }),
        }.ToDictionary(u => u.EmployeeId, StringComparer.OrdinalIgnoreCase);
    }
}

internal sealed class UserRecord
{
    public UserRecord(string employeeId, string displayName, string department, string accountType, IEnumerable<string> roles)
    {
        EmployeeId = employeeId;
        DisplayName = displayName;
        Department = department;
        AccountType = accountType;
        Roles = roles.ToHashSet(StringComparer.OrdinalIgnoreCase);
    }

    public string EmployeeId { get; }
    public string DisplayName { get; }
    public string Department { get; }
    public string AccountType { get; }
    public HashSet<string> Roles { get; }
    public bool Disabled { get; set; }
}
