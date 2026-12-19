"""Entry point: python -m notes_app --port PORT"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from notes_app.store import NoteStore


def make_handler(store):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, payload):
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def known(self):
            return self.path in ("/health", "/notes")

        def reject(self, allowed):
            if not self.known():
                self.send_json(404, {"error": "not found"})
            elif self.path not in allowed:
                self.send_json(405, {"error": "method not allowed"})
            else:
                return False
            return True

        def do_GET(self):
            if self.reject(("/health", "/notes")):
                return
            if self.path == "/health":
                self.send_json(200, {"status": "ok"})
            else:
                self.send_json(200, store.list())

        def do_POST(self):
            if self.reject(("/notes",)):
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("body must be a JSON object")
                note = store.add(body.get("text"))
            except (ValueError, UnicodeDecodeError) as exc:
                self.send_json(400, {"error": str(exc) or "invalid request"})
                return
            self.send_json(201, note)

        def do_PUT(self):
            self.reject(())

        def do_DELETE(self):
            self.reject(())

        def log_message(self, *args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(prog="notes_app")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(NoteStore()))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
