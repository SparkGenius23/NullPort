# Backend-owned Flow Trace

Flow Trace will be assembled by backend APIs rather than reconstructed only in the frontend. The backend owns correlation between Slack Access Requests, ServiceNow Tickets, Automation Jobs, Bot events, Evidence, writeback events, Ticket Threads, and Slack Outbox records, so the dashboard and Slack status summaries can consume one consistent request trace without duplicating domain rules.

The first API shape should support lookup by ServiceNow ticket number, Automation Job id, and Slack Access Request id. It should handle multi-job tickets, failed parsing, writeback failures, Slack-origin tickets, and ServiceNow-origin tickets.
