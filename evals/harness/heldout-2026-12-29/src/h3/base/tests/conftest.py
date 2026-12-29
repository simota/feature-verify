import json
import sys
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import make_server  # noqa: E402


class Client:
    def __init__(self, port):
        self.port = port

    def __call__(self, method, path, body=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(method, path, json.dumps(body) if body is not None else None)
        response = connection.getresponse()
        result = response.status, json.loads(response.read())
        connection.close()
        return result

    def event(self, capacity, *names):
        """Create an event and register everyone in names, in that order."""
        path = f"/events/{self('POST', '/events', {'name': '勉強会', 'capacity': capacity})[1]['id']}"
        for name in names:
            assert self.join(path, name)[0] == 201
        return path

    def join(self, path, name):
        return self("POST", f"{path}/registrations", {"email": f"{name}@example.com"})

    def leave(self, path, name):
        return self("DELETE", f"{path}/registrations/{name}@example.com")

    def confirmed(self, path):
        return [email.split("@")[0] for email in self("GET", path)[1]["confirmed"]]


@pytest.fixture
def client(tmp_path):
    server = make_server(str(tmp_path / "events.db"))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield Client(server.server_port)
    server.shutdown()
    server.server_close()
    thread.join()
