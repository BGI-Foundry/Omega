import json
import logging
from collections import deque
from threading import Event
from time import monotonic
from typing import List

import config

logger = logging.getLogger(__name__)
LLM_OUTPUT_LIMIT_MARKER = "LLM_MAX_OUTPUT_TOKENS_REACHED"

_llmProviderRegistry = {}

class LLMTool:

    def __init__(self):
        self.name = None
        self.description = None
        self.parameters = []

    def with_name(self, name):
        self.name = name
        return self

    def with_description(self, description):
        self.description = description
        return self

    def add_parameter(self, parameter):
        self.parameters.append(parameter)
        return self

    def with_parameters(self, parameters):
        self.parameters = parameters
        return self

    def __repr__(self):
        return f"LLMTool[name={self.name!r}, description={self.description!r}, parameters={self.parameters!r}]"

class LLMToolParameter:

    def with_name(self, name):
        self.name = name
        return self

    def __repr__(self):
        return f"LLMToolParameter[name={self.name!r}]"

class LLMToolCall:

    def __init__(self):
        self.name = None
        self.id = None
        self.error = None
        self.arguments = {}
        self.tool = None

    def with_name(self, name):
        self.name = name
        return self

    def with_id(self, id):
        self.id = id
        return self

    def is_error(self):
        return bool(self.error)

    def with_error(self, error):
        self.error = error
        return self

    def set_error(self, error):
        self.error = error

    def add_argument(self, name, value):
        self.arguments[name] = value
        return self

    def with_arguments(self, arguments):
        self.arguments = arguments
        return self

    def set_tool(self, tool: LLMTool):
        self.tool = tool

    def __repr__(self):
        return f"LLMToolCall[id={self.id!r},name={self.name!r},arguments={self.arguments!r},error={self.error!r}]"

    def __eq__(self, other):
        return (self.name == other.name
                and self.id == other.id
                and self.error == other.error
                and self.arguments == other.arguments
                and self.tool == other.tool)

class LLMMessage:

    def __init__(self):
        self.role = None
        self.content = None

    def with_role(self, role):
        self.role = role
        return self

    def with_content(self, content):
        self.content = content
        return self

    def __repr__(self):
        return f"LLMMessage[role={self.role!r},content={self.content!r}]"

class LLMToolCallResponseMessage(LLMMessage):

    def __init__(self):
        super().__init__()
        self.callid = None

    def with_callid(self, callid):
        self.callid = callid
        return self

    def __repr__(self):
        return f"LLMToolCallResponseMessage[role={self.role!r},content={self.content!r},callid={self.callid!r}]"

class LLMToolCallMessage(LLMMessage):

    def __init__(self):
        super().__init__()
        self.calls: [LLMToolCall] = []

    def with_calls(self, calls):
        self.calls = calls
        return self

    def __repr__(self):
        return f"LLMToolCallMessage[role={self.role!r},content={self.content!r},calls={self.calls!r}]"

class LLMRequest:

    def __init__(self):
        self.task = None
        self.messages: [LLMMessage] = []
        self.max_tokens = config.config_get_by_key("maxOutputToken")
        self.reasoning_mode = config.config_get_by_key("reasoningMode")
        self.tools = []
        self.tool_by_name = {}

    def add_message(self, message):
        self.messages.append(message)
        return self

    def with_messages(self, messages):
        self.messages = messages
        return self

    def with_max_tokens(self, max_tokens):
        self.max_tokens = max_tokens
        return self

    def with_reasoning_mode(self, reasoning_mode):
        self.reasoning_mode = reasoning_mode
        return self

    def add_tool(self, tool: LLMTool):
        if tool.name in self.tool_by_name:
            self.tools.remove(self.tool_by_name[tool.name])
            del self.tool_by_name[tool.name]
        self.tools.append(tool)
        self.tool_by_name[tool.name] = tool
        return self

    def with_tools(self, tools: List[LLMTool]):
        self.tools = tools
        self.tool_by_name = { t.name: t for t in tools }
        return self

    def has_tool(self, name):
        return name in self.tool_by_name

    def get_tool(self, name):
        return self.tool_by_name.get(name, None)

    def __repr__(self):
        return f"LLMRequest[messages={self.messages!r}, max_tokens={self.max_tokens!r}, reasoning_mode={self.reasoning_mode!r}, tools={self.tools!r}]"

class LLMResponse:

    def __init__(self):
        self.calls: List[LLMToolCall] = []
        self.error = None
        self.timed_out = False
        self.output_limit_reached = False
        self.limit_notice = ""

    def add_tool_call(self, call: LLMToolCall):
        self.calls.append(call)
        return self

    def exhausted_without_usable_call(self):
        return self.output_limit_reached and all(call.is_error() for call in self.calls)

    def with_error(self, error: str):
        self.error = error
        return self

    def is_error(self):
        return bool(self.error)

    def __repr__(self):
        return f"LLMResponse[calls={self.calls!r},error={self.error!r}]"

    def __eq__(self, other):
        return self.calls == other.calls and self.error == other.error

class LLMProvider:
    """LLM provider implementation"""

    def start(self) -> None:
        """Configure and start LLM provider"""
        pass

    def stop(self) -> None:
        """Stop and LLM provider and free resources"""
        pass

    def chat(self, request: LLMRequest) -> LLMResponse:
        """Chat with LLM provider"""
        raise NotImplementedError()

def registerLLMProvider(id: str, provider: LLMProvider) -> None:
    """
    Register LLM provider in the registry.

    Arguments:
    id: the identifier of the plugin which is used to load it
    provider: the implementation of the provider
    """
    global _llmProviderRegistry
    logger.info(f"registerLLMProvider: registering LLM provider {id}")
    _llmProviderRegistry[id] = provider

_llmprovider: LLMProvider = None

def llmProviderStart(provider):
    """Select and start one of the LLM providers registered by plugins"""
    global _llmprovider
    _llmprovider = _llmProviderRegistry.get(provider, None)
    if _llmprovider is None:
        error = f"llmProviderStart: LLM provider plugin {provider} is not registered"
        logger.error(error)
        raise RuntimeError(error)
    _llmprovider.start()

def llmProviderChat(request, task=None):
    """Chat via selected LLM provider"""
    global _llmprovider
    try:
        request.task = task
        response = _validate_response(request, _llmprovider.chat(request))
        if task is not None and response.exhausted_without_usable_call():
            response.limit_notice = LLM_OUTPUT_LIMIT_MARKER if task.user_task else ""
        return response
    except Exception:
        logger.exception("Exception while getting LLM response")
        return LLMResponse()

def _validate_response(request: LLMRequest, response: LLMResponse) -> LLMResponse:
    if (
        not response.calls
        and not response.is_error()
        and not response.output_limit_reached
    ):
        return response.with_error("List of tool calls is empty")

    for call in response.calls:
        if call.is_error():
            continue
        if not request.has_tool(call.name):
            call.set_error(f"Unknown tool: {call.name!r}")
            continue
        call.set_tool(request.get_tool(call.name))
        for parameter in call.tool.parameters:
            if not parameter.name in call.arguments:
                call.set_error(f"Call tool parameter is not set: tool: {call.name!r}, parameter: {parameter.name!r}")
                break
            if not isinstance(call.arguments[parameter.name], str):
                call.set_error(f"Call tool parameter is not a string: tool: {call.name!r}, parameter: {parameter.name!r}")
                break
    return response

def getTools(skills):
    """Form a list of tools for LLM from the list of skills"""
    tools = []
    for name, desc, params in skills:
        tool = LLMTool().with_name(name).with_description(desc)
        for param in params:
            tool.add_parameter(LLMToolParameter().with_name(param))
        tools.append(tool)
    return tools

def llmRequestMessage(role, content):
    return LLMMessage().with_role(role).with_content(content)

def llmToolCallResponseMessage(role, callid, content):
    return (LLMToolCallResponseMessage().with_role(role)
                                        .with_callid(callid)
                                        .with_content(content))

def llmToolCallMessage(role, calls: [LLMToolCall], content):
    return (LLMToolCallMessage().with_role(role)
                                .with_calls(calls)
                                .with_content(content))

def llmRequest(prompt, episodes, max_tokens, reasoning_mode, tools):
    return (LLMRequest().with_messages([prompt] + episodes)
                       .with_max_tokens(max_tokens)
                       .with_reasoning_mode(reasoning_mode)
                       .with_tools(tools))

def llmResponseIsEmpty(response: LLMResponse):
    return len(response.calls) == 0

def llmResponseCalls(response: LLMResponse):
    return response.calls

def llmResponseIsError(response: LLMResponse):
    return response.is_error()

def llmResponseGetError(response: LLMResponse):
    return response.error

def llmToolCallGetName(call: LLMToolCall):
    return call.name

def llmToolCallGetId(call: LLMToolCall):
    return call.id

def llmToolCallGetArguments(call: LLMToolCall):
    return call.arguments

def llmToolCallIsError(call: LLMToolCall):
    return bool(call.error)

def llmToolCallGetError(call: LLMToolCall):
    return call.error

ESCAPE = str.maketrans({ '"': '\\"', '\\': '\\\\' })

def _metta_string(value):
    return '"' + str(value).translate(ESCAPE) + '"'

def llmToolCallToSExpr(call: LLMToolCall):
    if call.is_error():
        arguments = (arg if isinstance(arg, str) else json.dumps(arg, ensure_ascii=False)
                     for arg in call.arguments.values())
    else:
        arguments = (call.arguments[p.name] for p in call.tool.parameters
                     if p.name in call.arguments)

    fields = [_metta_string(call.name), *map(_metta_string, arguments)]
    command = "(" + " ".join(fields) + ")"
    if call.is_error():
        command = f"(Error {command} {_metta_string(call.error)})"
    return f"({_metta_string(call.id)} {command})"

def llmResponseToSExpr(response: LLMResponse) -> str:
    if response.is_error():
        return f"(Error () \"{str(response.error).translate(ESCAPE)}\")"
    else:
        sexpr = "("
        for call in response.calls:
            sexpr = sexpr + llmToolCallToSExpr(call)
        return sexpr + ")"


def _fit_tool_result(message, limit):
    """Fit the serialized message, including escaping, without changing the original."""
    if len(repr(message)) <= limit:
        return message
    text = message.content
    marker = "\n[truncated]\n"
    result = llmToolCallResponseMessage(message.role, message.callid, marker)
    if len(repr(result)) > limit:
        return None
    low, high = 0, min(len(text), limit)
    best = marker
    while low < high:
        size = (low + high + 1) // 2
        result.content = text[:size // 2] + marker + text[len(text) - (size + 1) // 2:]
        if len(repr(result)) <= limit:
            best = result.content
            low = size
        else:
            high = size - 1
    result.content = best
    return result


def _compact_tool_turns(messages, budget):
    """Reserve all call metadata, then share space left by short results."""
    kept = messages.copy()
    results = []
    for i, message in enumerate(kept):
        if message.role == "tool":
            results.append(i)
        else:
            budget -= len(repr(message))
    results.sort(key=lambda i: len(repr(kept[i])))
    for n, i in enumerate(results):
        fitted = _fit_tool_result(kept[i], budget // (len(results) - n))
        if fitted is None:
            return None
        kept[i] = fitted
        budget -= len(repr(fitted))
    return kept


def retainToolHistory(messages, budget):
    """Keep whole turns when possible, prioritizing the last two tool batches."""
    budget = int(budget)
    start = end = len(messages)
    used = 0
    batches = []
    for i in range(len(messages) - 1, -1, -1):
        message = messages[i]
        used += len(repr(message))
        if used > budget and len(batches) == 2:
            return messages[start:]
        if message.role != "user":
            continue
        if len(batches) < 2 and any(m.role == "tool" for m in messages[i:end]):
            batches.append(messages[i:end])
        end = i
        if used <= budget:
            start = i
        elif len(batches) == 2:
            break
    if used > budget and batches:
        if len(batches) == 2:
            compact = _compact_tool_turns(batches[1] + batches[0], budget)
            if compact is not None:
                return compact
        # Even the newest batch's metadata may exceed the limit. Never orphan a call.
        return _compact_tool_turns(batches[0], budget) or batches[0]
    return messages[start:]


class AutonomousTask:
    # Detect up to sixteen distinct turns in a cycle, including multi-tool batches.
    max_cycle = 16

    def __init__(self, timeout_seconds, queued_seconds=0, cancel_event=None, *, user_task=False):
        timeout = float(timeout_seconds)
        self.deadline = monotonic() - queued_seconds + timeout if timeout > 0 else None
        self.turns = deque(maxlen=3 * self.max_cycle)
        self.cancel_event = cancel_event if cancel_event is not None else Event()
        self.user_task = user_task

    def expired(self):
        return self.deadline is not None and monotonic() >= self.deadline

    def remaining_seconds(self):
        return None if self.deadline is None else max(0, self.deadline - monotonic())

    def cancelled(self):
        return self.cancel_event.is_set() or self.expired()

    def wait_for_cancel(self, seconds):
        remaining = self.remaining_seconds()
        if remaining is not None:
            seconds = min(seconds, remaining)
        return self.cancel_event.wait(seconds) or self.expired()

    def repeated_tool(self, response):
        """Stop before dispatching the first turn of a fourth identical cycle."""
        if llmTurnEnded(response):
            return ""
        batch = []
        for call in response.calls:
            if call.is_error():
                # Failed calls may have missing or non-string parameters, or no tool schema.
                batch.append((call.name, str(call.error), json.dumps(call.arguments, sort_keys=True)))
                continue
            if call.name == "nop":
                continue
            if call.name == "pin":
                self.turns.clear()
                batch.clear()
                continue
            args = tuple(call.arguments[p.name] for p in call.tool.parameters)
            batch.append((call.name, args))
        if not batch:
            return ""

        turn = tuple(batch)
        history = list(self.turns)
        for size in range(1, len(history) // 3 + 1):
            cycle = history[-size:]
            if turn == cycle[0] and history[-3 * size:] == cycle * 3:
                return batch[0][0] or "unnamed tool"
        self.turns.append(turn)
        return ""


def newUserTask(timeout):
    from channels import commChannelTaskAge, commChannelTaskCancelEvent

    return AutonomousTask(timeout, commChannelTaskAge(), commChannelTaskCancelEvent(), user_task=True)


def llmTurnEnded(response):
    return response.timed_out or bool(response.limit_notice)
