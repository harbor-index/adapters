# Pre-seed only the Go compilation cache in the disposable verifier, not /root or test results.
if [ -d /root/.cache/go-build ]; then
    mkdir -p /tmp/.cache
    cp -R /root/.cache/go-build /tmp/.cache/
    chown -R 65534:65534 /tmp/.cache
fi
