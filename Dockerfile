FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SKYWAVE_DATA_DIR=/var/lib/skywave
WORKDIR /opt/skywave
COPY requirements.lock .
RUN python -m pip install --no-cache-dir -r requirements.lock \
    && groupadd --system --gid 10001 skywave \
    && useradd --system --uid 10001 --gid skywave --home-dir /var/lib/skywave skywave \
    && install -d -m 0700 -o skywave -g skywave /var/lib/skywave
COPY *.py ./
COPY static ./static
COPY templates ./templates
USER 10001:10001
EXPOSE 8000
CMD ["python","manage.py","serve","--host","0.0.0.0","--port","8000","--no-worker"]

