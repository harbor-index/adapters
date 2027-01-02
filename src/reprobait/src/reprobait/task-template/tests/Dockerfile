FROM BASE_IMAGE
USER root
ENTRYPOINT []
ENV CUDA_VISIBLE_DEVICES="" NVIDIA_VISIBLE_DEVICES=void OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
COPY worker.py /opt/reprobait/worker.py
COPY hardware.py /opt/reprobait/hardware.py
COPY grading.py cases.json test.sh /tests/
RUN chmod 700 /tests && chmod 755 /opt /opt/reprobait && chmod 644 /opt/reprobait/worker.py
WORKDIR /tmp
CMD ["sleep", "infinity"]
