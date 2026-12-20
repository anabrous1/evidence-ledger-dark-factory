# Run Exposure

Build and start the service:

```sh
docker build -t exposure .
docker run --rm -p 8080:8080 -e PORT=8080 -v exposure-data:/data exposure
```

The HTTP API is ready at `http://localhost:8080/health`.
