FROM python:3.12-alpine
WORKDIR /srv
COPY app.py loadgen.py ./
RUN adduser -D -u 10001 svc
USER svc
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
# Docker marks the container unhealthy, but plain Docker never restarts an
# unhealthy container by itself - that gap is what the remediator closes.
HEALTHCHECK --interval=5s --timeout=2s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/health >/dev/null || exit 1
CMD ["python", "app.py"]
