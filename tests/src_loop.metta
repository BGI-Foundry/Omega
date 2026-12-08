!(import! &self ./tests/lib/utils)
!(import! &self (library lib_import))
!(import! &self (library lib_patrick))
!(import! &self (library lib_llm))
!(import! &self ../src/helper.py)
!(import! &self ./src/utils)

; Stubs for getContext dependencies (defined before importing ./src/loop)
(= (provider) TestProvider)
(= (getPrompt TestProvider) "Line1\nLine2 with \"quotes\" and 'apostrophes'")
(= (getSkillRules) (send))
(= (memoryDirectory) "/tmp/omega-test-memory")
(= (getHistory) "USER: alpha_newline_beta _quote_ _apostrophe_\nLine2 \"quoted\" 'single'")

!(import! &self ./src/loop)

(= (firstContext)
   (let $c (getContext) (progn (cut) $c)))

; getContext preserves literal _newline_, _quote_, _apostrophe_ as plain text
!(test (contains-text (firstContext) "alpha_newline_beta _quote_ _apostrophe_") True)

; getContext preserves real quotes and apostrophes without replacing them
!(test (contains-text (firstContext) "with \"quotes\" and 'apostrophes'") True)
!(test (contains-text (firstContext) "_quote_quotes_quote_") False)
!(test (contains-text (firstContext) "_apostrophe_apostrophes_apostrophe_") False)

; Empty channel message via (repr (receive)) has string_length 0
!(test (string_length (repr (py-call (helper.normalize_string "")))) 0)

; Channel message passes through repr without altering literal words or quotes
!(test (repr (py-call (helper.normalize_string "alpha_newline_beta _quote_ _apostrophe_")))
       "alpha_newline_beta _quote_ _apostrophe_")
!(test (contains-text (repr (py-call (helper.normalize_string "Say \"hello\" and 'bye'"))) "\"hello\"") True)
!(test (contains-text (repr (py-call (helper.normalize_string "Say \"hello\" and 'bye'"))) "_quote_") False)
!(test (contains-text (repr (py-call (helper.normalize_string "Say \"hello\" and 'bye'"))) "_apostrophe_") False)
