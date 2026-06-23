FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends s3270 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY agents/mainframe/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY agents/mainframe/agent.py /app/agent.py

ENV AAP_MAINFRAME_TERMINAL_DRIVER=py3270
CMD ["python", "/app/agent.py", "--once"]
