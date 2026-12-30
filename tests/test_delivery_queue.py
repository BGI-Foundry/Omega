import importlib.util
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]


def load_delivery_queue():
    path = REPO_ROOT / "channels" / "delivery_queue.py"
    spec = importlib.util.spec_from_file_location("delivery_queue_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


delivery_queue = load_delivery_queue()


def test_permanent_failure_drops_the_message_and_delivers_the_rest():
    queue = delivery_queue.PendingMessages()
    queue.extend(["undeliverable", "second", "third"])
    delivered = []
    discarded = []

    def deliver(message):
        if message == "undeliverable":
            raise delivery_queue.PermanentDeliveryError("chat is gone")
        delivered.append(message)

    queue.flush(deliver, on_discard=lambda message, exc: discarded.append((message, str(exc))))

    assert delivered == ["second", "third"]
    assert discarded == [("undeliverable", "chat is gone")]
    assert len(queue) == 0


def test_other_failures_retain_the_message_and_stop():
    queue = delivery_queue.PendingMessages()
    queue.extend(["first", "second"])
    attempts = []

    def deliver(message):
        attempts.append(message)
        raise ConnectionError("network down")

    with pytest.raises(ConnectionError):
        queue.flush(deliver, on_discard=lambda *_args: pytest.fail("message was discarded"))

    assert attempts == ["first"]
    assert len(queue) == 2
