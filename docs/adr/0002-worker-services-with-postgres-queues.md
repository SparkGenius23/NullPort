# Worker services with PostgreSQL queues

Backend Workers will run as first-class deployment services separate from the FastAPI API process, while Queues remain PostgreSQL-backed logical queues for now. This keeps intake, writeback, and notification delivery independently observable and scalable without introducing Redis, RabbitMQ, Kafka, or Celery before the product needs broker-level throughput or routing.

The selected service shape is `backend-api`, `servicenow-intake-worker`, `servicenow-writeback-worker`, `slack-socket-worker`, and `slack-outbox-worker`. Bots remain separate runtime executors and are not backend Workers.

Worker Health will start as a current-state database record per Worker identity, not an append-only run history. The first dashboard need is to show whether each Worker is alive, what it last processed, and its last error; detailed run history and retention policy are deferred.

Worker services should stay alive and report `missing_config` when their external integration settings are absent, instead of crashing the Compose stack. This keeps local `docker compose up --build` useful without Slack or ServiceNow credentials while still making missing configuration visible in Worker Health and the dashboard.
