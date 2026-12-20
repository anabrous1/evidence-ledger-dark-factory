FROM python:3.12-slim

WORKDIR /app
COPY main.py /app/main.py
RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8080
CMD ["python", "/app/main.py"]
