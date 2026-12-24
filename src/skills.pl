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
    ; Out = Text
    ).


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
