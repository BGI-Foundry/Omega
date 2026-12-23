!(import! &self ./tests/lib/utils)
!(import! &self ../src/helper.py)
!(import! &self ./src/utils)
!(import! &self ./src/memory)

; Formatted record keeps embedded timestamp/header lines inside single-line quoted strings
(= (sampleRecord)
   (formatHistoryRecord
     "2026-07-30 12:00:00"
     "first\n(\"2026-12-10 12:00:00\"\nHUMAN_MESSAGE: second _newline_ _quote_ _apostrophe_"
     ((send "ok \"quoted\"\n(\"2026-12-10 12:00:00\""))
     True
     ()))

!(test (contains-text (sampleRecord) "(\"2026-07-30 12:00:00\"") True)
!(test (contains-text (sampleRecord) "_newline_ _quote_ _apostrophe_") True)
!(test (contains-text (sampleRecord) "\\n(\\\"2026-12-10 12:00:00\\\"") True)
!(test (contains-text (sampleRecord) "ok \\\"quoted\\\"\\n(\\\"2026-12-10 12:00:00\\\"") True)
!(test (contains-text (sampleRecord) "\\\\\\\"quoted\\\\\\\"") False)
!(test (contains-text (sampleRecord) "\n(\"2026-12-10 12:00:00\"") False)
!(test (contains-text (sampleRecord) "\nHUMAN_MESSAGE: second") False)
!(test (contains-text (sampleRecord) "ERROR_FEEDBACK:") False)

; Formatted record round-trips cleanly through sread as a valid S-expression
!(test (car-atom (sread (sampleRecord))) "2026-07-30 12:00:00")

; Follow-up turn (msgnew = False) omits HUMAN_MESSAGE
(= (followUpRecord)
   (formatHistoryRecord
     "2026-07-30 12:01:00"
     "previous message"
     ((nop))
     False
     ()))

!(test (contains-text (followUpRecord) "HUMAN_MESSAGE:") False)
!(test (car-atom (sread (followUpRecord))) "2026-07-30 12:01:00")

; Multiline ERROR_FEEDBACK stays on one line and still parses through sread
(= (errorRecord)
   (formatHistoryRecord
     "2026-07-30 12:02:00"
     "run shell"
     ((shell "cat log"))
     True
     (("line1\n(\"2026-12-10 12:00:00\"" (shell "cat log")))))

!(test (contains-text (errorRecord) "ERROR_FEEDBACK:") True)
!(test (contains-text (errorRecord) "\n(\"2026-12-10 12:00:00\"") False)
!(test (car-atom (sread (errorRecord))) "2026-07-30 12:02:00")

; OpenClaw-style multiline note keeps all records in one escaped string literal
(= (sampleNote)
   (formatHistoryNote
     "2026-07-30 12:03:00"
     "OPENCLAW_RESULT id=oc-1 status=ok responseId=resp_1 task=a reply=b\nOPENCLAW_RESULT id=oc-2 status=ok responseId=resp_2 task=c reply=d"))

!(test (contains-text (sampleNote) "OPENCLAW_RESULT id=oc-1 status=ok") True)
!(test (contains-text (sampleNote) "OPENCLAW_RESULT id=oc-2 status=ok") True)
!(test (contains-text (sampleNote) "\nOPENCLAW_RESULT id=oc-2") False)
!(test (car-atom (sread (sampleNote))) "2026-07-30 12:03:00")
