%Gets shell command return, plus the process if time limit is not met, returning timeout_error:
shell(Cmd, Out) :-
    tmp_file_stream(text, TmpFile, TmpInit),
    close(TmpInit),
    open(TmpFile, write, TmpOut, [type(text)]),
    catch(
        setup_call_cleanup(
            process_create(
                path(timeout),
                ['-k', '1s', '5s', 'sh', '-c', Cmd],
                [ stdout(stream(TmpOut)),
                  stderr(stream(TmpOut)),
                  process(P)
                ]
            ),
            (
                process_wait(P, Status),
                close(TmpOut),
                read_file_to_string(TmpFile, Text, [])
            ),
            (
                catch(close(TmpOut), _, true),
                catch(delete_file(TmpFile), _, true)
            )
        ),
        E,
        (
            catch(close(TmpOut), _, true),
            catch(delete_file(TmpFile), _, true),
            throw(E)
        )
    ),
    ( Status = exit(124) -> Out = timeout_error
    ; Status = exit(137) -> Out = timeout_error
    ; Status = killed(_) -> Out = timeout_error
    ; Status = exit(Code), Code =\= 0 ->
        format(string(Header), 'Shell exited with status ~d', [Code]),
        TailLimit = 2048,
        string_length(Text, Length),
        ( Text == "" -> Message = Header
        ; Length > TailLimit ->
            sub_string(Text, _, TailLimit, 0, Tail),
            atomics_to_string([Header, "[earlier output truncated]", Tail], "\n", Message)
        ; atomics_to_string([Header, Text], "\n", Message)
        ),
        throw(error(shell, Message))
    ; Out = Text
    ).

% A broken string literal can still parse as a shell call with extra arguments.
% Check the top-level call before eval can treat it as a partial application.
read_metta_tool_expression(Text, Code) :-
    sread(Text, Code),
    ( nonvar(Code), Code = [Name|Args], Name == shell, Args \= [_] ->
        throw(error(syntax_error(shell),
                    "shell expects one command argument. Escape double quotes inside the MeTTa string."))
    ; true
    ).

% Validate MeTTa file syntax and top-level (skill ...) declarations using PeTTa's
% own reader/parser without registering predicates or executing !(...) expressions.
% Returns "" when valid, or the error text.
validate_metta_syntax(Text, ErrorMsg) :-
    catch(
        (
            string_codes(Text, Cs),
            strip(Cs, 0, Codes),
            ( phrase(top_forms(Forms, 1), Codes) -> true
            ; throw(error(syntax_error('invalid MeTTa syntax'), none))
            ),
            maplist(check_metta_form, Forms),
            ErrorMsg = ""
        ),
        E,
        ( E = error(syntax_error(Msg), _) -> atom_string(Msg, ErrorMsg)
        ; format(string(ErrorMsg), '~w', [E])
        )
    ),
    !.

check_metta_form(form(S)) :-
    sread(S, Term),
    check_skill_declaration(Term).
check_metta_form(runnable(S)) :- sread(S, _).

check_skill_declaration(Term) :-
    nonvar(Term),
    Term = [Head | Rest],
    Head == skill, !,
    ( Rest = [Name, Desc, Args],
      atom(Name),
      string(Desc),
      is_list(Args),
      maplist(atom, Args) -> true
    ; throw(error(syntax_error('invalid (skill name "description" (arg1 arg2)) declaration: name and parameter names must be plain symbols without $'), none))
    ).
check_skill_declaration(_).

first_char(Str, C) :- sub_string(Str, 0, 1, _, C).

gc(true) :- garbage_collect,
            garbage_collect_atoms,
            trim_stacks.

read_file_tail(Path, MaxChars, Text) :-
    setup_call_cleanup(
        open(Path, read, In, [type(text), encoding(utf8)]),
        (
            seek(In, 0, eof, End),
            Start is max(0, End - MaxChars),
            seek(In, Start, bof, _),
            read_string(In, _, Text)
        ),
        close(In)
    ).

% Serialize a MeTTa S-expression for history.metta while escaping backslashes,
% quotes, and line separators inside string literals via helper.format_history_string.
format_history_sexpr(X, S) :- var(X), !, swrite(X, S).
format_history_sexpr([], "()") :- !.
format_history_sexpr(X, S) :-
    is_list(X), !,
    maplist(format_history_sexpr, X, Parts),
    atomics_to_string(Parts, ' ', Body),
    format(string(S), '(~w)', [Body]).
format_history_sexpr(X, S) :-
    string(X), !,
    py_call(helper:format_history_string(X), S, [py_string_as(string)]).
format_history_sexpr(X, S) :- swrite(X, S).
