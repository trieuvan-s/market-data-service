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
| **3. AmiBroker EOD** | OHLCV ngày, ~1800 mã | **VNDirect / SSI công khai** | REST công khai → CSV → OLE | 1 lần/ngày |

## Dự án 1 (Hermes) — worker DeepSeek lấy FA từ TCBS thế nào?

MCP là giao thức **mở**, nhưng **model DeepSeek không tự nói MCP** — nó chỉ *function-calling*.
Cần một MCP client làm cầu. Hai cách:

- **A. Hermes tự có MCP client (+OAuth):** worker DeepSeek gọi TCBS MCP qua client của Hermes.
  Hợp khi Hermes đã hỗ trợ MCP + OAuth (DCR, auth code, refresh token; login trình duyệt 1 lần).
- **B. Bridge MCP→REST (khuyến nghị cho hệ multi-model):** một tiến trình đóng vai *MCP client*
  tới TCBS (giữ OAuth token phía server), phơi FA ra **REST thường**. DeepSeek/bất kỳ worker nào
  chỉ gọi HTTP, không phải biết MCP/OAuth. Gom toàn bộ OAuth về một chỗ.

> Vì Hermes dùng DeepSeek (không phải Claude), **B giúp model-agnostic**. Nếu chọn B, sẽ bổ sung
> `market_data/providers/fa/tcbs_mcp.py` (server-side MCP client) + endpoint `/v1/fa/...`.
> Đây là hạng mục CHỜ QUYẾT ĐỊNH — chưa xây.

## Ba quyết định "đơn giản hóa"

1. **TCBS ở tầng trợ lý, không nhét vào đường ống realtime** (khác nhịp, OAuth, không bulk).
2. **Bot realtime kết nối THẲNG SSI/DNSE** qua client dùng chung; chỉ dựng "fan-out"
   (1 upstream → rebroadcast) khi có *nhiều* consumer cùng một luồng.
3. **AmiBroker giữ batch CLI** (mỗi ngày một lần), không cần service 24/7.

## Chọn kết nối theo intent (router)

`market_data.router.DataRouter.get(intent, symbol, ...)`:
- `eod` → VNDirect/SSI công khai (không key) — dùng cho AmiBroker + PTKT của trợ lý
- `intraday` / `realtime` → SSI FastConnect / DNSE (cần key) — dùng cho bot
- `fa` → **không** ở router; do TCBS MCP đảm nhận (cách A hoặc B ở trên)

Xem trạng thái định tuyến qua `GET /health`.
