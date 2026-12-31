FROM python:3.11.13-slim-bookworm@sha256:86adf8dbadc3d6e82ee5dd2c74bec2e1c2467cdad47886280501df722372d2e1
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1
ENV NLTK_DATA=/opt/nltk_data
RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY install_nltk_data.py nltk_resources.json /tmp/
RUN python /tmp/install_nltk_data.py /tmp/nltk_resources.json /opt/nltk_data
WORKDIR /app
COPY solution.py /app/solution.py
