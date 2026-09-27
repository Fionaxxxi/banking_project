FROM python:3.11-slim@sha256:be1575ed968de893bd54f4c56315ff7c4736ce522c1bca08fd521731aafc0d76
WORKDIR /app
COPY requirements.txt /app/requirements.txt
# CPU-only retrieval image: avoid multi-gigabyte CUDA runtime layers.
RUN --mount=type=cache,id=bank-agent-pip,target=/root/.cache/pip \
    pip install --index-url https://download.pytorch.org/whl/cpu torch==2.12.1
RUN --mount=type=cache,id=bank-agent-pip,target=/root/.cache/pip \
    pip install -r /app/requirements.txt
RUN --mount=type=cache,id=bank-agent-pip,target=/root/.cache/pip \
    pip install python-multipart==0.0.32
COPY . /app
ENV PYTHONPATH=/app/agent:/app/data-pipeline:/app/data-persistence:/app/toolset
EXPOSE 8000
CMD ["python", "agent/app.py"]
