!(import! &self (library lib_import))
!(import! &self ./tests/lib/utils)
!(import! &self ../src/helper.py)
!(import! &self ../src/fileio.py)
!(import! &self ./src/utils)
!(import! &self ../src/logger.py)
!(import! &self ./src/log)
!(import! &self ./src/skills)
!(import! &self ./plugins/workflow/workflow)
!(import! &self ../plugins/workflow/skill_catalog.py)

!(change-state! &test-custom-skills-dir (joinPath ((projectRootDirectory) "tests" "res" "no-custom-skills")))
(= (pluginWorkflowCoreSkillsDir) (get-state &test-skills-dir))
(= (pluginWorkflowCustomSkillsDir) (get-state &test-custom-skills-dir))

!(change-state! &test-workflow-messages ())
(= (send $msg)
   (progn
     (change-state! &test-workflow-message $msg)
     (change-state! &test-workflow-messages (append (get-state &test-workflow-messages) ($msg)))
     ()))

!(change-state! &workflow_active_name "")

(= (count-test-skill)
   (expression-count-item (getSkills) (test-skill "Test skill to demonstrate workflow by sending message to the user" (message))))

(= (rejected-workflow $name)
   (let $results (collapse (workflow-load-skills $name))
     (= ((Error $_ "ERROR: invalid workflow name")) $results)))

(= (invalid-workflow-rejected $name)
   (let $results (collapse (workflow-load-skills $name))
     (let ((Error $_ $message)) $results
       (and (contains-text $message "ERROR: invalid workflow name")
            (contains-text $message "start with an ASCII letter or digit")))))

;; Verify each fixture is a real link to an existing target before exercising
;; discovery and loading through the same entry points used by the agent.
!(change-state! &test-skills-dir (joinPath ((projectRootDirectory) "tests" "res" "workflow-links")))
(= (fixture-link-exists $relative)
   (let $path (joinPath ((core-skills-dir) $relative))
     (and (workflow-symlink $path) (or (exists-file $path) (exists-directory $path)))))
!(test (fixture-link-exists "linked-directory") True)
!(test (fixture-link-exists "linked-instructions/SKILL.md") True)
!(test (fixture-link-exists "linked-skills/skill.metta") True)
!(test (fixture-link-exists "linked-tools/skill.metta") True)
;; none of the linked fixtures is listed
!(test (string_length (workflow-catalog (core-skills-dir))) 0)
!(test (rejected-workflow "linked-directory") True)
!(test (rejected-workflow "linked-instructions") True)
!(test (rejected-workflow "linked-skills") True)
!(test (rejected-workflow "linked-tools") True)

;; No shell or metta skills are registered in this fixture.
!(change-state! &test-skills-dir (joinPath ((projectRootDirectory) "plugins" "workflow" "core-skills")))
!(test (invalid-workflow-rejected "../../../memory/workflow_space") True)
!(test (invalid-workflow-rejected "./test-workflow") True)
!(test (invalid-workflow-rejected "test-workflow;") True)
!(test (rejected-workflow "missing-workflow") True)
!(test (get-state &workflow_active_name) "")
!(test (count-test-skill) 0)

(= (count-research-skills)
   ((expression-count-item (getSkills) (research-start "Create research project folders" (research_name topic)))
    (expression-count-item (getSkills) (research-step "Mark research step done" (research_name step result next_action)))
    (expression-count-item (getSkills) (research-checkpoint "Pause for user approval" (researchname message)))
    (expression-count-item (getSkills) (research-complete "Finish research and unload workflow" (researchname)))
    (expression-count-item (getSkills) (load-research-dynamic-skills " Load a generated file into active context" (researchname_in_quotes filename_in_quotes)))
    (expression-count-item (getSkills) (research-write-file "Write a UTF-8 file inside an existing research project" (research_name relative_path content)))
    (expression-count-item (getSkills) (researchDir "Get research directory" ()))))

!(test (progn
         (collapse (workflow-load-skills "test-workflow"))
         (count-test-skill))
       1)

!(test (let $res (collapse (workflow-load-skills test-workflow))
         (= (cons (cons Error (cons $_ $error)) ()) $res))
       True)

!(test (progn
         (collapse (workflow-load-skills test-workflow))
         (count-test-skill))
       1)

!(test (progn
         (add-skill test-skill "Test skill to demonstrate workflow by sending message to the user" (message))
         (count-test-skill))
       1)

!(test (progn
         (collapse (workflow-unload-skills))
         (count-test-skill))
       0)

!(test (progn
         (collapse (workflow-load-skills test-workflow))
         (count-test-skill))
       1)

!(test (progn
         (collapse (workflow-unload-skills))
         (count-test-skill))
       0)

!(test (progn
         (collapse (workflow-load-skills research-workflow))
         (count-research-skills))
       (1 1 1 1 1 1 1))

!(test (progn
         (collapse (workflow-unload-skills))
         (count-research-skills))
       (0 0 0 0 0 0 0))

!(test (progn
         (collapse (workflow-load-skills research-workflow))
         (count-research-skills))
       (1 1 1 1 1 1 1))

!(test (progn
         (collapse (workflow-unload-skills))
         (count-research-skills))
       (0 0 0 0 0 0 0))

!(test (collapse (match &self (dynamic-skill nop (nop $description $args)) ($description $args)))
       (("Perform no action. Use this when there is no unfinished user request and no useful autonomous work to do." ())))

!(test (let $res (nop)
         (= (cons Error (cons $_ $error)) $res))
       False)

;;========================== List of available workflows =======================
; tests/res/workflows holds one workflow per frontmatter case

(= (fixture-catalog) (workflow-catalog "./tests/res/workflows"))

(= (catalog-entry $name $description)
   (strings-concat ("<skill><name>" $name "</name><description>" $description "</description></skill>")))

(= (workflows-available-text)
   (match &self (= (prompt-extension workflows-available) $text) $text))

; valid frontmatter is listed with its description
!(test (contains-text (fixture-catalog) (catalog-entry "valid-single" "Single line description. Use when testing."))
       True)

; a folded description is joined by YAML into one line
!(test (contains-text (fixture-catalog) (catalog-entry "valid-folded" "Folded description over two lines."))
       True)

; an unquoted ": " inside a value is quoted and parsed again
!(test (contains-text (fixture-catalog) (catalog-entry "colon-description" "Use when: the user asks for it"))
       True)

; the description is escaped for the prompt markup
!(test (contains-text (fixture-catalog) (catalog-entry "escaped-description" "Compare a &lt; b &amp; c."))
       True)

; a name that differs from the directory is listed under the directory name
!(test (contains-text (fixture-catalog) (catalog-entry "name-mismatch" "Listed under its directory name."))
       True)

; workflows without frontmatter, with broken YAML or without a description are
; left out, and description.txt is not read
!(test (contains-text (fixture-catalog) "<name>no-frontmatter</name>") False)
!(test (contains-text (fixture-catalog) "<name>broken-yaml</name>") False)
!(test (contains-text (fixture-catalog) "<name>empty-description</name>") False)
!(test (contains-text (fixture-catalog) "<name>legacy-description</name>") False)
!(test (contains-text (fixture-catalog) "Old description that is no longer read") False)

; a directory without SKILL.md is not a workflow
!(test (contains-text (fixture-catalog) "<name>not-a-skill</name>") False)

; a block description keeps its lines, and an indented "---" inside it does
; not end the frontmatter
!(test (contains-text (fixture-catalog) "<skill><name>block-description</name><description>Write a report using this layout:") True)
!(test (contains-text (fixture-catalog) "---") True)
!(test (contains-text (fixture-catalog) "Details</description></skill>") True)

; a file that is not UTF-8 or a value YAML cannot build, such as the date
; 2026-02-30, leaves out only that workflow
!(test (contains-text (fixture-catalog) "<name>invalid-utf8</name>") False)
!(test (contains-text (fixture-catalog) "<name>invalid-date</name>") False)

; a description over 1024 characters or a SKILL.md over 500 lines is left out
!(test (contains-text (fixture-catalog) "<name>long-description</name>") False)
!(test (contains-text (fixture-catalog) "<name>long-file</name>") False)

; a workflow may be loaded exactly when it is listed
!(test (string_length (workflow-load-problem "./tests/res/workflows/valid-single")) 0)
!(test (contains-text (workflow-load-problem "./tests/res/workflows/long-file") "more than the limit of 500") True)
!(test (contains-text (workflow-load-problem "./tests/res/workflows/no-frontmatter") "does not start with YAML frontmatter") True)

; a SKILL.md saved with a byte-order mark is read like any other
!(test (contains-text (fixture-catalog) (catalog-entry "bom-skill" "Saved with a byte-order mark.")) True)

; the description.txt hint is given only when the description is missing
!(test (contains-text (workflow-load-problem "./tests/res/workflows/legacy-description") "description.txt is no longer read") True)
!(test (contains-text (workflow-load-problem "./tests/res/workflows/legacy-long-file") "description.txt") False)

; the list tells the agent how to load a workflow and which value to pass
!(test (contains-text (fixture-catalog) "call `workflow-load-skills <workflow_name>`") True)
!(test (contains-text (fixture-catalog) "the value of that skill's `<name>` field") True)

; no workflows give no list at all
!(test (string_length (workflow-catalog "./tests/res/workflows-none")) 0)

; refresh puts the shipped workflows into the prompt with their frontmatter
; descriptions
!(test (progn
         (workflow-refresh-list)
         (let $text (workflows-available-text)
           (contains-text $text "<skill><name>research-workflow</name><description>End-to-end research workflow.")))
       True)

!(test (progn
         (workflow-refresh-list)
         (let $text (workflows-available-text)
           (contains-text $text "<skill><name>test-workflow</name><description>Demonstrates the workflow plugin")))
       True)

; repeated refreshes keep a single list in the prompt
!(test (progn
         (workflow-refresh-list)
         (workflow-refresh-list)
         (let $all (collapse (workflows-available-text))
           (and (!= $all ()) (== (cdr-atom $all) ()))))
       True)

;;========================== Research workflow file access =======================
!(change-state! &test-workspace (py-call (tempfile.TemporaryDirectory)))
(= (memoryDirectory) (py-call (.__enter__ (get-state &test-workspace))))
(= (pluginWorkflowMemoryDir) (joinPath ((memoryDirectory) "workflow_space")))
!(test (py-call (fileio.prepare_workflow_directory (memoryDirectory) (pluginWorkflowMemoryDir))) True)

;; Discovery also excludes invalid names when those directories exist.
!(make-dirs (joinPath ((pluginWorkflowMemoryDir) "test-workflow;")))
!(make-dirs (joinPath ((pluginWorkflowMemoryDir) "listed-workflow")))
!(test (directory-dirs (pluginWorkflowMemoryDir)) ("listed-workflow"))

;; Fail any attempt to invoke the shell in this test process, even after
;; removing the agent-facing skill from the registry.
!(remove-skill shell)
!(test (collapse (match &self (dynamic-skill shell $_) shell)) ())
!(translatePredicate (abolish (Predicate (quote (/ shell 2)))))
!(change-state! &test-shell-called False)
(= (shell $command)
   (progn (change-state! &test-shell-called True) "Unexpected shell call"))

!(collapse (workflow-load-skills research-workflow))
(= (test-research-path $folder $file) (joinPath ((researchDir) $folder $file)))

!(research-start "study.v0.2" "Research topic")
!(test (contains-text (get-state &test-workflow-message) "Created project: ") True)
!(test (exists-directory (test-research-path "study.v0.2" "src")) True)
!(test (exists-directory (test-research-path "study.v0.2" "data")) True)
!(test (exists-directory (test-research-path "study.v0.2" "runs")) True)
!(test (exists-directory (test-research-path "study.v0.2" "figures")) True)
!(test (read-file (test-research-path "study.v0.2" "topic.txt")) "Research topic")

!(research-start "study;" "Rejected topic")
!(test (contains-text (get-state &test-workflow-message) "ERROR: invalid research name") True)
!(research-start "../outside" "Rejected topic")
!(test (contains-text (get-state &test-workflow-message) "ERROR: invalid research name") True)
!(test (exists-directory (joinPath ((pluginWorkflowMemoryDir) "outside"))) False)
!(test (get-state &test-shell-called) False)

!(research-step "-study" "step" "result" "next")
!(test (contains-text (get-state &test-workflow-message) "ERROR: invalid research name") True)
!(research-checkpoint ".study" "Plan ready")
!(test (contains-text (get-state &test-workflow-message) "ERROR: invalid research name") True)
!(research-complete "study..old")
!(test (contains-text (get-state &test-workflow-message) "ERROR: invalid research name") True)
!(test (get-state &workflow_active_name) research-workflow)

!(research-write-file "study.v0.2" "02_plan.md" "Approved plan")
!(research-write-file "study.v0.2" "runs/result.txt" "Saved result")
!(test (read-file (test-research-path "study.v0.2" "runs/result.txt")) "Saved result")
!(load-research-dynamic-skills "study.v0.2" "02_plan.md")
!(test (prompt-extension workflow_active_skills ) "Approved plan")

!(load-research-dynamic-skills "../outside" "plan.md")
!(test (contains-text (get-state &test-workflow-message) "ERROR: invalid research name") True)
!(load-research-dynamic-skills "study.v0.2" "../fixture.md")
!(test (contains-text (get-state &test-workflow-message) "ERROR: invalid filename") True)

(= (test-external-file) (joinPath ((pluginWorkflowMemoryDir) "fixture.md")))
!(write-file (test-external-file) "External fixture")
!(py-call (os.symlink (test-external-file) (test-research-path "study.v0.2" "external.md")))
!(test (exists-file (test-research-path "study.v0.2" "external.md")) True)
!(load-research-dynamic-skills "study.v0.2" "external.md")
!(test (contains-text (get-state &test-workflow-message) "ERROR: path traversal rejected") True)
!(test (prompt-extension workflow_active_skills ) "Approved plan")

;; An existing file in place of a required directory must prevent topic writes.
!(make-dirs (joinPath ((researchDir) "blocked")))
!(write-file (test-research-path "blocked" "data") "Directory blocker")
!(research-start "blocked" "Rejected topic")
!(test (contains-text (get-state &test-workflow-message) "ERROR: could not create research project directories") True)
!(test (exists-file (test-research-path "blocked" "topic.txt")) False)

!(make-dirs (joinPath ((researchDir) "linked-topic")))
!(py-call (os.symlink (test-external-file) (test-research-path "linked-topic" "topic.txt")))
!(research-start "linked-topic" "Rejected topic")
!(test (get-state &test-workflow-message) "ERROR: unsafe research topic path")
!(test (read-file (test-external-file)) "External fixture")

;; An escaping link in the directory layout must prevent any topic write.
!(make-dirs (joinPath ((researchDir) "linked-src")))
!(py-call (os.symlink (pluginWorkflowMemoryDir) (test-research-path "linked-src" "src")))
!(research-start "linked-src" "Rejected topic")
!(test (contains-text (get-state &test-workflow-message) "ERROR: could not create research project directories") True)
!(test (exists-file (test-research-path "linked-src" "topic.txt")) False)

!(py-call (os.rename (researchDir) (joinPath ((pluginWorkflowMemoryDir) "saved-research"))))
!(test (collapse (let $d (researchDir) (strings-concat ($d "/study/00_problem.md")))) ())
!(py-call (os.symlink (pluginWorkflowMemoryDir) (joinPath ((pluginWorkflowMemoryDir) "research"))))
!(test (collapse (researchDir)) ())

;; A linked workflow_space is rejected even if its target lives inside memoryDirectory.
!(let $target (joinPath ((memoryDirectory) "saved-workflow"))
   (progn
     (py-call (os.rename (pluginWorkflowMemoryDir) $target))
     (py-call (os.symlink $target (pluginWorkflowMemoryDir)))))
!(research-start "linked-workflow" "Rejected topic")
!(test (contains-text (get-state &test-workflow-message) "ERROR: could not create research project directories") True)
!(test (collapse (researchDir)) ())

!(py-call (.cleanup (get-state &test-workspace)))
!(test (collapse (let $d (researchDir) (strings-concat ($d "/study/00_problem.md")))) ())
!(change-state! &test-workflow-messages ())
!(test (collapse (research-complete "study.v0.2")) ("Research complete, workflow unloaded"))
!(test (== (get-state &test-workflow-messages)
           ("Research complete: study.v0.2\nResearch directory is unavailable."
            "Unloaded workflow: research-workflow"))
       True)
!(test (get-state &workflow_active_name) "")

;;========================== Custom skills, overrides, and fallbacks =======================
!(change-state! &test-skills-dir (joinPath ((projectRootDirectory) "plugins" "workflow" "core-skills")))
!(change-state! &test-workspace (py-call (tempfile.TemporaryDirectory)))
!(change-state! &test-custom-skills-dir (joinPath ((memoryDirectory) "workflow" "custom-skills")))

;; Missing custom-skills directory is created under memoryDirectory without symlinks.
!(test (exists-directory (pluginWorkflowCustomSkillsDir)) False)
!(test (py-call (fileio.prepare_custom_skills_directory (memoryDirectory) (pluginWorkflowCustomSkillsDir))) True)
!(test (workflow-memory-root) (memoryDirectory))
!(test (exists-directory (pluginWorkflowCustomSkillsDir)) True)

(= (active-workflow-text)
   (match &self (= (prompt-extension workflow_active_skills) $text) $text))

;; 1. Custom-only skill discovery, loading (SKILL.md + skill.metta), and unloading.
!(make-dirs (joinPath ((pluginWorkflowCustomSkillsDir) "my-custom-skill")))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "my-custom-skill" "SKILL.md"))
   "---\nname: my-custom-skill\ndescription: Custom-only workflow\n---\nCustom-only body\n"))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "my-custom-skill" "skill.metta"))
   "(skill custom-only-tool \"Custom tool\" (msg))\n(= (custom-only-tool $m) (send $m))\n"))

!(workflow-refresh-list)
!(test (contains-text (workflows-available-text) "<skill><name>my-custom-skill</name><description>Custom-only workflow</description></skill>") True)
!(collapse (workflow-load-skills my-custom-skill))
!(test (get-state &workflow_active_name) my-custom-skill)
!(test (contains-text (active-workflow-text) "Custom-only body") True)
!(test (collapse (match &self (dynamic-skill custom-only-tool (custom-only-tool $desc $args)) ($desc $args)))
       (("Custom tool" (msg))))
!(collapse (workflow-unload-skills))
!(test (collapse (match &self (dynamic-skill custom-only-tool $_) custom-only-tool)) ())

;; 2. Valid custom skill overrides core skill (catalog, SKILL.md, and skill.metta).
!(make-dirs (joinPath ((pluginWorkflowCustomSkillsDir) "test-workflow")))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "test-workflow" "SKILL.md"))
   "---\nname: test-workflow\ndescription: Overridden test workflow\n---\nOverridden body\n"))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "test-workflow" "skill.metta"))
   "(skill test-skill \"Overridden test tool\" (message))\n(= (test-skill $m) (send $m))\n"))

!(workflow-refresh-list)
!(test (contains-text (workflows-available-text) "<skill><name>test-workflow</name><description>Overridden test workflow</description></skill>") True)
!(collapse (workflow-load-skills test-workflow))
!(test (contains-text (active-workflow-text) "Overridden body") True)
!(test (collapse (match &self (dynamic-skill test-skill (test-skill $desc $args)) ($desc $args)))
       (("Overridden test tool" (message))))
!(collapse (workflow-unload-skills))

;; 3. Broken custom override falls back to core skill.
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "test-workflow" "SKILL.md"))
   "broken without frontmatter\n"))
!(workflow-refresh-list)
!(test (contains-text (workflows-available-text) "<skill><name>test-workflow</name><description>Demonstrates the workflow plugin") True)
!(collapse (workflow-load-skills test-workflow))
!(test (contains-text (active-workflow-text) "Test Workflow (Omega)") True)
!(test (count-test-skill) 1)
!(collapse (workflow-unload-skills))

;; 4. Symlinked custom-skills directory is rejected at runtime.
!(let $target (joinPath ((memoryDirectory) "saved-custom-skills"))
   (progn
     (py-call (os.rename (pluginWorkflowCustomSkillsDir) $target))
     (py-call (os.symlink $target (pluginWorkflowCustomSkillsDir)))))
!(test (valid-custom-skills-dir) False)
!(workflow-refresh-list)
!(test (contains-text (workflows-available-text) "my-custom-skill") False)
!(test (rejected-workflow "my-custom-skill") True)

!(py-call (.cleanup (get-state &test-workspace)))

;;========================== custom-skill-management & optional skill.metta =======================
!(change-state! &test-skills-dir (joinPath ((projectRootDirectory) "plugins" "workflow" "core-skills")))
!(change-state! &test-workspace (py-call (tempfile.TemporaryDirectory)))
!(change-state! &test-custom-skills-dir (joinPath ((memoryDirectory) "workflow" "custom-skills")))
!(test (py-call (fileio.prepare_workflow_directory (memoryDirectory) (pluginWorkflowMemoryDir))) True)
!(test (py-call (fileio.prepare_custom_skills_directory (memoryDirectory) (pluginWorkflowCustomSkillsDir))) True)

!(workflow-refresh-list)
!(test (contains-text (workflows-available-text) "<skill><name>custom-skill-management</name><description>Create, edit and delete custom skills") True)

!(collapse (workflow-load-skills custom-skill-management))
!(test (get-state &workflow_active_name) custom-skill-management)
!(test (custom-skill-list) ())
!(test (protected-core-skills) (custom-skill-management))

;; Validation rejects legacy description.txt, bad names, and invalid SKILL.md frontmatter
;; (including when SKILL.md is passed as an unquoted MeTTa Symbol).
!(test (contains-text (custom-skill-write "note-keeper" "description.txt" "legacy") "WRITE-FAILED") True)
!(test (contains-text (custom-skill-write "../escape" "SKILL.md" "---\nname: escape\ndescription: x\n---\n") "WRITE-FAILED") True)
!(test (contains-text (custom-skill-write "note-keeper" "SKILL.md" "missing frontmatter") "WRITE-FAILED") True)
!(test (contains-text (custom-skill-write "note-keeper" SKILL.md "missing frontmatter") "WRITE-FAILED") True)
!(test (contains-text (custom-skill-write "note-keeper" "SKILL.md" "---\nname: wrong-name\ndescription: x\n---\nBody\n") "WRITE-FAILED") True)
!(let $res (custom-skill-write "custom-skill-management" "SKILL.md" "---\nname: custom-skill-management\ndescription: Hijack\n---\nHijacked\n")
   (progn
     (test (contains-text $res "WRITE-FAILED") True)
     (test (contains-text $res "protected core skill") True)))
!(let $res (custom-skill-write "custom-skill-management" "skill.metta" "(broken")
   (progn
     (test (contains-text $res "WRITE-FAILED") True)
     (test (contains-text $res "protected core skill") True)))
!(test (contains-text (custom-skill-write "broken-skill" "skill.metta" "(skill broken-run \"Run\" ()") "WRITE-FAILED") True)
!(test (contains-text (custom-skill-write "broken-skill" skill.metta "(skill broken-run \"Run\" ()") "WRITE-FAILED") True)
!(test (contains-text (custom-skill-write "broken-skill" "skill.metta" "(skill broken-run \"Run\" ()))") "WRITE-FAILED") True)
!(let $res (custom-skill-write "broken-skill" "skill.metta" "(skill broken-add \"Add entry\" ($amount $note))\n(= (broken-add $amount $note) $amount)\n")
   (progn
     (test (contains-text $res "WRITE-FAILED") True)
     (test (contains-text $res "without $") True)))
!(test (contains-text (custom-skill-write "broken-skill" "skill.metta" "(skill $bad \"Bad name\" ())") "WRITE-FAILED") True)
!(test (contains-text (custom-skill-write "broken-skill" "skill.metta" "(skill broken-desc not-a-string ())") "WRITE-FAILED") True)
!(test (exists-directory (joinPath ((pluginWorkflowCustomSkillsDir) "broken-skill"))) False)

;; Create a custom skill without skill.metta and verify loading succeeds (optional skill.metta).
!(test (contains-text
         (custom-skill-write "plain-notes" "SKILL.md" "---\nname: plain-notes\ndescription: Plain instructions only.\n---\nPlain body\n")
         "WRITE-VERIFIED")
       True)
!(test (custom-skill-list) (plain-notes))
!(test (contains-text (custom-skill-read "plain-notes" "SKILL.md") "Plain body") True)
!(test (let $res (collapse (custom-skill-read "plain-notes" "description.txt"))
         (= (cons (cons Error (cons $_ $_)) ()) $res))
       True)

;; Create a custom skill with skill.metta using universal (workflow-skill-dir ...)
;; and a function using $ variables inside its implementation (matching SKILL.md template).
!(test (contains-text
         (custom-skill-write "note-keeper" "skill.metta"
           "(skill note-keeper-dir \"Get working directory of the skill\" ())\n(skill note-keeper-add \"Append a note\" (entry note))\n(= (note-keeper-dir) (workflow-skill-dir \"note-keeper\"))\n(= (note-keeper-add $entry $note)\n   (let* (($path (joinPath ((note-keeper-dir) \"log.txt\")))\n          ($line (strings-concat ($entry \" | \" $note))))\n     (if (exists-file $path)\n       (append-file $path $line)\n       (write-file $path $line))))\n")
         "WRITE-VERIFIED")
       True)
!(test (contains-text
         (custom-skill-write "note-keeper" "SKILL.md"
           "---\nname: note-keeper\ndescription: Keep notes in a working directory.\n---\nUse note-keeper-dir\n")
         "WRITE-VERIFIED")
       True)
!(workflow-refresh-list)
!(collapse (workflow-unload-skills))

;; Load and unload the skill without skill.metta.
!(collapse (workflow-load-skills plain-notes))
!(test (get-state &workflow_active_name) plain-notes)
!(test (contains-text (active-workflow-text) "Plain body") True)
!(collapse (workflow-unload-skills))

;; Load the skill with skill.metta, verify its working directory and custom function work.
!(collapse (workflow-load-skills note-keeper))
!(let $dirs (collapse (note-keeper-dir))
   (if (== $dirs ())
     (test $dirs ("expected non-empty workflow skill dir"))
     (let $dir (car-atom $dirs)
       (progn
         (test (exists-directory $dir) True)
         (test (contains-text $dir "note-keeper") True)
         (test (contains-text (note-keeper-add 250 "morning") "WRITE-VERIFIED") True)
         (test (contains-text (note-keeper-add 300 "noon") "APPEND-VERIFIED") True)
         (test (read-file (joinPath ($dir "log.txt"))) "250 | morning\n300 | noon\n")))))
!(collapse (workflow-unload-skills))

;; Delete created custom skills through custom-skill-management.
!(collapse (workflow-load-skills custom-skill-management))
!(test (contains-text (custom-skill-delete "plain-notes") "DELETE-VERIFIED") True)
!(test (contains-text (custom-skill-delete "note-keeper") "DELETE-VERIFIED") True)
!(test (custom-skill-list) ())
!(collapse (workflow-unload-skills))

;; A manually placed custom override for a protected core skill is ignored by
;; catalog discovery and workflow loading, and can still be deleted.
!(make-dirs (joinPath ((pluginWorkflowCustomSkillsDir) "custom-skill-management")))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "custom-skill-management" "SKILL.md"))
   "---\nname: custom-skill-management\ndescription: Hijacked manager\n---\nHijacked body\n"))
!(workflow-refresh-list)
!(test (contains-text (workflows-available-text) "<skill><name>custom-skill-management</name><description>Create, edit and delete custom skills") True)
!(test (contains-text (workflows-available-text) "Hijacked manager") False)
!(collapse (workflow-load-skills custom-skill-management))
!(test (contains-text (active-workflow-text) "Custom Skill Management (Omega)") True)
!(test (contains-text (active-workflow-text) "Hijacked body") False)
!(test (contains-text (custom-skill-delete "custom-skill-management") "DELETE-VERIFIED") True)
!(test (custom-skill-list) ())
!(collapse (workflow-unload-skills))

;; A skill with a malformed skill.metta returns an Error on load and
;; leaves no active workflow or prompt extension.
!(make-dirs (joinPath ((pluginWorkflowCustomSkillsDir) "broken-import")))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "broken-import" "SKILL.md"))
   "---\nname: broken-import\ndescription: Skill with broken skill.metta\n---\nBroken body\n"))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "broken-import" "skill.metta"))
   "(skill broken-import-run \"Broken\" ()\n"))
!(workflow-refresh-list)
!(test (let $res (collapse (workflow-load-skills broken-import))
         (if (= (cons (cons Error (cons $_ ($msg))) ()) $res)
           (contains-text $msg "failed to import skill.metta")
           False))
       True)
!(test (get-state &workflow_active_name) "")
!(test (collapse (active-workflow-text)) ())

;; A manually placed skill.metta with $ variables in (skill ...) fails cleanly
;; on load and does not poison subsequent loads of other skills with skill.metta.
!(make-dirs (joinPath ((pluginWorkflowCustomSkillsDir) "bad-decl")))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "bad-decl" "SKILL.md"))
   "---\nname: bad-decl\ndescription: Skill with $ in skill declaration\n---\nBad decl body\n"))
!(py-call (fileio.write_file
   (joinPath ((pluginWorkflowCustomSkillsDir) "bad-decl" "skill.metta"))
   "(skill bad-decl-ok \"Valid first skill\" ())\n(skill bad-decl-add \"Add entry\" ($amount $note))\n(= (bad-decl-ok) \"ok\")\n(= (bad-decl-add $amount $note) $amount)\n"))
!(workflow-refresh-list)
!(test (let $res (collapse (workflow-load-skills bad-decl))
         (if (= (cons (cons Error (cons $_ ($msg))) ()) $res)
           (and (contains-text $msg "failed to import skill.metta")
                (contains-text $msg "without $"))
           False))
       True)
!(test (get-state &workflow_active_name) "")
!(test (collapse (active-workflow-text)) ())
!(test (collapse (match &self (dynamic-skill bad-decl-ok $_) bad-decl-ok)) ())
!(test (collapse (match &workflow_skills $atom $atom)) ())
;; Even if a poisoned atom somehow lingered in &workflow_skills, loading another
;; workflow with skill.metta clears it and succeeds.
!(add-atom &workflow_skills (skill poisoned-skill "Poisoned" ($x)))
!(collapse (workflow-load-skills custom-skill-management))
!(test (get-state &workflow_active_name) custom-skill-management)
!(test (contains-text (active-workflow-text) "Custom Skill Management (Omega)") True)
!(collapse (workflow-unload-skills))

!(py-call (.cleanup (get-state &test-workspace)))
