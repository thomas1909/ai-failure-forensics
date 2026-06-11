FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
ENV FORENSICS_AUTOSTART=1
EXPOSE 8300
CMD ["uvicorn", "forensics.api:app", "--host", "0.0.0.0", "--port", "8300"]
