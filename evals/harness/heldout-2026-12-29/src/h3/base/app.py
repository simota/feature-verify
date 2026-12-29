"""HTTP/JSON front end of the event desk."""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import unquote

from store import Conflict, NotFound, Store

ROUTES = [
    ("POST", r"/events", "create_event"),
    ("GET", r"/events/(\d+)", "show_event"),
    ("PATCH", r"/events/(\d+)", "change_event"),
    ("POST", r"/events/(\d+)/registrations", "register"),
    ("DELETE", r"/events/(\d+)/registrations/([^/]+)", "cancel"),
]


class Handler(BaseHTTPRequestHandler):
    def handle_request(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw or b"{}")
            for method, pattern, name in ROUTES:
                match = re.fullmatch(pattern, self.path)
                if match and method == self.command:
                    args = [unquote(arg) for arg in match.groups()]
                    return self.reply(*getattr(self, name)(body, *args))
            self.reply(404, {"error": "no such resource"})
        except NotFound as error:
            self.reply(404, {"error": str(error)})
        except Conflict as error:
            self.reply(409, {"error": str(error)})
        except (KeyError, TypeError, ValueError):
            self.reply(400, {"error": "bad request"})

    do_GET = do_POST = do_PATCH = do_DELETE = handle_request

    def create_event(self, body):
        event_id = self.server.store.create_event(str(body["name"]), int(body["capacity"]))
        return 201, self.server.store.event(event_id)

    def show_event(self, body, event_id):
        return 200, self.server.store.event(int(event_id))

    def change_event(self, body, event_id):
        self.server.store.set_capacity(int(event_id), int(body["capacity"]))
        return 200, self.server.store.event(int(event_id))

    def register(self, body, event_id):
        return 201, self.server.store.register(int(event_id), str(body["email"]))

    def cancel(self, body, event_id, email):
        self.server.store.cancel(int(event_id), email)
        return 200, {"email": email, "status": "cancelled"}

    def reply(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def make_server(db_path, port=0):
    server = HTTPServer(("127.0.0.1", port), Handler)
    server.store = Store(db_path)
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="events.db")
    parser.add_argument("--port", type=int, default=8080)
    options = parser.parse_args()
    make_server(options.db, options.port).serve_forever()
