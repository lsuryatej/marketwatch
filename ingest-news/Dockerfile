FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements-finbert.txt ./
RUN pip install --no-cache-dir -r requirements.txt
ARG WITH_FINBERT=false
RUN if [ "$WITH_FINBERT" = "true" ]; then pip install --no-cache-dir -r requirements-finbert.txt; fi
COPY main.py .
ENV PYTHONUNBUFFERED=1 HF_HOME=/tmp/hf
USER nobody
CMD ["python", "main.py"]
