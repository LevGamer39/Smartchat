FROM python:3.14-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Заранее качаем STT-модель, чтобы первый голос не зависел от сети и не ждал загрузку.
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

COPY . .
RUN mkdir -p /app/data

CMD ["python", "-m", "app.main"]
