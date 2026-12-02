FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx apache2-utils \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 signalstack

WORKDIR /home/signalstack/app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=signalstack:signalstack app/ app/
COPY --chown=signalstack:signalstack ui/ ui/
COPY --chown=signalstack:signalstack deploy/ deploy/
COPY --chown=signalstack:signalstack .streamlit/ .streamlit/

ENV HOME=/home/signalstack \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SQLITE_PATH=/home/signalstack/data/signal_stack.sqlite3 \
    SIGNAL_STACK_API_URL=http://127.0.0.1:8000

USER signalstack
EXPOSE 7860
HEALTHCHECK --interval=30s --start-period=30s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7860/health', timeout=3).close()"]
CMD ["bash", "deploy/start.sh"]
