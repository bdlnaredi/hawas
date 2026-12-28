FROM python:3.13-alpine
RUN apk add --no-cache ffmpeg
WORKDIR /app
COPY app/ /app/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
VOLUME /config
EXPOSE 2707
HEALTHCHECK --interval=60s --timeout=5s CMD wget -qO- http://127.0.0.1:2707/api/status || exit 1
CMD ["python", "server.py"]
