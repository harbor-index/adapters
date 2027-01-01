# Python 3.12.7 and pytest 8.4.2; the other packages are the ones that a test file or a module may import.
FROM python:3.12.7-slim@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d

RUN pip install --no-cache-dir --disable-pip-version-check \
    pytest==8.4.2 iniconfig==2.1.0 packaging==25.0 pluggy==1.6.0 Pygments==2.19.2
RUN pip install --no-cache-dir --disable-pip-version-check \
    PyYAML==6.0.2 toml==0.10.2 numpy==2.3.3 requests==2.32.5 \
    certifi==2025.8.3 charset-normalizer==3.4.3 idna==3.10 urllib3==2.5.0

ENV PYTHONHASHSEED=0

# task.yaml (title and description), tests_public/ and a stub src/solution.py
WORKDIR /app
COPY workspace/ /app/
