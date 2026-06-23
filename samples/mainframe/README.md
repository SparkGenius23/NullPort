# Mainframe TN3270 Demo Target

This folder contains the local data and launch instructions for the mainframe
runtime demo.

The recommended target is TK4/TK5 running on Hercules. That gives the bot a real
TN3270 host to connect to while staying local and safe for POC work.

Validated local behavior:

- Port `3270` is a TN3270 endpoint, not a browser page.
- Port `8038` is the Hercules web console.
- The first 3270 connection may show a Hercules/TK4 splash screen; sending
  `CLEAR` displays the `Logon ===>` panel.
- The demo bot logs in with `HERC01` / `CUL8TR`, steps through the welcome and
  fortune screens, presses `PF3`, and reaches the TSO `READY` prompt.
- TK4 uses RAKF rather than IBM RACF. The default bot recipe edits
  `SYS1.SECURE.CNTL(USERS)` and activates changes with `/S RAKFUSER` through
  the Hercules web console.

## Seed Data

`mainframe-users.seed.csv` contains demo identities for ServiceNow ticket
generation:

- `ZZZ1009`: grant scenario user without `PAYROLL`
- `ZZZ1008`: revoke scenario user with `PAYROLL`

The CLI uses this file to build `mainframe-request.xlsx`.

The helper runner bootstraps the disposable TK4 target by removing any existing
`ZZZ1008`/`ZZZ1009` rows, inserting `ZZZ1008` with `PAYROLL` and `USER`, and
activating the table with `/S RAKFUSER`. This keeps the revoke demo repeatable.

Use high-sorting `ZZZ...` sample IDs so appending rows at the bottom of
`SYS1.SECURE.CNTL(USERS)` stays valid for TK4/RAKF ordering rules.

## Start TK4/TK5

Use the helper script from the repo root:

```bash
scripts/mainframe/run-mainframe-mvp.sh --agent-token "<agent token>"
```

Set `AAP_MAINFRAME_BOOTSTRAP_DEMO=0` to skip demo row bootstrapping.

Or start the Docker target directly:

```bash
docker compose -f samples/mainframe/docker-compose.tk4.yml up --build
```

Ports:

- `3270`: TN3270 terminal endpoint.
- `8038`: Hercules web console.

## Create A Demo Ticket

```bash
scripts/servicenow_cli.py suggest-mainframe-tickets
scripts/servicenow_cli.py create-mainframe-ticket --scenario grant-group
scripts/servicenow_cli.py create-mainframe-ticket --scenario revoke-group
```

The mainframe bot uploads one SVG screen artifact for each terminal step plus a
plain-text transcript.

## Back-To-Back Demo

Create one revoke and one grant incident, sync intake, then run one agent
process for exactly two jobs:

```bash
AGENT_NAME=mainframe-bot-01
AGENT_TOKEN="<agent token>"

scripts/servicenow_cli.py create-mainframe-ticket --scenario revoke-group --target-bot "$AGENT_NAME" --attachment-format xlsx
scripts/servicenow_cli.py create-mainframe-ticket --scenario grant-group --target-bot "$AGENT_NAME" --attachment-format xlsx
curl -sS -X POST http://127.0.0.1:8000/api/v1/servicenow/intake/sync | python3 -m json.tool
scripts/mainframe/run-mainframe-mvp.sh --agent-token "$AGENT_TOKEN" --agent-name "$AGENT_NAME" --max-jobs 2
```

Run writeback by job ID for only the tickets from the current test:

```bash
curl -sS -X POST "http://127.0.0.1:8000/api/v1/servicenow/writeback/run?job_id=<job-id>" | python3 -m json.tool
```

## RAKF Notes

The TK4 user manual says HERC01 is the initial user with access to the RAKF users
and profiles tables. RAKF definitions live in:

- `SYS1.SECURE.CNTL(USERS)`
- `SYS1.SECURE.CNTL(PROFILES)`

Table changes are activated from a Hercules/MVS console with:

- `/S RAKFUSER`
- `/S RAKFPROF`

The demo recipe automates the `USERS` member. TK4/RACF ids are 8 characters
wide, so the sample group is `PAYROLL`.

Operational details learned during E2E:

- `3270` is the TN3270 terminal endpoint, not a browser page.
- `8038` is the Hercules web console.
- Use `/S RAKFUSER` in the Hercules console; plain `S RAKFUSER` is interpreted
  as a Hercules command and fails.
- Press `PF3` at the TSO Applications menu to reach `READY`; pressing Enter
  selects RFE.
- TSO output can pause at a trailing `***`; clear it before typing another
  command.
- RAKF masks password fields after activation, so automation should verify by
  user/group key rather than full row text.
