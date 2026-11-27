FROM python:3.12-alpine
WORKDIR /srv
COPY remediator.py ./
RUN adduser -D -u 10001 svc
USER svc
ENV PYTHONUNBUFFERED=1
EXPOSE 9095
HEALTHCHECK --interval=10s --timeout=2s --retries=3 \
  CMD wget -qO- http://127.0.0.1:9095/health >/dev/null || exit 1
CMD ["python", "remediator.py"]
