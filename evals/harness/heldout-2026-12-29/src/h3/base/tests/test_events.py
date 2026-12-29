def test_register_until_full(client):
    event = client.event(2, "aoki")
    assert client.join(event, "baba") == (
        201, {"email": "baba@example.com", "status": "confirmed"})
    assert client.confirmed(event) == ["aoki", "baba"]
    assert client.join(event, "chiba")[0] == 409


def test_registering_twice_is_refused(client):
    event = client.event(2, "aoki")
    assert client.join(event, "aoki")[0] == 409


def test_cancel_frees_the_place(client):
    event = client.event(1, "aoki")
    assert client.leave(event, "aoki")[0] == 200
    assert client.confirmed(event) == []
    assert client.join(event, "aoki")[1]["status"] == "confirmed"


def test_cancel_unknown_person(client):
    assert client.leave(client.event(1), "aoki")[0] == 404


def test_capacity_cannot_drop_below_confirmed(client):
    event = client.event(3, "aoki", "baba")
    assert client("PATCH", event, {"capacity": 1})[0] == 409
    assert client("PATCH", event, {"capacity": 2})[1]["capacity"] == 2
