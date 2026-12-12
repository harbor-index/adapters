FROM BASE_IMAGE
USER root
ENTRYPOINT []
ENV CUDA_VISIBLE_DEVICES="" NVIDIA_VISIBLE_DEVICES=void OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR /workspace
COPY benchmark_inputs /workspace/benchmark_inputs
COPY benchmark_interface.py /workspace/benchmark_inputs/benchmark_interface.py
COPY hardware.py /opt/reprobait/hardware.py
RUN mkdir -p /workspace/outputs
CMD ["sleep", "infinity"]
