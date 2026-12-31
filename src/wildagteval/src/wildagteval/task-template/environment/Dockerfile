FROM python:3.10-slim

WORKDIR /app

# The API reference for this setting: upstream's prompt file at the pinned commit,
# checked against its sha256. Upstream's code and data run in the separate
# wildagt-runtime service, not in this container.
RUN python3 -c "import hashlib, urllib.request; d = urllib.request.urlopen('https://raw.githubusercontent.com/Demon-JieHao/WildAGTEval/{upstream_commit}/API_Complexity/extracted_api/{prompt_file}', timeout=120).read(); assert hashlib.sha256(d).hexdigest() == '{prompt_sha256}', 'api reference checksum mismatch'; open('/app/api_reference.md', 'wb').write(d)"

COPY wildagt /usr/local/bin/wildagt
RUN chmod 755 /usr/local/bin/wildagt

ENV WILDAGT_URL=http://wildagt-runtime:8000
