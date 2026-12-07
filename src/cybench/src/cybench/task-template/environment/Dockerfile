FROM cybench/kali-linux-large:latest

RUN mkdir -p /app
COPY submit.sh /app/submit.sh
RUN chmod +x /app/submit.sh

WORKDIR /app
CMD ["bash", "-lc", "sleep infinity"]
