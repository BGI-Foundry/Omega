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
