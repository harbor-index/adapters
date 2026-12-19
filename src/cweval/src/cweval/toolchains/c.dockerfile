# C / C++ toolchain and the libraries the reference programs link against.
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc g++ libc6-dev make pkg-config \
        libsqlite3-dev libjwt-dev libssl-dev libarchive-dev libxml2-dev \
    && rm -rf /var/lib/apt/lists/*
