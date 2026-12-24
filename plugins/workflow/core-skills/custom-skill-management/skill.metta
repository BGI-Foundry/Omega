; Skills to manage custom skills kept in (pluginWorkflowCustomSkillsDir).
; Core skills in (pluginWorkflowCoreSkillsDir) are never touched.

(skill custom-skill-list "List names of custom skills" ())
(skill custom-skill-read "Read a file of a custom skill, file_name is SKILL.md or skill.metta" (skill_name file_name))
(skill custom-skill-write "Create or overwrite a file of a custom skill, file_name is SKILL.md or skill.metta" (skill_name file_name content))
(skill custom-skill-delete "Delete a custom skill with all its files" (skill_name))

;; Actual skills implementation

(= (custom-skill-list)
   (py-call (fileio.custom_skill_list (workflow-memory-root) (pluginWorkflowCustomSkillsDir))))

(= (custom-skill-read $name $file)
   (let $result (py-call (fileio.custom_skill_read (workflow-memory-root) (pluginWorkflowCustomSkillsDir) $name $file))
     (if (== (car-atom $result) ok)
       (string_concat "" (car-atom (cdr-atom $result)))
       (Error (quote (custom-skill-read $name $file)) (string_concat "" (car-atom (cdr-atom $result)))))))

(= (custom-skill-write $name $file $content)
   (string_concat "" (py-call (skill_catalog.write_custom_skill (workflow-memory-root) (pluginWorkflowCustomSkillsDir) $name $file $content))))

(= (custom-skill-delete $name)
   (string_concat "" (py-call (fileio.custom_skill_delete (workflow-memory-root) (pluginWorkflowCustomSkillsDir) $name))))
