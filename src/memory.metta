;Configured at runtime memory and history in amount of characters:
(= (maxFeedback) (empty))
(= (maxRecallItems) (empty))
(= (maxEpisodeRecallLines) (empty))
(= (maxHistory) (empty))
(= (maxToolHistory) (empty))
(= (embeddingprovider) (empty))

(= (initMemory)
   (progn (log INFO "memory" "Initializing memory")
          (configure maxFeedback 50000)
          (configure maxRecallItems 20)
          (configure maxEpisodeRecallLines 20)
          (configure maxHistory 50000)
          (configure maxToolHistory 120000)
          (configure embeddingprovider Local) ;OpenAI, ASICloud or Local
          (if (== (embeddingprovider) Local)
              (py-call (lib_llm_ext.initLocalEmbedding)) _)))

(= (getPrompt $provider)
   (let $model_prompt
         (library Omega (py-str ("./prompts/prompt_" $provider ".txt")))
     (if (exists-file $model_prompt)
         (read-file $model_prompt)
         (let $default_prompt ;Safely read the default prompt. Return an empty string if the file does not exist.
               (library Omega ./prompts/prompt.txt)
           (if (exists-file $default_prompt)
               (read-file $default_prompt)
               "")))))

(= (getHistory)
   (let $history_file
         (library Omega ./memory/history.metta)
     (if (exists-file $history_file) ;Safely read the history. Return an empty string if the file does not exist.
         (read_file_tail $history_file (maxHistory))
         "")))

(= (formatHistoryRecord $ts $lastmessage $response $msgnew $err)
   (let* (($resp_str (format_history_sexpr $response))
          ($err_str (if (== $err ()) "" (format_history_sexpr $err))))
     (if $msgnew
         (py-call (helper.format_history_record $ts $lastmessage $resp_str 1 $err_str))
         (py-call (helper.format_history_record $ts "" $resp_str 0 $err_str)))))

(= (formatHistoryNote $ts $text)
   (py-call (helper.format_history_note $ts $text)))

(= (addToHistory $lastmessage $response $msgnew)
   (appendToHistory
     (formatHistoryRecord (get_time_as_string) $lastmessage $response $msgnew (get-state &error))))

(= (embed $str)
   (if (== (embeddingprovider) Local)
       (py-call (lib_llm_ext.useLocalEmbedding $str))
       (py-call (rag.cloud_embed $str))))

(= (appendToHistory $record)
   (append-file-raw (library Omega ./memory/history.metta) $record))

(= (remember $str)
   (case (catch (py-call (lib_chromadb.remember $str (embed $str) (get_time_as_string))))
     (((Error $type $details)
       (Error remember
         (string_concat
           "Memory write failed. Do not ignore the user's request. Tell the user that the data was not stored. Do not claim to have remembered it. Details: "
           (repr (Error $type $details)))))
      ($result REMEMBER-SUCCESS))))

(= (query $str)
   (case (catch (py-call (lib_chromadb.query (embed $str) (maxRecallItems))))
     (((Error $type $details)
       (Error query
         (string_concat
           "Memory query failed. Do not ignore the user's request. Tell the user that memory could not be searched. Details: "
           (repr (Error $type $details)))))
      ($result $result))))

(= (episodes $time)
   (py-call (helper.around_time $time (maxEpisodeRecallLines))))
