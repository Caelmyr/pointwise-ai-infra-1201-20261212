FROM python:3.11-slim

WORKDIR /app
COPY . /app
ENV PYTHONPATH=/app/src
EXPOSE 24390
CMD ["python3", "-m", "coolantproof", "serve", "--db", "/tmp/coolant.sqlite3", "--host", "0.0.0.0", "--port", "24390"]
