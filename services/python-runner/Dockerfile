FROM python:3.12-alpine AS builder
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /build
RUN apk upgrade --no-cache \
    && python -m pip install --no-cache-dir --upgrade pip==26.3.1 setuptools
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: --prefix=/install -r requirements.txt

FROM python:3.12-alpine
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
RUN apk upgrade --no-cache \
    && addgroup -S runner \
    && adduser -S -G runner runner \
    && rm -rf /usr/local/lib/python3.12/site-packages/pip \
              /usr/local/lib/python3.12/site-packages/pip-*.dist-info \
              /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.12
COPY --from=builder /install /usr/local
COPY --chown=runner:runner app ./app
USER runner:runner
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
