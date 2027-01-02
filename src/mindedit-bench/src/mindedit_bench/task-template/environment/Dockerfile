FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
WORKDIR /app
RUN useradd --create-home --shell /bin/bash agent && chown agent:agent /app
COPY view1.jpg view2.jpg view3.jpg question.txt ./
