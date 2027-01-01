"""A repeated user message must be processed as a new turn."""
import time

from helpers import Checker


def _wait_for_reply(comm, expected, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        message = comm.getLastMessage()
        if message:
            if expected in message:
                return message
        else:
            time.sleep(0.2)
    return None


def test_repeated_user_message_mock(llm, comm):
    with Checker("repeated user message (mock)") as c:
        print(f"\n=== Omega: repeated user message mock (run-id {c.run_id}) ===",
              flush=True)

        # Discard any channel output left by an earlier test before starting.
        while comm.getLastMessage():
            pass

        c.step("register a reply for the exact message yes")
        reply = f"Yes received for run-id {c.run_id}."
        second_reply = f"Second yes received for run-id {c.run_id}."
        if not llm.set_answer("yes", [("send", {"content": reply})]):
            c.fail("mock answer", "could not register the answer for yes")
        c.ok("mock answer")

        c.step("send yes and wait for the first reply")
        if not comm.send_message("yes"):
            c.fail("first message", "could not deliver yes")
        first = _wait_for_reply(comm, reply)
        if first is None:
            c.fail("first reply", "the agent did not reply to the first yes")
        c.ok("first reply", first)

        c.step("send exactly yes again and wait for the second reply")
        # send drops a reply equal to the previous one, so use a different one.
        if not llm.set_answer("yes", [("send", {"content": second_reply})]):
            c.fail("mock answer", "could not register the second answer")
        if not comm.send_message("yes"):
            c.fail("second message", "could not deliver the repeated yes")
        second = _wait_for_reply(comm, second_reply)
        if second is None:
            c.fail("second reply", "the agent did not reply to the second yes")
        c.ok("second reply", second)

        c.done()
