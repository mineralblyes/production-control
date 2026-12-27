FROM python:3.14.11-slim-trixie

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .
