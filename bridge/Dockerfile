FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY server.py /app/server.py
COPY validator.py /app/validator.py
COPY brand_dict.py /app/brand_dict.py
COPY series_fill.py /app/series_fill.py
COPY photos.py /app/photos.py
# Host-side pipeline executor (runs on the host, never executed here):
# copied in so the container test suite covers the batch/validation path.
COPY host_executor.py /app/host_executor.py
COPY tests/ /app/tests/

EXPOSE 8765

CMD ["python", "/app/server.py"]
