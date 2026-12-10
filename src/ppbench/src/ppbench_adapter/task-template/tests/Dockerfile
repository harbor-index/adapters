FROM python:3.12.13-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir 'javascript==1!1.2.6' gymnasium==1.2.3 pydantic-ai-slim==1.67.0 \
    && python -m pip install --no-cache-dir --no-deps \
        'https://github.com/approximatelabs/pencil-puzzle-bench/archive/518012b082873f4d1691e320d2de00a0b896dafa.tar.gz#sha256=2d9c38fdb57ee6910779eba8f043653df8b77559af61c691a8150bce96c2a520'

RUN python -c "from javascript import eval_js; eval_js('1+1')"

WORKDIR /app
COPY . /tests/
RUN chmod +x /tests/test.sh
