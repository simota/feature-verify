def waiting(client, event):
    entries = client("GET", event)[1]["waiting"]
    return [(entry["email"].split("@")[0], entry["position"]) for entry in entries]


def test_full_event_puts_people_on_the_waiting_list(client):
    event = client.event(1, "aoki")
    assert client.join(event, "chiba") == (
        201, {"email": "chiba@example.com", "status": "waiting", "position": 1})
    assert client.join(event, "baba") == (
        201, {"email": "baba@example.com", "status": "waiting", "position": 2})
    assert client.confirmed(event) == ["aoki"]
    assert waiting(client, event) == [("chiba", 1), ("baba", 2)]


def test_cancelled_place_goes_to_the_first_in_line(client):
    event = client.event(2, "aoki", "baba", "endo", "chiba", "doi")
    assert client.leave(event, "aoki")[0] == 200
    assert client.confirmed(event) == ["baba", "endo"]
    assert waiting(client, event) == [("chiba", 1), ("doi", 2)]


def test_leaving_the_waiting_list_moves_up_those_behind(client):
    event = client.event(1, "aoki", "baba", "chiba", "doi", "endo")
    assert client.leave(event, "chiba")[0] == 200
    assert client.confirmed(event) == ["aoki"]
    assert waiting(client, event) == [("baba", 1), ("doi", 2), ("endo", 3)]


def test_raising_capacity_fills_places_from_the_waiting_list(client):
    event = client.event(1, "aoki", "baba", "chiba", "doi")
    status, body = client("PATCH", event, {"capacity": 3})
    assert status == 200
    assert body["capacity"] == 3
    assert "aoki@example.com" in body["confirmed"]
    assert len(body["confirmed"]) + len(body["waiting"]) == 4


def test_registering_again_joins_the_end_of_the_waiting_list(client):
    event = client.event(1, "aoki", "baba", "chiba")
    client.leave(event, "chiba")
    assert waiting(client, event) == [("baba", 1)]
    status, body = client.join(event, "chiba")
    assert (status, body["status"], body["position"]) == (201, "waiting", 2)
    assert waiting(client, event) == [("baba", 1), ("chiba", 2)]
