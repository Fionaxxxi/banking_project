FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
RUN pip install --no-cache-dir python-multipart==0.0.32
COPY . /app
ENV PYTHONPATH=/app/agent:/app/data-pipeline:/app/toolset
EXPOSE 8000
CMD ["python", "agent/app.py"]
