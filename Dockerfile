FROM mcr.microsoft.com/playwright/python:v1.62.0-noble
WORKDIR /app
COPY requirements.txt mahi.py ./
RUN pip install --no-cache-dir -r requirements.txt && mkdir -p /app/data && chown -R pwuser:pwuser /app
USER pwuser
ENV PYTHONUNBUFFERED=1
ENV DB_PATH=/app/data/monitor.sqlite3
EXPOSE 10000
CMD ["python", "mahi.py"]
