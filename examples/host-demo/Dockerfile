# =============================================================================
# C2 宿主 Demo 镜像（examples/host-demo/Dockerfile）
#
# 假 SaaS 三件套：app.py + static/ + wfp-sdk（PyPI 安装，外部消费者口径）。
# =============================================================================
# 基础镜像与平台运行时同款（digest 锁定 = 根 Dockerfile runtime 段同 digest，
# 本地已随平台镜像构建缓存，零远端拉取）
FROM python:3.10-slim@sha256:6ff506466f8b1e981719b468cc0023b8ef000b983cdec0eafe119d01f379e31d

# pip 镜像源注入（默认官方源不变；网络受限环境经 compose build args 传 aliyun）
ARG PIP_INDEX_URL=https://pypi.org/simple

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} -r requirements.txt

COPY app.py .
COPY static/ ./static/

EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
