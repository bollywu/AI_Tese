FROM python:3.12-slim
WORKDIR /app
COPY aicoverage/ /app/aicoverage/
USER 65534:65534
