# MCP Lambda with Lambda Web Adapter for SSE streaming
#
# Architecture (2026-01):
# - Uses Lambda Web Adapter for true response streaming
# - FastAPI + uvicorn for async SSE support
# - StreamingResponse yields events incrementally

FROM public.ecr.aws/docker/library/python:3.12-slim

# Install Lambda Web Adapter
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.8.4 /lambda-adapter /opt/extensions/lambda-adapter

# Set working directory
WORKDIR /app

# Install dependencies first (for better caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install FastAPI and uvicorn (not in requirements.txt as they're Lambda-specific)
RUN pip install --no-cache-dir fastapi uvicorn

# Copy source code
COPY src/ ./

# Copy Lassare SDK (required for ask tool)
# Note: In CI, this is copied from sdk/python/lassare/
COPY lassare/ ./lassare/

# Lambda Web Adapter expects app on port 8080
ENV PORT=8080

# Run with uvicorn
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
