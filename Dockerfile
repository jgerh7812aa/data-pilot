FROM python:3.12-slim
COPY datapilot/requirements-analysis.txt /opt/
RUN pip install --no-cache-dir -r /opt/requirements-analysis.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
ENV MPLBACKEND=Agg HOME=/tmp MPLCONFIGDIR=/tmp/mpl OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN mkdir -p /workspace && chown 1001:1001 /workspace
USER 1001:1001
WORKDIR /workspace
