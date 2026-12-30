!(import! &self (library lib_spaces))

(= (pluginWorkflowCoreSkillsDir) (empty))
(= (pluginWorkflowCustomSkillsDir) (empty))
(= (pluginWorkflowMemoryDir) (empty))

(= (loadOmegaPlugin)
   (progn
     (change-state! &workflow_active_name "")
     (configure pluginWorkflowCoreSkillsDir (joinPath ((projectRootDirectory) "plugins" "workflow" "core-skills")))
     (if (not (exists-directory (pluginWorkflowCoreSkillsDir)))
       (Error (_loadOmegaPlugin) (strings-concat ("Core skills directory: " (pluginWorkflowCoreSkillsDir) " doesn't exist")))
       (progn
         (configure pluginWorkflowCustomSkillsDir (joinPath ((memoryDirectory) "workflow" "custom-skills")))
         (if (not (py-call (fileio.prepare_custom_skills_directory (memoryDirectory) (pluginWorkflowCustomSkillsDir))))
           (log ERROR "workflow-plugin" (strings-concat ("Could not create custom skills directory: " (pluginWorkflowCustomSkillsDir) ", only core skills are available")))
           ())
         (configure pluginWorkflowMemoryDir (joinPath ((memoryDirectory) "workflow" "space")))
         (log INFO "workflow-plugin" (strings-concat ("Creating working directory: " (pluginWorkflowMemoryDir))))
         (if (py-call (fileio.prepare_workflow_directory (memoryDirectory) (pluginWorkflowMemoryDir)))
           (progn
             (log INFO "workflow-plugin" "Adding plugin's skills")
             (add-skill workflow-load-skills "Load existing workflow skills into the active context" (workflow_name))
             (add-skill workflow-unload-skills "Unload active workflow from the active context" ())
             (add-skill workflow-refresh-list "Re-read available workflows from disk; use when a workflow was added or is missing from the list" ())
             (workflow-refresh-list)
             ())
           (Error (_loadOmegaPlugin) "Workflow working directory is unavailable. Set pluginWorkflowMemoryDir to a directory beneath memoryDirectory without symbolic links."))))))

;; ============ WORKFLOW LOADER ============

(= (get-existing-dir $dir)
   (if (exists-directory $dir)
     $dir
     (empty)))

(= (valid-file-or-folder-name $name)
   (py-call (fileio.validate_file_or_folder_name $name)))

(= (file-or-folder-name-error $kind)
   (strings-concat ("ERROR: invalid " $kind
                    ". Use 1 to 128 characters, start with an ASCII letter or digit, "
                    "and use only a-z, A-Z, 0-9, _, -, and . without consecutive dots (..).")))

(= (core-skills-dir) (get-existing-dir (pluginWorkflowCoreSkillsDir)))

(= (workflow-memory-root)
   (if (empty-to-bool (translatePredicate (current_predicate (Predicate (quote (/ memoryDirectory 1))))))
     (let $roots (collapse (memoryDirectory))
       (if (not (== $roots ()))
         (car-atom $roots)
         ""))
     ""))

(= (valid-custom-skills-dir)
   (py-call (fileio.custom_skills_directory_safe (workflow-memory-root) (pluginWorkflowCustomSkillsDir))))

;; Returns the symlink-safe working directory for a workflow skill beneath
;; pluginWorkflowMemoryDir, creating it on demand, or empty when unavailable.
(= (workflow-skill-dir $name)
   (let $path (string_concat "" (py-call (fileio.prepare_workflow_skill_directory (workflow-memory-root) (pluginWorkflowMemoryDir) $name)))
     (if (== $path "") (empty) $path)))

;; The configured root is trusted. Only direct directories and plain workflow
;; files beneath it are eligible for discovery and loading.
(= (workflow-symlink $path)
   (empty-to-bool (translatePredicate (read_link $path $_link $_target))))

;; Directory entries are strings. MeTTa callers can also pass an unquoted name.
(= (listed-workflow $base $name)
   (let $entry (if (== (get-metatype $name) Symbol) (swrite $name) $name)
     (if (and (exists-directory $base) (is-alpha-member $entry (directory-dirs $base)))
       (not (or (workflow-symlink (joinPath ($base $entry "SKILL.md")))
                (workflow-symlink (joinPath ($base $entry "skill.metta")))))
       False)))

(= (valid-workflow-in $base $name)
   (and (listed-workflow $base $name)
        (== (string_length (workflow-load-problem (joinPath ($base $name)))) 0)))

;; Custom skill overrides core skill with the same name.
;; If a custom override is invalid and a valid core skill exists, log an error
;; and fall back to the core skill; otherwise keep the custom skill.
;; Return a boolean rather than $custom/$core directly so PeTTa does not alias
;; $core to the clause output variable before branching.
(= (use-custom-workflow $custom $core $name $entry $custom-skill)
   (if (and (valid-custom-skills-dir)
            (or (exists-directory $custom-skill) (workflow-symlink $custom-skill)))
     (if (py-call (fileio.is_protected_core_skill $entry))
       (progn
         (log WARNING "workflow-plugin"
              (strings-concat ("Custom skill '" $entry "' is a protected core skill and cannot be overridden; using core skill in " $core)))
         False)
       (if (not (listed-workflow $core $name))
         True
         (if (valid-workflow-in $custom $name)
           True
           (if (valid-workflow-in $core $name)
             (progn
               (log ERROR "workflow-plugin"
                    (strings-concat ("Custom skill '" $entry "' is invalid; falling back to core skill in " $core)))
               False)
             True))))
     False))

(= (workflow-dir $name)
   (let* (($custom (pluginWorkflowCustomSkillsDir))
          ($core (core-skills-dir))
          ($entry (if (== (get-metatype $name) Symbol) (swrite $name) $name))
          ($custom-skill (joinPath ($custom $entry))))
     (if (use-custom-workflow $custom $core $name $entry $custom-skill)
       (pluginWorkflowCustomSkillsDir)
       (core-skills-dir))))

(= (workflow-load-skills $name)
   (let $active (get-state &workflow_active_name)
     (if (== $active "")
       (if (not (valid-file-or-folder-name $name))
         (Error (quote (workflow-load-skills $name)) (file-or-folder-name-error "workflow name"))
         (let $base (workflow-dir $name)
           (if (not (listed-workflow $base $name))
             (Error (quote (workflow-load-skills $name)) "ERROR: invalid workflow name")
             (let $path (joinPath ($base $name "SKILL.md"))
               (if (not (exists-file $path))
                 (Error (quote (workflow-load-skills $name)) (strings-concat ("ERROR: skill file not found: " $path ". Try to call workflow-refresh-list")))
                 (let $problem (workflow-load-problem (joinPath ($base $name)))
                   (if (> (string_length $problem) 0)
                     (Error (quote (workflow-load-skills $name)) (strings-concat ("ERROR: cannot load workflow " $name ": " $problem)))
                     (let $content (read-file $path)
                       (progn
                         (log INFO "workflow-plugin" (strings-concat ("Loading workflow skills for: " $name)))
                         (let $loaded (add-workflow-skills $base $name)
                           (case $loaded
                             (((Error $cmd $msg) (Error $cmd $msg))
                              ($_ (progn
                                    (add-prompt-extension workflow_active_skills (active-skills $content))
                                    (change-state! &workflow_active_name $name)
                                    (send (strings-concat ("Loaded workflow: " $name
                                                           ". Instructions active in context until completion.")))))))))))))))))
       (Error (quote (workflow-load-skills $name)) (strings-concat ("ERROR: There is an active workflow: " $active ". Unload it before loading new one"))))))

(= (workflow-unload-skills)
   (let $name (get-state &workflow_active_name)
     (if (== $name "")
       (Error (quote (workflow-unload-skills)) "No active workflow is loaded")
       (progn
          (remove-prompt-extension workflow_active_skills)
          (unload-workflow-skills)
          (change-state! &workflow_active_name "")
          (send (strings-concat ("Unloaded workflow: " $name)))
          ))))

(= (active-skills $content)
   (strings-concat (" ACTIVE_WORKFLOW_SKILLS: " $content
            " FOLLOW THESE INSTRUCTIONS UNTIL THE WORKFLOW IS COMPLETE"
            " AND YOU CALL (workflow-unload-skills) OR THE WORKFLOW CALLS ITS COMPLETION FUNCTION."
            " EXECUTE ONLY COMMANDS YOU DEEM SAFE; OTHERWISE SKIP OR ASK THE USER.")))

; to load skills descriptions which are defined only for current workflow,
; skill.metta is optional so import it only when it exists
(= (add-workflow-skills $base $name)
   (let* (($path (joinPath ($base $name "skill")))
          ($file (joinPath ($base $name "skill.metta"))))
     (if (exists-file $file)
       (let $err (validate_metta_syntax (read-file $file))
         (if (> (string_length $err) 0)
           (progn
             (log ERROR "workflow-plugin" (strings-concat ("Invalid skill.metta for workflow: " $name ": " $err)))
             (Error (quote (workflow-load-skills $name))
                    (strings-concat ("ERROR: failed to import skill.metta for workflow " $name ": " $err))))
           (progn
             (remove-all-atoms &workflow_skills)
             (if (== () (collapse (import! &workflow_skills $path)))
               (progn
                 (remove-all-atoms &workflow_skills)
                 (log ERROR "workflow-plugin" (strings-concat ("Failed to import skill.metta for workflow: " $name)))
                 (Error (quote (workflow-load-skills $name))
                        (strings-concat ("ERROR: failed to import skill.metta for workflow " $name))))
               (let $reg (catch (collapse (match &workflow_skills (skill $func $desc $args) (add-skill $func $desc $args))))
                 (case $reg
                   (((Error $_ $msg)
                     (let $errstr (swrite $msg)
                       (progn
                         (unload-workflow-skills)
                         (log ERROR "workflow-plugin" (strings-concat ("Failed to register skills for workflow: " $name ": " $errstr)))
                         (Error (quote (workflow-load-skills $name))
                                (strings-concat ("ERROR: failed to register skills for workflow " $name ": " $errstr))))))
                    ($_ (strings-concat ("Workflow MeTTa-skills loaded: " $name))))))))))
       (strings-concat ("Workflow has no MeTTa-skills: " $name)))))

; to unload skills descriptions
(= (unload-workflow-skills)
   (progn
     (collapse (match &workflow_skills (skill $func $desc $args) (catch (remove-skill $func))))
     (remove-all-atoms &workflow_skills)))

(= (workflow-change-active-skills $content)
   (progn
     (remove-prompt-extension workflow_active_skills)
     (add-prompt-extension workflow_active_skills $content)))

;;========================== Functions to list available workflows =======================
;; Returns the prompt text listing the workflows in $base, built from the
;; frontmatter of their SKILL.md files, or an empty string when there are none.
(= (workflow-catalog $base)
   (py-call (skill_catalog.catalog_prompt $base)))

(= (workflow-catalog $base $custom)
   (py-call (skill_catalog.catalog_prompt $base $custom)))

;; Returns why the workflow in $dir may not be loaded, or an empty string when
;; it may. The rules are the same as for the list of available workflows.
(= (workflow-load-problem $dir)
   (py-call (skill_catalog.load_problem $dir)))

;; re-reads available workflows into the prompt
(= (workflow-refresh-list)
   (let* (($custom (if (valid-custom-skills-dir) (pluginWorkflowCustomSkillsDir) ""))
          ($text (workflow-catalog (core-skills-dir) $custom)))
     (progn
       (remove-prompt-extension workflows-available)
       (if (== (string_length $text) 0)
         (progn
           (log WARNING "workflow-plugin" (strings-concat ("No workflows found in " (core-skills-dir) " or " (pluginWorkflowCustomSkillsDir))))
           True)
         (add-prompt-extension workflows-available $text)))))

;; Lists the names of the directories directly in $dir that may hold a
;; workflow: valid names only, and no symbolic links.
( = (directory-files $dir)
   (progn (translatePredicate (directory_files $dir $files))
          $files)
)

( = (directory-dirs $dir)
  (let $f (directory-files $dir)
       (filter-dirs  $f $dir)
   )
)

(= (filter-dirs () $dir) ())
(= (filter-dirs (cons $head $tail) $dir)
   (progn (translatePredicate (atom_string $head $first))
          (let* (
                 ($fullpath (joinPath ($dir $first)))
                 ($rest     (filter-dirs $tail $dir)))
            (if (not (valid-file-or-folder-name $first))
              $rest
              (if (and (exists-directory $fullpath) (not (workflow-symlink $fullpath)))
                (cons-atom $first $rest)
                $rest))
            )
          )
   )
