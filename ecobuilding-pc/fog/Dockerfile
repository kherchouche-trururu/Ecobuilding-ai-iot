FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY fog/ /app/fog/
COPY cloud/edge_model.json /app/cloud/edge_model.json
EXPOSE 8000
CMD ["python", "-u", "fog/service.py", "--broker", "mosquitto"]
