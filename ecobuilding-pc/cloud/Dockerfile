FROM python:3.12-slim
WORKDIR /app
COPY cloud/server.py /app/cloud/server.py
COPY cloud/edge_model.json /app/cloud/edge_model.json
EXPOSE 8001
CMD ["python", "-u", "cloud/server.py", "--port", "8001"]
