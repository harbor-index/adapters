FROM python:3.13-slim

WORKDIR /workspace

# The persona's {history_size}-token chat history, rendered from the pinned HF dataset.
# This is the only task file in the image: the ground truth is in tests/,
# which Harbor uploads only at verification time.
COPY chat_history.md /app/chat_history.md
