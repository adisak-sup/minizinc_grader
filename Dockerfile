# Web + worker image (the worker only adds the Docker CLI usage; the socket is mounted for it alone)
FROM docker:29-cli AS dockercli

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
RUN useradd --uid 10001 --create-home app
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY manage.py ./
COPY grader grader
COPY core core
RUN DJANGO_DEBUG=1 python manage.py collectstatic --noinput -v0
ARG GIT_SHA=dev
ENV GIT_SHA=$GIT_SHA
USER app
EXPOSE 8000
CMD ["gunicorn", "grader.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "2", "--timeout", "60", "--access-logfile", "-"]
