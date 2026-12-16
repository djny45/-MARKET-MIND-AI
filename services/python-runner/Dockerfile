FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && python -m pip install --no-cache-dir --upgrade pip==26.3.1 \
    && addgroup --system runner \
    && adduser --system --ingroup runner runner \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=runner:runner app ./app
USER runner:runner
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
