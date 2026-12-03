FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    # Chặn vnai (vnstock) ghi cấu hình AI/global + tắt telemetry
    VNSTOCK_DISABLE_GLOBAL_AGENT=1 \
    VNSTOCK_DISABLE_AGENT_SETUP=1 \
    VNSTOCK_TELEMETRY=off \
    # Token TCBS nằm trong volume /data (bootstrap 1 lần rồi copy vào)
    MDS_TCBS_TOKEN_FILE=/data/tcbs_tokens.json

# vnstock (nguồn FA dự phòng cuối) khá nặng (pandas/seaborn) -> bật/tắt qua build arg.
# PHẢI cài qua index riêng: vnstock 5.x không có trên PyPI, còn bản 4.x trên PyPI đã hết
# hạn license từ 10/11/2026. Đặt INSTALL_VNSTOCK=0 nếu không cần (FA vẫn chạy qua VNDirect).
ARG INSTALL_VNSTOCK=1
ARG VNSTOCK_INDEX=https://vnstocks.com/api/packages

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_VNSTOCK" = "1" ]; then \
         pip install --no-cache-dir --extra-index-url "$VNSTOCK_INDEX" "vnstock>=5.0,<6"; \
       fi

COPY src ./src
COPY symbols ./symbols
RUN mkdir -p /data

EXPOSE 8000
# HEALTHCHECK dùng LIVENESS (/health/live), KHÔNG dùng /health/ready: ready phụ thuộc
# nguồn ngoài (VNDirect/Yahoo), mạng chập một lúc là orchestrator restart container oan
# trong khi tiến trình vẫn tốt. Readiness để load balancer gọi: GET /health/ready (503
# khi thiếu nguồn); soi chi tiết từng nguồn: GET /health/deps.
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live').status==200 else 1)"

CMD ["uvicorn", "market_data.api:app", "--host", "0.0.0.0", "--port", "8000"]
