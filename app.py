#!/usr/bin/env python3
"""Serve generated results locally. Open the printed address in a browser."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path

class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/","/?"):
            self.path="/report.html"
        super().do_GET()
    def end_headers(self):
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        super().end_headers()

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=Path("output"))
    p.add_argument("--port",type=int,default=8000)
    p.add_argument("--host",default="127.0.0.1")
    p.add_argument("--open-browser",action="store_true")
    args=p.parse_args(argv)
    if not (args.output/"report.html").is_file():
        p.error("No report.html found. Run main.py for a delivery first.")
    server=ThreadingHTTPServer((args.host,args.port),partial(Handler,directory=str(args.output.resolve())))
    print(f"Report available at http://{args.host}:{args.port} (Ctrl+C to stop)",flush=True)
    if args.open_browser:
        import webbrowser
        webbrowser.open(f"http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__=="__main__":
    main()
