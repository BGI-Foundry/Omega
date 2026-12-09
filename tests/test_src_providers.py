import pytest

import providers
from providers import *


def _tool(name, *params):
    tool = LLMTool().with_name(name).with_description(f"{name} tool")
    for param in params:
        tool.add_parameter(LLMToolParameter().with_name(param))
    return tool


def _call(callid, name, **arguments):
    return LLMToolCall().with_name(name).with_id(callid).with_arguments(dict(arguments))


def _request(episodes):
    return llmRequest(llmRequestMessage("system", "prompt"), episodes, 100, "medium", [])


def _tool_results(request):
    return [(m.callid, m.content) for m in request.messages if isinstance(m, LLMToolCallResponseMessage)]


NON_STRINGS = pytest.mark.parametrize("value", [42, 4.2, True, None, ["a"], {"k": "v"}],
                                      ids=["int", "float", "bool", "none", "list", "dict"])


def test_validate_response_valid_call():
    tool = _tool('foo', 'bar')
    request = LLMRequest().add_tool(tool)
    response = LLMResponse().add_tool_call(_call('call#0', 'foo', bar='test'))
    call = providers._validate_response(request, response).calls[0]
    assert call.error is None
    assert call.tool is tool


def test_validate_response_no_tool():
    request = LLMRequest().add_tool(_tool('foo', 'bar'))
    response = LLMResponse().add_tool_call(LLMToolCall().with_name('baz'))
    expected = LLMResponse().add_tool_call(LLMToolCall().with_name('baz')
                                           .with_error("Unknown tool: 'baz'"))
    assert providers._validate_response(request, response) == expected

def test_validate_response_no_tool_call():
    request = LLMRequest().add_tool(_tool('foo', 'bar'))
    response = LLMResponse()
    expected = LLMResponse().with_error("List of tool calls is empty")
    assert providers._validate_response(request, response) == expected


@NON_STRINGS
def test_validate_response_rejects_non_string_argument(value):
    request = LLMRequest().add_tool(_tool('foo', 'bar'))
    response = LLMResponse().add_tool_call(_call('call#0', 'foo', bar=value))
    call = providers._validate_response(request, response).calls[0]
    assert call.is_error()
    assert "'bar'" in call.error


@NON_STRINGS
def test_non_string_argument_becomes_error_call_in_sexpr(value):
    request = LLMRequest().add_tool(_tool('foo', 'bar'))
    response = providers._validate_response(
        request, LLMResponse().add_tool_call(_call('call#0', 'foo', bar=value)))
    assert llmResponseToSExpr(response).startswith('(("call#0" (Error ("foo" "')


def test_non_string_argument_is_escaped_in_error_sexpr():
    request = LLMRequest().add_tool(_tool('foo', 'bar'))
    response = providers._validate_response(
        request, LLMResponse().add_tool_call(_call('call#0', 'foo', bar=["a"])))
    assert '("foo" "[\\"a\\"]")' in llmResponseToSExpr(response)


def test_error_that_is_not_a_string_is_converted_in_sexpr():
    call = _call('call#0', 'foo').with_error(ValueError("bad value"))
    assert llmToolCallToSExpr(call) == '("call#0" (Error ("foo") "bad value"))'


def test_llm_tool_call_to_sexpr():
    tool = (LLMTool().with_name('foo')
            .with_description('Test tool')
            .add_parameter(LLMToolParameter().with_name('bar')))
    call = (LLMToolCall().with_name('foo')
            .with_id('call#0')
            .add_argument('bar', 'test'))
    call.set_tool(tool)
    assert llmToolCallToSExpr(call) == '("call#0" ("foo" "test"))'


def test_llm_tool_call_to_sexpr_escape():
    tool = (LLMTool().with_name('foo')
            .with_description('Test tool')
            .add_parameter(LLMToolParameter().with_name('bar')))
    call = (LLMToolCall().with_name('foo')
            .with_id('call#0')
            .add_argument('bar', 'test"\\'))
    call.set_tool(tool)
    assert llmToolCallToSExpr(call) == '("call#0" ("foo" "test\\"\\\\"))'


def test_error_text_is_escaped_in_sexpr():
    call = _call('call#0', 'foo').with_error('Invalid \\uXXXX escape: "x"')
    assert llmToolCallToSExpr(call) == '("call#0" (Error ("foo") "Invalid \\\\uXXXX escape: \\"x\\""))'


def test_get_tools_does_not_deduplicate_tools():
    tools = getTools([("send", "Send v1", ["content"]),
                      ("pin", "Pin", ["message"]),
                      ("send", "Send v2", ["content"])])
    assert [tool.name for tool in tools] == ["send", "pin", "send"]
    assert tools[0].description == "Send v1"
    assert tools[2].description == "Send v2"


def test_request_does_not_add_a_result_for_a_call_without_one():
    calls = [_call("call_a", "read-file", filename="/tmp/missing"), _call("call_b", "send", content="hi")]
    request = _request([llmToolCallMessage("assistant", calls, "[TOOL CALL]"),
                        llmToolCallResponseMessage("tool", "call_b", "SUCCESS, RETURN: None"),
                        llmRequestMessage("user", "next")])
    results = _tool_results(request)
    assert [callid for callid, _ in results] == ["call_b"]
    assert results[0][1] == "SUCCESS, RETURN: None"
    assert [m.role for m in request.messages] == ["system", "assistant", "tool", "user"]


def test_request_does_not_merge_results_that_share_a_call_id():
    calls = [_call("call_a", "metta", sexpression="(superpose (1 2 3))")]
    request = _request([llmToolCallMessage("assistant", calls, "[TOOL CALL]"),
                        llmToolCallResponseMessage("tool", "call_a", 'SUCCESS, RETURN: "1"'),
                        llmToolCallResponseMessage("tool", "call_a", 'SUCCESS, RETURN: "2"'),
                        llmToolCallResponseMessage("tool", "call_a", 'SUCCESS, RETURN: "3"'),
                        llmRequestMessage("user", "next")])
    results = _tool_results(request)
    assert [callid for callid, _ in results] == ["call_a", "call_a", "call_a"]
    assert results[0][1] == 'SUCCESS, RETURN: "1"'
    assert results[1][1] == 'SUCCESS, RETURN: "2"'
    assert results[2][1] == 'SUCCESS, RETURN: "3"'


def test_request_keeps_paired_results_as_they_are():
    calls = [_call("call_a", "pin", message="x"), _call("call_b", "send", content="hi")]
    request = _request([llmToolCallMessage("assistant", calls, "[TOOL CALL]"),
                        llmToolCallResponseMessage("tool", "call_a", "PIN-SUCCESS"),
                        llmToolCallResponseMessage("tool", "call_b", "SUCCESS, RETURN: None"),
                        llmRequestMessage("user", "next")])
    assert _tool_results(request) == [("call_a", "PIN-SUCCESS"), ("call_b", "SUCCESS, RETURN: None")]
    assert [m.role for m in request.messages] == ["system", "assistant", "tool", "tool", "user"]


def test_request_does_not_drop_an_assistant_message_without_calls():
    request = _request([llmToolCallMessage("assistant", [], "[TOOL CALL]"),
                        llmRequestMessage("user", "next")])
    assert [m.role for m in request.messages] == ["system", "assistant", "user"]


def test_request_does_not_drop_a_result_with_an_unknown_call_id():
    request = _request([llmToolCallMessage("assistant", [_call("call_a", "pin", message="x")], "[TOOL CALL]"),
                        llmToolCallResponseMessage("tool", "call_a", "PIN-SUCCESS"),
                        llmToolCallResponseMessage("tool", "call_zzz", "SUCCESS, RETURN: stray"),
                        llmRequestMessage("user", "next")])
    assert _tool_results(request) == [("call_a", "PIN-SUCCESS"), ("call_zzz", "SUCCESS, RETURN: stray")]


def test_request_matches_a_result_whose_call_id_is_not_a_string():
    request = _request([llmToolCallMessage("assistant", [_call("7", "pin", message="x")], "[TOOL CALL]"),
                        llmToolCallResponseMessage("tool", 7, "PIN-SUCCESS"),
                        llmRequestMessage("user", "next")])
    assert [content for _, content in _tool_results(request)] == ["PIN-SUCCESS"]


def test_tool_history_evicts_whole_turns_and_delivers_latest_batch():
    def turn(callid):
        call = _call(callid, "read-file", filename="note.txt")
        return [llmRequestMessage("user", "continue"),
                llmToolCallMessage("assistant", [call], "[TOOL CALL]"),
                llmToolCallResponseMessage("tool", callid, f"result {callid}")]

    first, second, third = (turn(id_) for id_ in ("a", "b", "c"))
    history = first + second + third
    budget = sum(len(repr(message)) for message in second + third)
    assert retainToolHistory(history, budget) == second + third
    assert retainToolHistory(history, 0) == third
    assert retainToolHistory(first + history, sum(len(repr(m)) for m in history)) == history


def _batch(*items):
    calls = [_call(key, "shell", cmd="curl") for key, _ in items]
    return [llmRequestMessage("user", "continue"),
            llmToolCallMessage("assistant", calls, "[TOOL CALL]"),
            *(llmToolCallResponseMessage("tool", key, value) for key, value in items)]


def test_large_shell_output_preserves_previous_instructions():
    first = _batch(("file", "instructions"))
    large = _batch(("curl", "BEGIN" + "x" * 35000 + "END"))
    history = first + large
    kept = retainToolHistory(history, 30000)
    assert kept[:3] == first
    assert kept[-1].content.startswith("BEGIN") and kept[-1].content.endswith("END")
    assert "[truncated]" in kept[-1].content
    assert sum(len(repr(m)) for m in kept) <= 30000
    assert len(large[-1].content) == 35008


def test_history_shares_budget_between_batches_and_keeps_call_ids():
    huge = "HEAD" + "\n'🙂" * 12000 + "TAIL"
    history = (_batch(("old", "old")) + _batch(("a", huge)) +
               [llmRequestMessage("user", "empty reply")] +
               _batch(("b", "short"), ("c", huge)))
    kept = retainToolHistory(history, 30000)
    assert sum(len(repr(m)) for m in kept) <= 30000
    assert [c.id for m in kept if m.role == "assistant" for c in m.calls] == ["a", "b", "c"]
    results = _tool_results(_request(kept))
    assert [key for key, _ in results] == ["a", "b", "c"]
    assert results[1][1] == "short"
    for content in (results[0][1], results[2][1]):
        assert content.startswith("HEAD") and content.endswith("TAIL")
        assert "[truncated]" in content
    assert retainToolHistory(kept, 30000) == kept


def test_history_keeps_latest_batch_when_even_metadata_exceeds_budget():
    latest = _batch(("a", "one"), ("b", "two"))
    assert retainToolHistory(_batch(("old", "old")) + latest, 1) == latest


def test_large_results_stay_bounded_across_autonomous_turns():
    history = []
    for i in range(20):
        history.extend(_batch((str(i), f"begin-{i} " + "x" * 49960 + f" end-{i}")))
        history = retainToolHistory(history, 30000)
        assert sum(len(repr(m)) for m in history) <= 30000
        results = _tool_results(_request(history))
        assert [key for key, _ in results] == [str(j) for j in range(max(0, i - 1), i + 1)]
        for key, value in results:
            assert value.startswith(f"begin-{key} ") and value.endswith(f" end-{key}")
            assert value.count("[truncated]") == 1


def test_repeat_guard_tracks_effective_arguments_across_autonomous_turns():
    def response(name, value, turn):
        tool = _tool(name, "value")
        call = _call(str(turn), name, value=value, extra=str(turn))
        call.set_tool(tool)
        return LLMResponse().add_tool_call(call)

    task = AutonomousTask(0)
    for turn in range(3):
        assert task.repeated_tool(response("read-file", "note", turn)) == ""
        assert task.repeated_tool(response("shell", "date", turn)) == ""
    assert task.repeated_tool(response("read-file", "note", 3)) == "read-file"
    assert task.repeated_tool(response("pin", "finished reading", 4)) == ""
    assert task.repeated_tool(response("read-file", "note", 5)) == ""


def test_repeat_guard_allows_policy_checks_during_work_on_different_files():
    task = AutonomousTask(0)
    policy, read = _tool("get-io-policy"), _tool("read-file", "filename")
    for i in range(8):
        for tool, args in [(policy, {}), (read, {"filename": f"notes-{i}.txt"})]:
            call = _call(str(i), tool.name, **args)
            call.set_tool(tool)
            assert not task.repeated_tool(LLMResponse().add_tool_call(call))


def test_repeat_guard_compares_entire_batch():
    task = AutonomousTask(0)
    read = _tool("read-file", "filename")
    for i, name in enumerate(["one", "two", "three", "four", "four", "four", "four"]):
        batch = LLMResponse()
        for file in ("index", name):
            call = _call(f"{i}-{file}", read.name, filename=file)
            call.set_tool(read)
            batch.add_tool_call(call)
        assert bool(task.repeated_tool(batch)) == (i == 6)


def test_task_deadline_uses_elapsed_time(monkeypatch):
    monkeypatch.setattr(providers, "monotonic", lambda: 100)
    task = AutonomousTask(3)
    queued = AutonomousTask(3, queued_seconds=3)
    assert queued.expired()
    unlimited = AutonomousTask(0)
    assert not task.expired()
    monkeypatch.setattr(providers, "monotonic", lambda: 103)
    assert task.expired()
    assert not unlimited.expired()


def test_only_announced_token_limit_ends_the_task():
    response = LLMResponse()
    response.output_limit_reached = True
    assert not llmTurnEnded(response)
    response.limit_notice = "output limit"
    assert llmTurnEnded(response)
