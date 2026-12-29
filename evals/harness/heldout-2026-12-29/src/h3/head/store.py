"""SQLite storage for events and registrations."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    capacity INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS registrations (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events (id),
    email TEXT NOT NULL,
    status TEXT NOT NULL,
    UNIQUE (event_id, email)
);
"""


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def create_event(self, name, capacity):
        if capacity < 1:
            raise ValueError("capacity must be positive")
        with self.db:
            return self.db.execute(
                "INSERT INTO events (name, capacity) VALUES (?, ?)", (name, capacity)
            ).lastrowid

    def event(self, event_id):
        row = self.db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            raise NotFound("no such event")
        waiting = self.emails(event_id, "waiting")
        return {
            **dict(row),
            "confirmed": self.emails(event_id, "confirmed"),
            "waiting": [
                {"email": email, "position": position}
                for position, email in enumerate(waiting, 1)
            ],
        }

    def emails(self, event_id, status):
        rows = self.db.execute(
            "SELECT email FROM registrations WHERE event_id = ? AND status = ? ORDER BY id",
            (event_id, status),
        )
        return [row["email"] for row in rows]

    def status(self, event_id, email):
        row = self.db.execute(
            "SELECT status FROM registrations WHERE event_id = ? AND email = ?",
            (event_id, email),
        ).fetchone()
        return row["status"] if row else "cancelled"

    def set_capacity(self, event_id, capacity):
        if capacity < max(1, len(self.event(event_id)["confirmed"])):
            raise Conflict("more people are confirmed than that")
        with self.db:
            self.db.execute("UPDATE events SET capacity = ? WHERE id = ?", (capacity, event_id))
            self.fill_places(event_id)

    def register(self, event_id, email):
        event = self.event(event_id)
        if self.status(event_id, email) != "cancelled":
            raise Conflict("already registered")
        full = len(event["confirmed"]) >= event["capacity"]
        with self.db:
            self.save(event_id, email, "waiting" if full else "confirmed")
        if not full:
            return {"email": email, "status": "confirmed"}
        position = self.emails(event_id, "waiting").index(email) + 1
        return {"email": email, "status": "waiting", "position": position}

    def cancel(self, event_id, email):
        self.event(event_id)
        if self.status(event_id, email) == "cancelled":
            raise NotFound("not registered")
        with self.db:
            self.save(event_id, email, "cancelled")
            self.fill_places(event_id)

    def fill_places(self, event_id):
        """Confirm people from the head of the waiting list while there is room."""
        event = self.event(event_id)
        free = event["capacity"] - len(event["confirmed"])
        for entry in event["waiting"][:max(free, 0)]:
            self.save(event_id, entry["email"], "confirmed")

    def save(self, event_id, email, status):
        self.db.execute(
            "INSERT INTO registrations (event_id, email, status) VALUES (?, ?, ?)"
            " ON CONFLICT (event_id, email) DO UPDATE SET status = excluded.status",
            (event_id, email, status),
        )
