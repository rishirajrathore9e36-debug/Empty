# WRITTEN BUT NOT RUN: no Docker daemon was available where this was written.
# Build context is the repository root (see ../docker-compose.yml).
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GT_LEGACY_ROOT=/repo
WORKDIR /repo

# The eleven audited legacy scripts, read-only inputs. The loader checks each against its pinned hash.
COPY trader-scanner/scan.py trader-scanner/scan.py
COPY trader-news/news.py trader-news/news.py
COPY trader-entry/entry.py trader-entry/entry.py
COPY trader-exit/exit.py trader-exit/exit.py
COPY trader-timemachine/timemachine.py trader-timemachine/timemachine.py
COPY trader-risk/check.py trader-risk/check.py
COPY trader-budget/size.py trader-budget/size.py
COPY trader-broker/ticket.py trader-broker/ticket.py
COPY trader-alerts/alerts.py trader-alerts/alerts.py
COPY trader-analyst/facts.py trader-analyst/facts.py
COPY trader-pelosi/ptr.py trader-pelosi/ptr.py

COPY terminal/backend /repo/terminal/backend
RUN pip install --no-cache-dir "/repo/terminal/backend[postgres,ws]" \
 && useradd --system --no-create-home goldterm
USER goldterm
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["uvicorn", "goldterm.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
