FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY web web
RUN useradd --uid 1000 wlink && mkdir data && chown wlink data
USER wlink
ENV HOST=0.0.0.0 PORT=8000 PYTHONUNBUFFERED=1
CMD ["python", "-m", "app.main"]
