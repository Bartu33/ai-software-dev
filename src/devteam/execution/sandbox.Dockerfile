# Sandbox image for verifying generated code (design §8.1).
# Build it with:  python -m devteam.execution.sandbox build
FROM python:3.12-slim

RUN pip install --no-cache-dir \
        "pytest==9.2.0" "pytest-timeout==2.4.0" "ruff==0.17.6" "mypy==2.4.1" \
 && useradd -u 1000 -m runner \
 && mkdir /work && chown root:root /work

COPY runner.py /opt/runner.py

USER runner
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
WORKDIR /work
ENTRYPOINT ["python", "/opt/runner.py"]
