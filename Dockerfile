FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
RUN useradd --create-home --uid 10001 appuser

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY agent ./agent
COPY evals ./evals
COPY snapshot ./snapshot

# The image starts with the snapshot's data; mount the pipeline's warehouse and run
# `sync` to use fresher data. The API key is passed in at run time, never built in.
RUN python -m agent sync --from-snapshot && chown -R appuser /app/data
USER appuser

ENTRYPOINT ["python", "-m", "agent"]
CMD ["tables"]
