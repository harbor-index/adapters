FROM {image}
USER root
{remove}{cleanup}WORKDIR /workspace
COPY test.sh grade.py meta.json /tests/
COPY hidden /tests/hidden/
RUN chmod 755 /tests/test.sh
