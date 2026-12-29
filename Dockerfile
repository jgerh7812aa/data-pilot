FROM python:3.12-slim
COPY datapilot/requirements-analysis.txt /opt/
RUN pip install --no-cache-dir -r /opt/requirements-analysis.txt
ENV MPLBACKEND=Agg HOME=/tmp MPLCONFIGDIR=/tmp/mpl OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN mkdir -p /workspace && chown 10001:10001 /workspace
USER 10001:10001
WORKDIR /workspace
