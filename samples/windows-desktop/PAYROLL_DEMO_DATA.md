# Payroll Demo Data

The Payroll Management App uses:

- `payroll-users.seed.csv` as the reset source
- `payroll-users.csv` as the mutable runtime file
- `reset-payroll-data.ps1` to restore the runtime file

Roles:

- Payroll Viewer
- Payroll Processor
- Payroll Approver
- Payroll Auditor
- Payroll Admin

Useful ticket scenarios:

| Scenario | Employee | Action | Role | Why it works |
| --- | --- | --- | --- | --- |
| `standard-grant` | E1007 | grant | Payroll Viewer | Active human without Payroll Viewer |
| `standard-remove` | E1008 | remove | Payroll Viewer | Active human with Payroll Viewer |
| `elevated-admin-grant` | E1018 | grant | Payroll Admin | Active human without Payroll Admin; requires `CONFIRM` |
| `disable-account` | E1010 | disable |  | Active human account; requires `CONFIRM` |

The CLI reads this CSV and can create one of the scenarios without manually entering employee data.
