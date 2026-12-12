FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 make \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# Build the warehouse and models at image build time: the container is self-contained.
RUN python -W ignore -m novashop all

EXPOSE 8000 8501
CMD ["uvicorn", "novashop.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
