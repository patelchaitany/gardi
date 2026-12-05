FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY gardi gardi
COPY static static
# SERVICE=metro (dashboard + key holder + Gemini) or SERVICE=aggregator (untrusted compute)
ENV SERVICE=metro
CMD exec uvicorn gardi.${SERVICE}:app --host 0.0.0.0 --port ${PORT:-8080} --timeout-keep-alive 120
