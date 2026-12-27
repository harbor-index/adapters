FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
# The agent's handle on the desktop computer (screen, mouse, keyboard, shell, file transfer).
COPY desktop /usr/local/bin/desktop
RUN chmod +x /usr/local/bin/desktop
WORKDIR /app
