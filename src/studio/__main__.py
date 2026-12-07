"""python -m src.studio [--port 8765] [--host 127.0.0.1]"""
from __future__ import annotations

import argparse


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.studio")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1",
                    help="127.0.0.1 by default; 0.0.0.0 only if you want the studio on your local network")
    a = ap.parse_args(argv)
    import uvicorn
    from src.studio.app import create_app
    if a.host != "127.0.0.1":
        print(f"[studio] WARNING: listening on {a.host}; there is no authentication")
    print(f"[studio] http://{a.host}:{a.port}")
    uvicorn.run(create_app(), host=a.host, port=a.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
