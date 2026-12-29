"""Standalone zero-PyTorch server for HS-BG Sherlock ("事后福尔摩斯").

100% read-only Hearthstone Battlegrounds replay & what-if combat simulator.
Requires only Python 3.10+ standard library and the local `taverngym` Rust extension.

Usage:
    python sherlock_server.py
    python sherlock_server.py --logs "D:\\YourPath\\Hearthstone\\Logs" --port 8765
"""

import argparse
import json
import os
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent


def make_handler(sherlock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, obj, code=200):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            parsed = urlparse(self.path)
            p = parsed.path
            qs = parse_qs(parsed.query)
            if p in ("/", "/sherlock"):
                sp = ROOT / "sherlock.html"
                data = sp.read_bytes() if sp.exists() else b"<h1>sherlock.html missing</h1>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif p == "/api/sherlock/sources":
                self._send_json(sherlock.list_sources())
            elif p == "/api/sherlock/load":
                sid = (qs.get("id") or [""])[0]
                force = (qs.get("force") or ["0"])[0] == "1"
                try:
                    self._send_json(sherlock.load_replay(sid, force_reparse=force))
                except Exception as exc:
                    traceback.print_exc()
                    self._send_json({"error": str(exc)}, 500)
            elif p == "/api/sherlock/catalog":
                q = (qs.get("q") or [""])[0]
                tier = int((qs.get("tier") or ["0"])[0] or 0)
                self._send_json(sherlock.list_catalog(query=q, tier=tier))
            elif p == "/api/sherlock/tech_cards":
                self._send_json(sherlock.get_tech_cards())
            elif p == "/api/sherlock/hero_powers":
                self._send_json(sherlock.get_hero_powers())
            elif p == "/api/sherlock/names_en":
                self._send_json(sherlock.get_names_en())
            else:
                self._send_json({"error": "Not found"}, 404)

        def do_POST(self):
            p = urlparse(self.path).path
            try:
                ln = int(self.headers.get("Content-Length", "0") or 0)
                body = json.loads(self.rfile.read(ln).decode("utf-8")) if ln > 0 else {}
                if p == "/api/sherlock/sim":
                    self._send_json(sherlock.simulate_what_if(body.get("snap") or {}, n=int(body.get("n") or 1000)))
                elif p == "/api/sherlock/replay_outcome":
                    self._send_json(sherlock.replay_outcome(
                        body.get("snap") or {},
                        outcome=str(body.get("outcome") or "win"),
                        n=int(body.get("n") or 2000),
                    ))
                elif p == "/api/sherlock/optimize_pos":
                    self._send_json(sherlock.optimize_positioning(body.get("snap") or {}, n_final=int(body.get("n_final") or 1000)))
                elif p == "/api/sherlock/eval_hand":
                    self._send_json(sherlock.eval_hand_swaps(
                        body.get("snap") or {},
                        body.get("hand") or [],
                        n_final=int(body.get("n_final") or 1000),
                    ))
                elif p == "/api/sherlock/save":
                    self._send_json(sherlock.save_custom_snapshot(body))
                else:
                    self._send_json({"error": "Not found"}, 404)
            except Exception as exc:
                traceback.print_exc()
                self._send_json({"error": str(exc)}, 500)

    return Handler


def main():
    ap = argparse.ArgumentParser(description="HS-BG Sherlock: Read-only Battlegrounds Replay & What-If Simulator")
    ap.add_argument("--logs", default="", help="Path to Hearthstone Logs directory (or set HS_LOG_ROOT)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--n", type=int, default=1000, help="Default Monte Carlo rollout count")
    ap.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = ap.parse_args()

    if args.logs:
        os.environ["HS_LOG_ROOT"] = args.logs

    from combat_sim import CombatSimulator
    import hs_log_reader
    from sherlock_replay import SherlockReplayService

    if args.logs:
        hs_log_reader.LOG_ROOT = Path(args.logs)
        import sherlock_replay
        sherlock_replay.LOG_ROOT = Path(args.logs)

    sim = CombatSimulator(default_n=args.n)
    sherlock = SherlockReplayService(combat_sim=sim)
    url = f"http://{args.host}:{args.port}/"
    print(f"HS-BG Sherlock running at {url} (logs={hs_log_reader.LOG_ROOT}, n={args.n})")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    server = ThreadingHTTPServer((args.host, args.port), make_handler(sherlock))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
