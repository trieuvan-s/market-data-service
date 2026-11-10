# Kiến trúc: 1 CORE — 3 SURFACES cho 3 dự án

Nguyên tắc: **một lõi dùng chung + ba bề mặt phân phối độc lập.** Kết nối trực tiếp ở nơi
cần độ trễ thấp; không dựng "server trung tâm" ôm hết. Ba bề mặt là ba tiến trình riêng,
cùng import package `market_data` → chạy độc lập hoặc đồng thời, không cái nào kéo sập cái nào.

```
                     CORE  (src/market_data)
        providers(eod) • realtime(stub) • indicators • router • models
              │                    │                     │
   ┌──────────▼─────┐   ┌──────────▼────────┐   ┌────────▼─────────────┐
   │ SURFACE amibroker│  │ SURFACE realtime  │   │ SURFACE api          │
   │ CLI+OLE+Task     │  │ stream client     │   │ FastAPI (giá/chỉ báo)│
   └──────────────────┘  └───────────────────┘   └──────────────────────┘
      Dự án 3               Dự án 2                  Dự án 1 (một phần)
      AmiBroker EOD         Trading bot VN30          Trợ lý (giá/PTKT)
```

## Bản đồ dự án → nguồn → kết nối

| Dự án | Cần gì | Nguồn | Kết nối | Nhịp |
|---|---|---|---|---|
| **1. Trợ lý Hermes (tư vấn+CSKH)** | FA sâu, rating, tin tức + PTKT | **TCBS MCP** (FA) + core API (giá/chỉ báo) | MCP (OAuth) + HTTP | on-demand |
| **2. Bot phái sinh VN30 / tài sản số** | tick, orderbook, realtime | **SSI FastConnect / DNSE** | REST + websocket/MQTT (key) | realtime |
| **3. AmiBroker EOD** | OHLCV ngày, ~1800 mã | **VNDirect / SSI công khai** | REST công khai → CSV → OLE | **Ⓐ daemon: poll trong phiên** (mặc định 60s, thay Metakit) hoặc batch 1 lần/ngày |

## Dự án 1 (Hermes) — FA bridge TCBS (ĐÃ CHỌN cách B, đã build v1.0.0)

MCP là giao thức mở, nhưng **DeepSeek không tự nói MCP** (chỉ function-calling). Đã chọn
**cách B — Bridge MCP→REST**: service đóng vai *MCP client* tới TCBS, giữ OAuth token phía
server, phơi FA ra REST thường. Worker (DeepSeek/bất kỳ model nào) **chỉ gọi HTTP**, không
đụng OAuth → model-agnostic.

Chi tiết bridge (`market_data/providers/fa/tcbs_mcp.py`):
- **OAuth gateway của TCBS**: client dùng chung `tcinvest` + callback CỐ ĐỊNH
  `https://mcp.tcbs.com.vn/callback` (không dùng localhost) → bootstrap kiểu **OOB paste**
  (`mds-tcbs-login`): mở authorize ở trình duyệt bất kỳ, dán URL callback → đổi token. Không cần Claude.
- **Phiên thường trú**: một worker-task sở hữu 1 kết nối MCP (initialize 1 lần) → call sau ~0.4s
  (né lỗi anyio cross-task trong FastAPI). Request đi qua queue.
- **Tự refresh token**: access_token 8h; upstream 401/403 trả dưới dạng kết quả tool `{raw}`
  (không phải HTTP status thật) → bridge phát hiện, tự refresh + reconnect + retry. Refresh_token
  **rotation theo lượt dùng** (đã kiểm chứng thực nghiệm 2026-09-19: đăng nhập độc lập ở thiết bị
  khác KHÔNG giết session hiện tại — mỗi login là 1 chuỗi rotation riêng; rủi ro thật là 2 instance
  chạy song song **share chung 1 file token**) → mỗi instance bootstrap token riêng.
- **Auto-fallback**: TCBS lỗi → `fa_service` tự chuyển **VNDirect finfo** rồi **vnstock** (nhãn `_fallback_from`).
- **TA**: `/v1/indicators?source=tcbs` dùng `getTechnicalIndicator` của TCBS; mặc định `computed`
  tự tính đủ bộ (đã cross-check khớp TCBS).

## Ba quyết định "đơn giản hóa"

1. **TCBS ở tầng trợ lý, không nhét vào đường ống realtime** (khác nhịp, OAuth, không bulk).
2. **Bot realtime kết nối THẲNG SSI/DNSE** qua client dùng chung; chỉ dựng "fan-out"
   (1 upstream → rebroadcast) khi có *nhiều* consumer cùng một luồng.
3. **AmiBroker có 2 chế độ:** batch CLI (đơn giản, 1 lần/ngày) hoặc **Ⓐ live daemon** (poll
   trong phiên, tự tắt/mở theo giờ giao dịch — đúng vai trò Metakit). Cả hai độc lập với
   service API (Ⓒ), không cần chạy 24/7 nếu chỉ dùng AmiBroker.

## Chọn kết nối theo intent (router)

`market_data.router.DataRouter.get(intent, symbol, ...)`:
- `eod` → VNDirect/SSI công khai (không key) — dùng cho AmiBroker + PTKT của trợ lý
- `intraday` / `realtime` → SSI FastConnect / DNSE (cần key) — dùng cho bot
- `fa` → qua `fa_service` (bridge TCBS + fallback VNDirect -> vnstock), endpoint `/v1/fa/*`

Xem trạng thái định tuyến + `fa.authenticated` qua `GET /health`.
