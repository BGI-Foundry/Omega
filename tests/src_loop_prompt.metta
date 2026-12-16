!(import! &self ./tests/lib/utils)
!(import! &self ./src/utils)
!(import! &self ../src/providers.py)
!(import! &self ./src/providers)

(= (provider) Test)
(= (getPrompt $provider) "Use \"double quotes\".\nKeep the literal _quote_.")
(= (getHistory) "Last command: printf '%s' \"two words\"")
(= (getSkillRules) ("first rule" "second rule"))
(= (memoryDirectory) "/tmp")

!(import! &self ./src/loop)

!(test (let $system (llmRequestMessage role "system" content (getContext))
         (let $content (py-call (getattr $system "content"))
           (and (contains-text $content (getPrompt Test))
                (contains-text $content (getHistory)))))
       True)
