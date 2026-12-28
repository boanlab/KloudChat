FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
# pip removed after use: unused at run time, and it vendors an old setuptools
RUN pip install -r /app/requirements.txt && pip uninstall -y pip

COPY app.py store.py /app/

EXPOSE 8080

# No access log: its request line would carry every search term
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
