import config
import logging
from typing import List
import json
import copy
import traceback
import utils

logger = logging.getLogger(__name__)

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
        self.provider_data = None

    def with_calls(self, calls):
        self.calls = calls
        return self

    def __repr__(self):
        return f"LLMToolCallMessage[role={self.role!r},content={self.content!r},calls={self.calls!r}]"

class LLMRequest:

    def __init__(self):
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
        self.provider_data = None
        self.output_limit_reached = False
        self.limit_notice = ""

    def add_tool_call(self, call: LLMToolCall):
        self.calls.append(call)
        return self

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

_llmproviders = {}

def llmProvidersInitDict():
    """Create a fresh role lookup table for startup."""
    global _llmproviders
    _llmproviders = {}


def llmProviderStart(role, provider, model, api_token_var, openaiapi_url):
    """Create an independent, configured provider instance for a catalog role."""
    if role in _llmproviders:
        raise ValueError(f"Duplicate provider role: {role}")
    prototype = _llmProviderRegistry.get(provider)
    if prototype is None:
        raise RuntimeError(f"LLM provider plugin {provider} is not registered")
    instance = copy.deepcopy(prototype)
    instance.start()
    delegate = getattr(instance, "delegate", None)
    if delegate is not None:
        if model not in ("", "none", None):
            delegate._model_name = model
        if api_token_var not in ("", "none", None):
            delegate._var_name = api_token_var
        if provider == "OpenAIAPI" and openaiapi_url not in ("", "none", None):
            delegate._base_url = openaiapi_url
        delegate._gateway_route = f"catalog/{role}"
    _llmproviders[role] = instance
    logger.info("Started LLM provider role=%s provider=%s model=%s",
                role, provider, getattr(delegate, "_model_name", model))

def router_function_name(router):
    """Return the MeTTa function name for a configured router."""
    return f"{router}-LLM-ROUTER"


def llmRequestContentsNormalized(request, previous=None):
    """Prefix user/assistant/tool contents with segment_<role>, join, replace [](),.: with spaces, and lowercase."""
    messages = request.messages
    if not utils.no_value(previous):
        # Route on fresh results and the current input only. The model still sees full history.
        messages = pendingToolResults(previous) + messages[-1:]
    # System messages are intentionally omitted from normalized contents.
    # If role "system" becomes relevant it can be included, type = LLMMessage
    contents = [
        f"segment_{message.role} {message.content}"
        for message in messages
        if (type(message) is LLMMessage and message.role == "user")
        or (type(message) is LLMToolCallMessage and message.role == "assistant")
        or (type(message) is LLMToolCallResponseMessage and message.role == "tool")
    ]
    return " ".join(contents).translate(str.maketrans({char: " " for char in "[](),.:"})).lower()

def llmProviderChat(request, role):
    if not isinstance(role, str):
        # An unresolved MeTTa call includes the prompt after the router name.
        router = "<unknown>"
        if isinstance(role, list) and role and isinstance(role[0], str) and role[0].endswith("-LLM-ROUTER"):
            router = role[0]
        utils.panic(f"Fatal problem calling LLM. Unknown or invalid LLM router: {router!r}. Check the router catalog.")

    try:
        stage = "looking up provider by role."
        provider = _llmproviders[role]
        stage = f"calling {type(provider).__name__}.chat"
        response = provider.chat(request)
        stage = f"validating {type(provider).__name__} response"
        return _validate_response(request, response)
    except Exception:
        utils.panic("Fatal problem calling LLM. Possible causes: LLM router catalog (if used), bad provider or model parameters. "
                    f"LLM failure for role={role!r} while {stage}\n{traceback.format_exc()}")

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

def llmResponseMessage(response: LLMResponse) -> LLMToolCallMessage:
    """Build the assistant tool-call message with any provider-owned output."""
    message = llmToolCallMessage("assistant", response.calls, "[TOOL CALL]")
    message.provider_data = response.provider_data
    return message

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


def pendingToolResults(messages):
    """Keep only the calls and results appended since the last model request."""
    start = len(messages)
    while start and messages[start - 1].role == "tool":
        start -= 1
    if 0 < start < len(messages) and messages[start - 1].role == "assistant":
        return messages[start - 1:]
    return []


def retainToolHistory(messages, budget):
    """Keep the latest tool turn intact. Only older turns count against maxToolHistory."""
    budget = int(budget)
    turns = []
    end = len(messages)
    for i in range(len(messages) - 1, -1, -1):
        # A wake or a new user message can carry over pending calls without their prompt.
        if messages[i].role != "user" and not (i == 0 and messages[i].role == "assistant"):
            continue
        turn = messages[i:end]
        end = i
        sizes = [len(m.content or "") for m in turn if m.role == "tool"]
        if not sizes:
            continue
        if not turns:
            # The loop already applies maxFeedback to each fresh result.
            turns.append(turn)
            continue

        budget -= sum(len(m.content or "") for m in turn if m.role != "tool")
        calls = (call for m in turn if m.role == "assistant" for call in m.calls)
        for call in calls:
            budget -= len(json.dumps([call.id, call.name, call.arguments], ensure_ascii=False))
        size = sum(sizes)
        if size <= budget:
            turns.append(turn)
            budget -= size
            continue

        # Keep short results whole, then share the remaining space among long ones.
        for n, length in enumerate(sorted(sizes)):
            limit = budget // (len(sizes) - n)
            if length > limit:
                break
            budget -= length

        # Symmetric cuts replace the previous marker when a preview shrinks again.
        marker = "\n[truncated]\n"
        if limit >= len(marker) + 2:
            half = (limit - len(marker)) // 2
            for j, message in enumerate(turn):
                if message.role == "tool" and len(message.content or "") > limit:
                    text = message.content[:half] + marker + message.content[-half:]
                    turn[j] = llmToolCallResponseMessage("tool", message.callid, text)
            turns.append(turn)
        break

    return [m for turn in reversed(turns) for m in turn]
