import subprocess
import sys
from pathlib import Path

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


def _run_provider_chat(script):
    # A real panic terminates the interpreter, so exercise it in a child process.
    return subprocess.run(
        [sys.executable, "-c", "import providers\n" + script], cwd=Path(providers.__file__).parent,
        capture_output=True, text=True, timeout=10,
    )


def test_provider_chat_reports_unresolved_router_without_logging_prompt():
    result = _run_provider_chat(
        'providers.llmProviderChat(None, ["BADdefault-LLM-ROUTER", "segment_user private prompt"])'
    )
    assert result.returncode == 1
    assert "Unknown or invalid LLM router: 'BADdefault-LLM-ROUTER'" in result.stderr
    assert "private prompt" not in result.stdout + result.stderr


def test_provider_chat_panics_on_missing_role():
    result = _run_provider_chat('providers.llmProviderChat(None, "missing")')
    assert result.returncode == 1
    assert "OMEGA STOPPING:" in result.stderr
    assert "role='missing'" in result.stderr
    assert "KeyError: 'missing'" in result.stderr


def test_provider_chat_panics_with_chained_exception():
    result = _run_provider_chat("""
class BrokenProvider:
    def chat(self, request):
        try:
            raise TimeoutError("gateway timed out")
        except TimeoutError as cause:
            raise RuntimeError("provider failed") from cause

providers._llmproviders["premium"] = BrokenProvider()
providers.llmProviderChat("private prompt", "premium")
""")
    assert result.returncode == 1
    assert "OMEGA STOPPING:" in result.stderr
    assert "role='premium'" in result.stderr
    assert "BrokenProvider.chat" in result.stderr
    assert "TimeoutError: gateway timed out" in result.stderr
    assert "RuntimeError: provider failed" in result.stderr
    assert "private prompt" not in result.stderr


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


def test_request_messages_preserve_multiline_and_literal_tokens():
    user_text = "alpha_newline_beta _quote_ _apostrophe_"
    tool_output = 'Line 1 with "double" and \'single\'\nLine 2: _newline_ _quote_ _apostrophe_'
    call = _call("call_a", "read-file", filename="/tmp/note.txt")
    request = llmRequest(
        llmRequestMessage("system", f"System\n{tool_output}"),
        [
            llmRequestMessage("user", user_text),
            llmToolCallMessage("assistant", [call], "[TOOL CALL]"),
            llmToolCallResponseMessage("tool", "call_a", f"SUCCESS, RETURN: {tool_output}"),
        ],
        100,
        "medium",
        [_tool("send", "content")],
    )
    assert request.messages[0].content == f"System\n{tool_output}"
    assert request.messages[1].content == user_text
    assert request.messages[3].content == f"SUCCESS, RETURN: {tool_output}"


def test_tool_call_sexpr_preserves_multiline_and_literal_tokens():
    tool = _tool("send", "content")
    payload = 'alpha_newline_beta _quote_ _apostrophe_\nLine 2 "double" and \'single\''
    call = _call("call#0", "send", content=payload)
    call.set_tool(tool)
    response = providers._validate_response(
        LLMRequest().add_tool(tool), LLMResponse().add_tool_call(call))
    sexpr = llmResponseToSExpr(response)
    assert len(response.calls) == 1
    assert response.calls[0].error is None
    assert sexpr == f"({llmToolCallToSExpr(call)})"
    assert "_newline_" in sexpr
    assert "_quote_" in sexpr
    assert "_apostrophe_" in sexpr
    assert '\\"double\\"' in sexpr
    assert "'single'" in sexpr


class _Delegate:
    def __init__(self):
        self._model_name = "default-model"
        self._var_name = "DEFAULT_TOKEN_VAR"
        self._base_url = "http://default.example/v1"
        self._gateway_route = None


class _RecordingProvider:
    def __init__(self):
        self.delegate = _Delegate()
        self.starts = 0
        self.requests = []

    def start(self):
        self.starts += 1

    def chat(self, request):
        self.requests.append(request)
        return LLMResponse()


@pytest.fixture
def registry(monkeypatch):
    prototypes = {"Recording": _RecordingProvider(), "OpenAIAPI": _RecordingProvider()}
    monkeypatch.setattr(providers, "_llmProviderRegistry", prototypes)
    monkeypatch.setattr(providers, "_llmproviders", {})
    return prototypes


def _normalized(*messages):
    return providers.llmRequestContentsNormalized(
        llmRequest(llmRequestMessage("system", "prompt"), list(messages), 100, "medium", []))


def test_normalized_contents_of_all_message_kinds_are_one_exact_string():
    contents = _normalized(
        llmRequestMessage("user", "Hello, World"),
        llmToolCallMessage("assistant", [_call("call_a", "pin", message="x")], "(pin x)"),
        llmToolCallResponseMessage("tool", "call_a", "ALERT_FAILED(Error (x, y))"),
        llmRequestMessage("user", "Done"),
    )
    assert contents == (
        "segment_user hello  world "
        "segment_assistant  pin x  "
        "segment_tool alert_failed error  x  y   "
        "segment_user done"
    )


def test_normalized_contents_replace_every_listed_punctuation_mark_and_only_those():
    assert _normalized(llmRequestMessage("user", "a[b]c(d)e,f.g:h;i!j-k_l")) == \
        "segment_user a b c d e f g h;i!j-k_l"


def test_normalized_contents_are_lowercase():
    assert _normalized(llmRequestMessage("user", "/PREMIUM Alert_Failed")) == \
        "segment_user /premium alert_failed"


def test_normalized_contents_skip_system_and_plain_assistant_messages():
    contents = _normalized(
        llmRequestMessage("system", "/premium alert_failed"),
        llmRequestMessage("assistant", "alert_failed from assistant"),
        llmRequestMessage("user", "hi"),
    )
    assert contents == "segment_user hi"



def test_started_roles_are_independent_instances_with_their_own_settings(registry):
    providers.llmProviderStart("routine", "Recording", "model-r", "VAR_R", "none")
    providers.llmProviderStart("premium", "Recording", "model-p", "VAR_P", "none")
    routine, premium = providers._llmproviders["routine"], providers._llmproviders["premium"]
    assert routine is not premium
    assert routine.delegate is not premium.delegate
    assert (routine.delegate._model_name, routine.delegate._var_name) == ("model-r", "VAR_R")
    assert (premium.delegate._model_name, premium.delegate._var_name) == ("model-p", "VAR_P")
    assert routine.delegate._gateway_route == "catalog/routine"
    assert premium.delegate._gateway_route == "catalog/premium"
    assert (routine.starts, premium.starts) == (1, 1)


def test_starting_roles_leaves_the_registered_prototype_unchanged(registry):
    providers.llmProviderStart("routine", "Recording", "model-r", "VAR_R", "none")
    prototype = registry["Recording"]
    assert prototype.starts == 0
    assert prototype.delegate._model_name == "default-model"
    assert prototype.delegate._var_name == "DEFAULT_TOKEN_VAR"
    assert prototype.delegate._gateway_route is None


def test_openaiapi_url_is_applied_to_the_openaiapi_provider_only(registry):
    providers.llmProviderStart("routine", "OpenAIAPI", "m", "V", "http://stub.example:19101/v1")
    providers.llmProviderStart("premium", "Recording", "m", "V", "http://stub.example:19101/v1")
    assert providers._llmproviders["routine"].delegate._base_url == "http://stub.example:19101/v1"
    assert providers._llmproviders["premium"].delegate._base_url == "http://default.example/v1"



def test_a_role_started_twice_is_rejected(registry):
    providers.llmProviderStart("routine", "Recording", "m", "V", "none")
    with pytest.raises(ValueError, match="Duplicate provider role: routine"):
        providers.llmProviderStart("routine", "Recording", "other", "V", "none")
    assert providers._llmproviders["routine"].delegate._model_name == "m"


def test_an_unknown_provider_is_rejected_when_the_role_starts_not_when_it_is_asked(registry):
    with pytest.raises(RuntimeError, match="Nonexistent is not registered"):
        providers.llmProviderStart("routine", "Nonexistent", "m", "V", "none")
    assert "routine" not in providers._llmproviders


def test_a_new_start_sequence_does_not_see_the_roles_of_the_previous_one(registry):
    providers.llmProviderStart("routine", "Recording", "old", "V", "none")
    providers.llmProviderStart("premium", "Recording", "old", "V", "none")
    providers.llmProvidersInitDict()
    assert providers._llmproviders == {}
    providers.llmProviderStart("routine", "Recording", "new", "V", "none")
    assert list(providers._llmproviders) == ["routine"]
    assert providers._llmproviders["routine"].delegate._model_name == "new"


def _batch(*items):
    calls = [_call(key, "shell", cmd="curl") for key, _ in items]
    return [llmRequestMessage("user", "continue"),
            llmToolCallMessage("assistant", calls, "[TOOL CALL]"),
            *(llmToolCallResponseMessage("tool", key, value) for key, value in items)]


@pytest.mark.parametrize("count", [1, 8, 9])
def test_router_sees_only_fresh_results_while_model_keeps_history(count):
    older = _batch(("old", "ALERT_FAILED"))
    fresh = _batch(*[(str(i), f"result-{i}") for i in range(count)])
    previous = older + fresh
    current = llmRequestMessage("user", "next")
    request = _request(retainToolHistory(previous, 30000) + [current])

    assert llmRequestContentsNormalized(request, previous) == _normalized(*fresh[1:], current)
    assert request.messages[1:] == previous + [current]


def test_empty_reply_does_not_route_on_a_retained_failure():
    previous = _batch(("old", "ALERT_FAILED")) + [llmRequestMessage("user", "continue")]
    request = _request(retainToolHistory(previous, 30000) + [llmRequestMessage("user", "next")])

    assert llmRequestContentsNormalized(request, previous) == "segment_user next"
    assert _tool_results(request) == [("old", "ALERT_FAILED")]


def test_tool_history_evicts_whole_turns_when_no_preview_fits():
    first, second, third = (_batch((key, key * 1000)) for key in ("a", "b", "c"))
    history = first + second + third
    assert retainToolHistory(history, 1100) == second + third
    assert retainToolHistory(history, 0) == third
    assert retainToolHistory(history, 30000) == history


def test_large_file_preview_survives_multiple_small_shell_turns():
    history = _batch(("file", "HEAD" + "x" * 40000 + "TAIL"))
    previous_size = len(history[-1].content)
    shells = []
    for i in range(1, 4):
        shells.append((f"shell{i}", "s" * 500))
        history = retainToolHistory(history + _batch(shells[-1]), 30000)
        results = _tool_results(_request(history))
        key, preview = results[0]
        assert key == "file"
        assert results[1:] == shells
        assert 28000 < len(preview) < previous_size
        assert preview.startswith("HEAD") and preview.endswith("TAIL")
        assert preview.count("[truncated]") == 1
        previous_size = len(preview)


def test_short_results_leave_the_remaining_budget_for_large_results():
    short = "s" * 20
    large = "x" * 35000
    previous = _batch(("file", large), ("nop", short), ("pin", short), ("send", short))
    latest = _batch(("shell", "done"))
    results = _tool_results(_request(retainToolHistory(previous + latest, 30000)))
    assert results[0][0] == "file"
    assert 29500 < len(results[0][1]) < 30000
    assert results[1:] == [("nop", short), ("pin", short), ("send", short), ("shell", "done")]


def test_large_results_share_space_after_short_results_are_kept():
    previous = _batch(("a", "x" * 35000), ("b", "short"), ("c", "y" * 35000))
    kept = retainToolHistory(previous + _batch(("d", "done")), 30000)
    results = _tool_results(_request(kept))
    assert 14500 < len(results[0][1]) < 15000
    assert len(results[0][1]) == len(results[2][1])
    assert results[1] == ("b", "short")


def test_missing_content_counts_as_empty_during_truncation():
    previous = _batch(("a", None), ("b", "x" * 35000))
    previous[0].content = previous[1].content = None
    latest = _batch(("c", "done"))
    kept = retainToolHistory(previous + latest, 30000)
    assert kept[:3] == previous[:3]
    assert "[truncated]" in kept[3].content
    assert kept[4:] == latest


def test_empty_replies_do_not_accumulate_continuation_messages():
    turn = _batch(("a", "value"))
    empty = [llmRequestMessage("user", "continue")]
    assert retainToolHistory(empty, 30000) == []
    assert retainToolHistory(turn + empty, 30000) == turn


def test_new_input_keeps_only_pending_calls_and_their_results():
    older = _batch(("old", "already seen"))
    latest = _batch(("a", "x" * 50000), ("b", "ORDER_42"))
    assert pendingToolResults(older + latest) == latest[1:]
    assert pendingToolResults(latest[1:]) == latest[1:]
    assert pendingToolResults(latest + [llmRequestMessage("user", "continue")]) == []
    assert pendingToolResults([]) == []


def test_scheduled_wake_keeps_all_calls_and_results_from_the_final_turn():
    # Before idle the loop drops the request, leaving only the assistant and tools.
    final = _batch(("a", "x" * 50000), ("b", "value"))[1:]
    assert retainToolHistory(final, 30000) == final


def test_fresh_results_reach_model_in_full_alongside_previous_instructions():
    instructions = _batch(("file", "instructions"))
    output = "x" * 18000 + "KEY_IN_MIDDLE" + "y" * 18000
    results = [("curl", output), ("other", "z" * 50000)]
    latest = _batch(*results)
    assert _tool_results(_request(retainToolHistory(latest, 30000))) == results
    kept = retainToolHistory(instructions + latest, 30000)
    assert _tool_results(_request(kept)) == [("file", "instructions"), *results]


def test_only_older_results_are_shortened_without_mutating_the_original():
    huge = "HEAD" + "\n'🙂" * 12000 + "TAIL"
    previous = _batch(("a", huge), ("b", "short"))
    latest = _batch(("c", huge))
    kept = retainToolHistory(previous + latest, 30000)
    assert [c.id for m in kept if m.role == "assistant" for c in m.calls] == ["a", "b", "c"]
    results = _tool_results(_request(kept))
    assert [key for key, _ in results] == ["a", "b", "c"]
    assert results[1:] == [("b", "short"), ("c", huge)]
    shortened = results[0][1]
    assert shortened.startswith("HEAD") and shortened.endswith("TAIL")
    assert "[truncated]" in shortened
    assert previous[2].content == huge
    assert retainToolHistory(kept, 30000) == kept


def test_large_results_stay_bounded_across_autonomous_turns():
    history = []
    for i in range(20):
        latest = _batch((str(i), "x" * 50000))
        history = retainToolHistory(history + latest, 30000)
        older = history[:-len(latest)]
        assert history == older + latest
        assert sum(len(m.content) for m in older) <= 30000
        if i:
            assert older[-1].callid == str(i - 1)
            assert older[-1].content.count("[truncated]") == 1
