# Container image for the secure records API (hardened runtime: non-root, minimal base, no shell tools added)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY kms_sim.py audit_log.py auth.py secure_api.py ./
USER 10001
EXPOSE 8080
# TLS is terminated at the load balancer / service mesh (mTLS between services); never bake secrets into the image.
CMD ["uvicorn", "secure_api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
