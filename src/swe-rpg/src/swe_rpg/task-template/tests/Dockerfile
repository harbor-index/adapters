RUN if ! PATH=/usr/local/bin:/usr/bin:/bin command -v python3 >/dev/null 2>&1; then \
        if command -v apt-get >/dev/null 2>&1; then \
            (apt-get -o Acquire::AllowReleaseInfoChange=true update || true) && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*; \
        elif command -v apk >/dev/null 2>&1; then apk add --no-cache python3; \
        elif command -v dnf >/dev/null 2>&1; then dnf install -y python3; \
        elif command -v yum >/dev/null 2>&1; then yum install -y python3; \
        else echo "no supported package manager to install python3" >&2; exit 1; fi; \
    fi

RUN set -eu; \
    echo 'swebuild:x:61543:' >> /etc/group; \
    echo 'swebuild:x:61543:61543::/home/swebuild:/bin/bash' >> /etc/passwd; \
    mkdir -p /home/swebuild; \
    for cache in .m2 .gradle .ivy2 .sbt; do \
        if [ -d "/root/$cache" ]; then mv "/root/$cache" /home/swebuild/; fi; \
    done; \
    chown -Rh 61543:61543 /home/swebuild; \
    PATH=/usr/local/bin:/usr/bin:/bin python3 -I -S -c 'import ctypes, pwd; assert pwd.getpwnam("swebuild").pw_uid == 61543'

COPY . /tests/
RUN chown root:root /tests && chmod 700 /tests
