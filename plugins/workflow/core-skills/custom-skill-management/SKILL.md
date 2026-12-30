---
name: custom-skill-management
description: Create, edit and delete custom skills (workflows). Custom skills
  are stored in the custom skills directory and survive Omega updates and
  container recreation.
---

Next are instructions and MeTTa functions that should be performed step by step

# Custom Skill Management (Omega)
## Skill types

- Core skills are shipped with Omega and are read-only. Never create, change
  or delete them.
- Custom skills are managed by the user. Only custom skills can be created,
  edited or deleted with this workflow.
- A custom skill with the same name as a core skill overrides the core one,
  except protected core skills (listed by `(protected-core-skills)`), which
  cannot be overridden, edited or deleted.
## Workflow skills
- `(custom-skill-list)` - names of existing custom skills
- `(protected-core-skills)` - names of protected core skills that cannot be
  overridden
- `(custom-skill-read skill_name file_name)` - read a file of a custom skill
- `(custom-skill-write skill_name file_name content)` - create or overwrite a
  file of a custom skill, the skill directory is created automatically
- `(custom-skill-delete skill_name)` - delete a custom skill definition
  (`SKILL.md`, `skill.metta`); saved working files in the skill's working
  directory are kept

`file_name` is `SKILL.md` or `skill.metta`.
Manage skill files only with the skills above, never with `write-file`,
`delete-file` or `shell`.

## Skill files
- `SKILL.md` (required) - YAML frontmatter (`name` and `description`) plus
  skill instructions, up to 500 lines total; see the template below
- `skill.metta` (optional) - MeTTa functions the skill adds, only if the skill
  really needs its own functions or stores files

## Working files
- Files are only for data which must survive the skill completion: results,
  notes, history. Progress of a running skill (current step, score, collected
  answers) is tracked with `pin`, not in files.
- A skill which stores files keeps them only in its own working directory in
  the workflow space. Never anywhere else: not in the memory directory root,
  not in `/tmp`, not in paths taken from `get-io-policy`.
- Such skill MUST have `skill.metta` with the `<skill-name>-dir` skill, see
  the template below. `SKILL.md` gets the path by calling `(<skill-name>-dir)`
  and never contains hardcoded paths.
- `append-file` fails when the file doesn't exist yet, create the file with
  `write-file` first.

## Skill name rules
- 1-64 characters: lowercase letters `a-z`, digits `0-9` and hyphens `-` only
- does not start or end with a hyphen, has no two hyphens in a row
- the name is the same in the skill directory and in the `name` field of `SKILL.md`
IMPORTANT!!!: never call the workflow skills with a name which breaks these
rules. If the user asks for such a name, propose a valid one instead.

## Step 1 - Determine the operation
- Call `(custom-skill-list)` and `(protected-core-skills)`
- Determine what the user wants: create, edit or delete a custom skill. If it
  is not clear, ask the user.
- Follow the section of the operation below, then the Finish section.

## Create
### Step C1 - Gather requirements
- Find out what the skill does, when it should be used, its steps, whether it
  needs its own MeTTa functions and which files it produces. A skill which
  produces files needs `skill.metta` with `<skill-name>-dir`, see the Working
  files section.
- Ask only what is not clear yet, batch all questions into one message.

### Step C2 - Choose the name and check collisions
- Choose the name following the name rules.
- If the name is in `(protected-core-skills)`: it is a protected core skill and
  cannot be overridden. Ask the user to choose another name.
- If the name is in `(custom-skill-list)`: such custom skill exists. Ask the
  user whether to replace it (then follow the Edit section) or to choose
  another name.
- If the name is in the list of available workflows but not in
  `(custom-skill-list)`: it is a core skill. Warn the user that the new custom
  skill will override the core one and ask for confirmation.

### Step C3 - Agree the skill with the user
- Send a short description of the skill: name, when it is used, its steps and
  the functions it adds (names and purpose only, no code). If the skill stores
  files, tell that they are kept in the skill working directory.
- **WAIT. Do NOT write files until the user approves.** If the user requests
  changes, revise the description and send it again.

### Step C4 - Write files
- Compose the files using the templates below.
- Write `skill.metta` first if needed, then `SKILL.md` last:
  `(custom-skill-write <skill-name>_in_quotes "SKILL.md" "content")`
- Every call must return `WRITE-VERIFIED`. If `SKILL.md` (frontmatter, `name`,
  `description` length or 500-line limit) or `skill.metta` (MeTTa syntax or
  `(skill ...)` declaration) fails validation, fix it and write again. On other
  failures report them to the user and go to Finish.

## Edit
### Step E1 - Choose the skill
- The skill must be in `(custom-skill-list)` and not in
  `(protected-core-skills)`. Core skills and protected core skills can't be
  edited: tell the user and go to Finish.
- If an existing custom skill's name breaks the skill name rules (for example
  uppercase letters or underscores), it cannot be overwritten in place. Read it
  if needed, offer to recreate it under a valid name with the requested changes,
  and delete the old one after the user confirms.

### Step E2 - Read the skill
- Read the existing files:
  `(custom-skill-read <skill-name>_in_quotes "SKILL.md")`,
  and `(custom-skill-read <skill-name>_in_quotes "skill.metta")`.
  `skill.metta` may be absent.

### Step E3 - Agree the changes with the user
- Find out what to change if it is not clear yet.
- Send a short description of the changes: what is changed, added or removed
  and why. No code, no full file contents.
- **WAIT. Do NOT write files until the user approves.**

### Step E4 - Write changed files
- Re-read every file you are going to change with `(custom-skill-read ...)`
  right after the user's approval, before writing — so do not rewrite from
  memory.
- Apply the agreed changes to the freshly read content and write every changed
  file in full, not only the changed part:
  `(custom-skill-write <skill-name>_in_quotes "SKILL.md" "full new content")`
- Every call must return `WRITE-VERIFIED`. If `SKILL.md` (frontmatter, `name`,
  `description` length or 500-line limit) or `skill.metta` (MeTTa syntax or
  `(skill ...)` declaration) fails validation, fix it and write again. On other
  failures report them to the user and go to Finish.

## Delete
### Step D1 - Choose the skill
- The skill must be in `(custom-skill-list)`. Core skills can't be deleted:
  tell the user and go to Finish.

### Step D2 - Confirm with the user
- Ask the user to confirm deleting the custom skill definition (`SKILL.md` and
  `skill.metta`), and note that any saved working files in the skill's working
  directory will be kept. If the skill overrides a core skill, tell that the
  core skill becomes active again.
- **WAIT. Do NOT delete until the user confirms.**

### Step D3 - Delete
- `(custom-skill-delete <skill-name>_in_quotes)`
- The call must return `DELETE-VERIFIED`. On failure report it to the user.

## Finish
- If any skill was written or deleted, call `(workflow-refresh-list)`. It is
  MANDATORY, otherwise the changes are not available until restart.
- Send the user a short report: what was done and with which skill. For a
  created or edited skill tell when it is used, or that the user can ask to
  load it by name.
- Call `(workflow-unload-skills)`

## Templates
### SKILL.md
```
---
name: <skill-name>
description: <what the skill does and when to use it, up to 1024 characters>
---
Next are instructions and MeTTa functions that should be performed step by step
# <Skill Title> (Omega)
## Step 1 - <step name>
- <concrete actions and skill calls>
## Step N - Complete
- Call `(workflow-unload-skills)`
```
- The YAML frontmatter between `---` lines is required: `name` must match the
  skill directory name, and `description` (up to 1024 characters) is what Omega
  sees in `<available_skills>` to decide when to load the skill.
- Keep `SKILL.md` at or below 500 lines.
- Steps are concrete, skills and functions are referenced by exact names.
- The workflow stays loaded across loop iterations and user messages until it
  is unloaded. A step which needs the user's reply ends with
  `**WAIT for the user's reply. Do NOT unload the workflow.**`
- `(workflow-unload-skills)` is called only once, in the last step, when
  the whole task is complete or the user cancels it.

### skill.metta
```metta
; Declare skills: parameter names in (skill ...) are plain symbols WITHOUT $.
(skill <skill-name>-dir "Get working directory of the skill" ())
(skill <skill-name>-add "Append an entry to the skill log" (entry note))

; Implement skills: use $ variables here.
(= (<skill-name>-dir)
   (workflow-skill-dir "<skill-name>"))

(= (<skill-name>-add $entry $note)
   (let* (($path (joinPath ((<skill-name>-dir) "log.txt")))
          ($line (strings-concat ((get_time_as_string) " | " $entry " | " $note))))
     (if (exists-file $path)
       (append-file $path $line)
       (write-file $path $line))))
```
- Every function used as a skill is declared with `(skill name "description" (arg1 arg2))`
  and implemented with `(= (name $arg1 $arg2) ...)`.
- **IMPORTANT**: in `(skill ...)`, the skill name and parameter names MUST be
  plain symbols **without `$`** (e.g. `(entry note)`, or `()` for no arguments).
  Use `$` variables only inside `(= ...)`.
- Function names start with `<skill-name>-` to avoid collisions with other
  skills.
- A skill which stores files MUST include `<skill-name>-dir` using
  `(workflow-skill-dir "<skill-name>")` and build all paths with `joinPath`.
- **Use ONLY real Omega MeTTa functions** (plus helpers you define in the same
  `skill.metta`). Calling an undefined name silently returns it unevaluated
  without an error — never invent names like `writeFile`, `appendFile`,
  `concatStr`, `concat`, or `format`.
  - Files and paths: `(workflow-skill-dir "<skill-name>")`,
    `(joinPath ($dir "file.txt"))`, `(exists-file $path)`,
    `(exists-directory $path)`, `(make-dirs $path)`,
    `(read-file $path)` (check `exists-file` first),
    `(write-file $path $text)`,
    `(append-file $path $text)` (check `exists-file` first; create with `write-file`; adds a newline automatically),
    `(delete-file $path)`
  - Strings, time and actions: `(strings-concat ($a $b $c))`,
    `(string_concat $a $b)`, `(join $sep ($a $b))`,
    `(string-replace $str $old $new)`, `(string_length $str)`,
    `(get_time_as_string)`, `(send $text)`, `(workflow-unload-skills)`
  - Control and logic: `(progn $e1 $e2 ...)`, `(let $x $val $body)`,
    `(let* (($x $v1) ($y $v2)) $body)`, `(if $cond $then $else)`,
    `(== $a $b)`, `(!= $a $b)`, `(not $b)`,
    `(and $a $b)`, `(or $a $b)` (`and`/`or` take strictly 2 arguments)
