FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY publisher.py subscriber.py ./

RUN useradd --create-home --uid 1000 app
USER app

CMD ["python", "publisher.py"]
