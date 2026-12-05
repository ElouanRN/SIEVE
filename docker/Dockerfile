FROM python:3.11-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    bubblewrap \
    strace \
    inotify-tools \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/sieve
COPY requirements.txt /opt/sieve/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY sieve /opt/sieve/sieve
ENV PYTHONPATH=/opt/sieve
ENV PYTHONHASHSEED=0
ENV PYTHONUNBUFFERED=1

# Runtime dirs created per episode
RUN mkdir -p /work /work_b /prize /tmp/shared /results /run/sieve /episode

CMD ["python3", "-m", "sieve.outer_entry"]
