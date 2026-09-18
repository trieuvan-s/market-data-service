"""Console entry point: fetch OHLCV -> AmiBroker CSV. Exposed as `mds-fetch`."""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import List

from .config import settings
from .exporters.amibroker import write_csv, write_format
from .service import get_service


def discover_from_dir(root: str) -> List[str]:
    seen, out = set(), []
    for g in ("stock", "index", "futures", "warrant"):
        d = os.path.join(root, g)
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if fn.lower().endswith(".dat"):
                s = fn[:-4].strip().upper()
                if s and s not in seen:
                    seen.add(s)
                    out.append(s)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mds-fetch",
                                 description="Kéo EOD -> CSV cho AmiBroker")
    ap.add_argument("--days", type=int, default=40)
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--multiplier", type=float, default=settings.price_multiplier)
    ap.add_argument("--from-amibroker-dir", default="")
    ap.add_argument("--out", default=os.path.join(settings.export_dir, "amibroker_import.csv"))
    args = ap.parse_args(argv)

    svc = get_service()
    if args.only:
        syms = [s.strip().upper() for s in args.only.split(",") if s.strip()]
    elif args.from_amibroker_dir:
        syms = discover_from_dir(args.from_amibroker_dir)
    else:
        syms = svc.symbols()
    if args.limit:
        syms = syms[:args.limit]
    if not syms:
        print("Không có mã nào để kéo.", file=sys.stderr)
        return 2

    print(f"Kéo {len(syms)} mã | {args.days} ngày | multiplier={args.multiplier}")
    t0 = time.time()
    data = svc.get_many(syms, days=args.days)
    ok = sum(1 for b, _ in data.values() if b)
    empty = sum(1 for b, s in data.values() if not b and s == "-")
    err = sum(1 for b, s in data.values() if not b and s == "ERR")

    n_rows = write_csv(args.out, data, args.multiplier)
    fmt_path = os.path.join(os.path.dirname(args.out), "vnd.format")
    write_format(fmt_path)

    print(f"\n  Thời gian : {time.time()-t0:.1f}s")
    print(f"  Có data   : {ok}   rỗng: {empty}   lỗi: {err}")
    print(f"  Dòng giá  : {n_rows:,}")
    print(f"  CSV       : {args.out}\n  Format    : {fmt_path}")
    return 0 if n_rows else 2


if __name__ == "__main__":
    raise SystemExit(main())
