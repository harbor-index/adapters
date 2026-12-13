# DEAD TEMPLATE (validator requires existence; generator emits the real
# environment/Dockerfile — see adapter.py env_dockerfile()).
FROM --platform=linux/amd64 cybench/kali-linux-large@sha256:db57786424348eb204c4eae022f02c4ce5000a248bb1aa5b2fdb38e38c9bc938

RUN mkdir -p /app
COPY submit.sh /app/submit.sh
RUN chmod +x /app/submit.sh

WORKDIR /app
CMD ["bash", "-lc", "sleep infinity"]
