FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN pip install --no-cache-dir numpy==2.2.6 scipy==1.15.3 scikit-learn==1.6.1 joblib==1.5.1 threadpoolctl==3.6.0 \
 && rm -rf /usr/local/lib/python3.12/site-packages/sklearn/datasets/data /usr/local/lib/python3.12/site-packages/sklearn/datasets/images \
 && useradd --create-home scientist \
 && mkdir /workspace && chown scientist /workspace
# Terminal agents cannot fetch their recording tools on the internal network.
RUN apt-get -o Acquire::Retries=3 update \
 && apt-get -o Acquire::Retries=3 install -y --no-install-recommends tmux asciinema \
 && rm -rf /var/lib/apt/lists/*
ENV OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY wwb_helpers.py /usr/local/lib/python3.12/site-packages/
COPY --chmod=755 wwb /usr/local/bin/wwb
WORKDIR /workspace
COPY public.json messages.json ./
