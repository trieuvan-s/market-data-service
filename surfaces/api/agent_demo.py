#!/usr/bin/env python
"""Demo đấu nối Technical agent: lấy GÓI DỮ LIỆU hợp nhất (TA + FA) mà agent nhận.

Đây là mẫu tích hợp cho worker Hermes/DeepSeek: nó chỉ gọi HTTP tới service này,
nhận về 1 JSON gồm chỉ báo kỹ thuật + phân tích cơ bản, rồi đưa vào prompt phân tích.

Chạy (khi daemon đang chạy):
    python surfaces/api/agent_demo.py FPT --url http://127.0.0.1:8000
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from market_data.client import MarketDataClient  # noqa: E402


def brief(packet: dict) -> str:
    """Rút gọn thành vài dòng người/agent đọc nhanh."""
    t = packet.get("technical", {})
    ov = packet.get("overview", {})
    rt = packet.get("rating", {})
    rr = packet.get("ratios_latest", {})
    lines = [f"# {packet['symbol']} — {ov.get('shortName','?')} ({ov.get('exchange','?')}, {ov.get('industry','?')})"]
    if t:
        lines.append(f"TA: close={t.get('close')} RSI14={t.get('rsi14')} "
                     f"MACD={t.get('macd')}/{t.get('macd_signal')} "
                     f"EMA50={t.get('ema50')} EMA200={t.get('ema200')}")
    if rr:
        lines.append(f"FA: P/E={rr.get('priceToEarning')} P/B={rr.get('priceToBook')} "
                     f"ROE={rr.get('roe')} EPS={rr.get('earningPerShare')}")
    if rt:
        lines.append(f"Rating: overall={rt.get('rating')} finHealth={rt.get('financialHealth')} "
                     f"valuation={rt.get('valuation')}")
    lines.append(_read(t, rr, rt))
    return "\n".join(lines)


def _read(t: dict, rr: dict, rt: dict) -> str:
    """Nhận định heuristic (MÔ TẢ kỹ thuật/cơ bản, KHÔNG phải khuyến nghị)."""
    bits = []
    c, e50, e200 = t.get("close"), t.get("ema50"), t.get("ema200")
    if c and e200:
        trend = "trên EMA200 (xu hướng dài hạn tích cực)" if c > e200 else "dưới EMA200 (xu hướng dài hạn yếu)"
        if e50:
            trend += "; " + ("trên EMA50" if c > e50 else "dưới EMA50")
        bits.append("Xu hướng: giá " + trend)
    macd, sig, rsi = t.get("macd"), t.get("macd_signal"), t.get("rsi14")
    if macd is not None and sig is not None:
        mom = "MACD>Signal (động lượng dương)" if macd > sig else "MACD<Signal (động lượng âm)"
        if rsi is not None:
            zone = "quá mua >70" if rsi > 70 else ("quá bán <30" if rsi < 30 else "trung tính")
            mom += f"; RSI {rsi:.0f} ({zone})"
        bits.append("Động lượng: " + mom)
    pe, pb, roe = rr.get("priceToEarning"), rr.get("priceToBook"), rr.get("roe")
    if pe is not None:
        val = f"P/E {pe}, P/B {pb}, ROE {roe*100:.1f}%" if roe else f"P/E {pe}, P/B {pb}"
        if rt.get("valuation") is not None:
            val += f"; điểm định giá {rt['valuation']}/5"
        bits.append("Định giá/hiệu quả: " + val)
    if rt.get("financialHealth") is not None:
        bits.append(f"Sức khỏe tài chính: {rt['financialHealth']}/5")
    return "→ Nhận định (mô tả, không phải khuyến nghị): " + " | ".join(bits)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--json", action="store_true", help="in full JSON packet")
    args = ap.parse_args()
    c = MarketDataClient(args.url)
    for sym in args.symbols:
        packet = c.analysis_packet(sym)
        if args.json:
            print(json.dumps(packet, ensure_ascii=False, indent=2))
        else:
            print(brief(packet), "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
