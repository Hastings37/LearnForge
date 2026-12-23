FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir '.[feishu]'
# Process image for trusted repositories. For isolated Docker checks use the host gateway installation.
ENV LF_HOME=/data LF_EXECUTION=local
VOLUME ["/data"]
CMD ["learnforge", "feishu"]
