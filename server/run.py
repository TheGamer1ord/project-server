from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

# allow `python -m server.run` and `python server/run.py`
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.config import load_config
from server.tunnel import tunnel_manager


def main() -> None:
    cfg = load_config()
    parser = argparse.ArgumentParser(description="PC File Server")
    parser.add_argument("--host", default=cfg.get("host", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(cfg.get("port", 8787)))
    parser.add_argument("--tunnel", dest="tunnel", action="store_true", help="Create public Cloudflare URL")
    parser.add_argument("--no-tunnel", dest="tunnel", action="store_false", help="Local only")
    parser.set_defaults(tunnel=bool(cfg.get("enable_tunnel", True)))
    args = parser.parse_args()
    use_tunnel = bool(args.tunnel)

    if use_tunnel:
        print("Starting Cloudflare tunnel (first run may download cloudflared)...")
        tunnel_manager.start(args.port)
        status = tunnel_manager.status()
        if status.get("url"):
            print(f"Public URL: {status['url']}")
        elif status.get("error"):
            print(f"Tunnel warning: {status['error']}")
        else:
            print("Tunnel starting... check the control panel for the public URL.")

    print(f"Local URL:  http://127.0.0.1:{args.port}")
    print(f"Password is in config.json (keep it private).")
    try:
        uvicorn.run(
            "server.app:app",
            host=args.host,
            port=args.port,
            log_level="info",
            reload=False,
        )
    finally:
        tunnel_manager.stop()


if __name__ == "__main__":
    main()
