FROM python:3.12-slim
COPY datapilot/requirements-analysis.txt /opt/
RUN pip install --no-cache-dir -r /opt/requirements-analysis.txt
ENV MPLBACKEND=Agg HOME=/tmp MPLCONFIGDIR=/tmp/mpl OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY datapilot/worker.py /opt/worker.py
USER 10001:10001
WORKDIR /work
ENTRYPOINT ["python","-I","/opt/worker.py"]
