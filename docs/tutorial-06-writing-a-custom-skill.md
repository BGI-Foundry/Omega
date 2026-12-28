# Tutorial 06 — Writing a Custom Skill

**Goal:** add a new skill the agent can load through the workflow plugin, end-to-end.

## Prerequisites

- A running Omega newer than v0.2.2, either the Docker container started by `scripts/omega` or a standalone run from a clone. Releases up to v0.2.2 have no custom skills directory.
- Familiarity with running the agent — see [Run Omega in Docker](/README.md#run-omega-in-docker) or, for a standalone run, [Usage](/README.md#usage).
- The workflow plugin enabled (it is on in the stock configs).

This tutorial is about **skills** (instruction packages). For MeTTa **tools** registered with `add-skill`, see [tutorial-03-writing-a-custom-tool.md](./tutorial-03-writing-a-custom-tool.md).

## The anatomy of a skill

A skill is a directory the workflow plugin can list and load. It needs two files:

```
<memoryDirectory>/workflow/custom-skills/my-skill/
├── SKILL.md          # Agent Skills frontmatter + instructions (exact filename)
└── skill.metta       # the tools of this skill, may be empty
```

- **`SKILL.md`** — YAML frontmatter plus a Markdown body in the [Agent Skills](https://agentskills.io/specification) format. The filename must be exactly `SKILL.md` (case-sensitive). The frontmatter must include `description` (what the skill does and when to use it). Preferably, also set `name` to the directory name. The workflow plugin lists skills by **directory name** and shows each entry’s frontmatter `description`. When loaded, the whole `SKILL.md` becomes the active instructions. Keep the file to at most 500 lines and `description` to at most 1024 characters, or the skill is neither listed nor loaded.
- **`skill.metta`** — declares the skill’s tools with `(skill NAME "description" (args…))` and defines them with `(= (NAME …) …)`. The agent is offered those tools only while the skill is loaded; unloading removes them from its tool list. The file must be there even for a skill that is only instructions. In that case, it may be empty or hold only comments. If it is missing, or MeTTa cannot parse it, `workflow-load-skills` puts `SKILL.md` into the prompt but never marks the skill as active, so `Loaded workflow: …` is not sent and `workflow-unload-skills` answers `No active workflow is loaded`.

Your own skills go in `pluginWorkflowCustomSkillsDir`, by default `<memoryDirectory>/workflow/custom-skills`. In the Docker container this is `/PeTTa/repos/Omega/memory/workflow/custom-skills`. The directory is created on start. The skills in it survive restarts and image updates and [move with the memory](./reference-memory-portability.md), while `scripts/omega clean` removes them together with the live memory. Core skills ship with Omega in `plugins/workflow/core-skills`. A custom skill with the same directory name as a core skill replaces it. If its `SKILL.md` is skipped, the core skill is used instead.

The workflow plugin exposes three tools:

| Tool | Role |
|------|------|
| `workflow-refresh-list` | Rescan the core and custom skills directories |
| `workflow-load-skills` | Load a skill by id, set active instructions, add the tools from `skill.metta` |
| `workflow-unload-skills` | Clear active instructions and drop that skill’s tools |

Built-in examples: [research-workflow](/plugins/workflow/core-skills/research-workflow) and [test-workflow](/plugins/workflow/core-skills/test-workflow) (both ship `SKILL.md` and a `skill.metta` with tools). See also [plugins/workflow/README.md](/plugins/workflow/README.md).

## Example: a `polite-clarify` skill

We'll add `polite-clarify`, which asks one clarifying question via a skill-local tool, then unloads.

### Step 1 — Create the directory

On your computer:

```bash
mkdir polite-clarify
```

The directory name is the skill id. Use lowercase letters, digits and hyphens, starting with a letter or a digit, as in `polite-clarify`. The plugin leaves a directory out of the list, without a log line, when its name:

- starts with anything other than an ASCII letter or digit (for example `_draft`, `-x`, `.hidden`);
- contains any character other than ASCII letters, digits, `_`, `-` and `.` (for example a space);
- contains `..`;
- is longer than 128 characters.

The directory itself must not be a symbolic link either.

### Step 2 — Write `SKILL.md` and `skill.metta`

`SKILL.md`:

```markdown
---
name: polite-clarify
description: Ask one clarifying question before answering. Use when the
  request is ambiguous or the user wants a careful reply.
---

# Polite clarify

## Step 1

- Call `clarify-ask` with a single clarifying question string.
- Wait for the user.

## Step 2

- After the user replies, answer normally in plain language.
- Call `(workflow-unload-skills)`.
```

`skill.metta` (same directory):

```metta
(skill clarify-ask "Send one clarifying question to the user" (question))

(= (clarify-ask $question)
   (send $question))
```

A one-line `description` that contains `: ` (for example `description: Use when: ...`) is quoted automatically. If a description spans several lines and contains `: `, wrap the whole value in double quotes, or the frontmatter fails to parse and the skill is skipped.

### Step 3 — Copy it to the agent

For the Docker container, run this from the folder that contains `polite-clarify`. On Windows, run it in WSL2, not in PowerShell or Git Bash.

```bash
tar -cf - polite-clarify | docker exec -i -u 65534:65534 omega \
  tar -xf - -C /PeTTa/repos/Omega/memory/workflow/custom-skills
```

`omega` is the container name set by `scripts/omega`. The agent runs as user `65534`, and the copied files belong to it, so it can read and edit them. Read the agent log with `docker logs omega` and restart the agent with `docker restart omega`.

For a standalone run, copy the folder from the same place. In the command below, `<PeTTa>` is your PeTTa folder. If you changed `memoryDirectory` or `pluginWorkflowCustomSkillsDir`, use your path.

```bash
cp -r polite-clarify <PeTTa>/repos/Omega/memory/workflow/custom-skills/
```

### Step 4 — Refresh the list

Restart the agent, or ask it to rescan:

```
Please call (workflow-refresh-list) and list the workflows you see.
```

`polite-clarify` should appear with the text from the frontmatter `description` (the wording may be shortened when the agent replies in chat).

### Step 5 — Load and try it

Ask something that matches the description:

```
Please load polite-clarify with (workflow-load-skills "polite-clarify"). I need a careful answer: what should I prioritize today?
```

A complete load sends `Loaded workflow: polite-clarify` (IRC / agent output) and registers `clarify-ask` in the tool list. The agent should ask one clarifying question (via that tool), wait for your reply, then answer and unload, which sends `Unloaded workflow: polite-clarify`. If it leaves the skill loaded, ask it to unload.

To switch skills, unload first, then load the other skill by its id. While a skill is active, `workflow-load-skills` rejects a second load with an active-workflow error.

## Adding more tools later

Edit `skill.metta` and the body of `SKILL.md`, copy the folder again (Step 3), then unload if active, refresh if needed, and load again. After unload, skill-local tools no longer appear in the tool list.
The same skill-local tool pattern ships as `test-skill` in [test-workflow](/plugins/workflow/core-skills/test-workflow/skill.metta).

## Conventions

- The skill id is the directory name; keep frontmatter `name` equal to that directory name when you set it.
- Frontmatter `description` is required for listing and load — say what the skill does and when to use it.
- Prefer wrapping existing primitives (`send`, `shell`, …) in `skill.metta` unless you need new Python code.
- Give the skill’s tools new names, such as `clarify-ask`. Do not reuse the name of a built-in tool (`send`, `shell`, `version`, …). Your definition does not replace the built-in one, loading the skill may not finish, and unloading it removes that name from the tool list until the agent restarts. If a skill got stuck this way, rename the tool and restart the agent.
- Keep long reference material in `SKILL.md` when you can. Relative Markdown links to sibling files are **not** resolved into the skill directory for the agent: the loaded prompt is only the text of `SKILL.md`. If you must point at another file, give an absolute path under the custom skills directory (for example `/PeTTa/repos/Omega/memory/workflow/custom-skills/polite-clarify/checklist.md` in the Docker container).
- Do not confuse skill packages with the `add-skill` / `(skill …)` registration helpers — those register **tools**.

## Common pitfalls

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Skill missing from the workflow list | No frontmatter, invalid YAML, or missing `description` | Fix `SKILL.md` frontmatter; `description` is required |
| Skill missing from the list with **no** skip log | Wrong filename (`skill.md` instead of `SKILL.md`), a directory name the plugin does not accept (see Step 1), or the directory is a symbolic link | Rename to exact `SKILL.md`; use a real directory with a lowercase, hyphenated name such as `polite-clarify` |
| Skill missing from the list, log says `is a symbolic link` | `SKILL.md` or `skill.metta` is a symbolic link | Replace the link with a regular file |
| Skill skipped after you add it | A multi-line `description` with an unquoted `: `, or a `description` or file that exceeds the size limits | Quote the description string; keep `description` ≤1024 characters and `SKILL.md` ≤500 lines; keep details in `SKILL.md` or in sibling files referenced by absolute path |
| Load returns success but no `Loaded workflow: …`; unload says nothing is loaded; the instructions stay in the prompt | Missing `skill.metta`, or a `skill.metta` that MeTTa cannot parse (for example unbalanced parentheses) | Add or fix `skill.metta` next to `SKILL.md` (an empty file is enough) and load the skill again; no restart needed |
| The same symptoms, but `skill.metta` is present and valid | A tool in `skill.metta` has the name of a built-in tool, for example `shell` | Rename the tool, copy the folder again and restart the agent |
| `workflow-load-skills` fails or does nothing useful | Wrong skill id, a skipped `SKILL.md` (see the rows above), or another workflow is already active | Check the id and the `skill_catalog` lines in the log; unload the active skill before loading another |
| New or edited skill not visible | Files changed on disk, but the agent still has the old list | `workflow-refresh-list`, or restart the agent |
| Skill-only tool missing or “unknown” | Skill not loaded, or already unloaded | Load the skill first; tools from `skill.metta` are offered only while that skill is active |
| Confused by `(skill …)` / `add-skill` | Those helpers register a **tool**, not a skill package | Use a skill directory + `SKILL.md` + `skill.metta`; see [tutorial-03](./tutorial-03-writing-a-custom-tool.md) for tools |

When a skill is skipped for catalog reasons (bad/missing frontmatter, size limits, linked files), the agent log line comes from the **`skill_catalog`** module and names the file and the reason — search for `skill_catalog`, not only `workflow-plugin`.

## Verification

After refresh or restart:

- The agent’s workflow list includes `polite-clarify` (text from frontmatter `description`).

After `(workflow-load-skills "polite-clarify")` and a matching user request:

- Output includes `Loaded workflow: polite-clarify`.
- A `REQUEST:` line while the skill is loaded lists `clarify-ask` among the tools.
- The first reply is one clarifying question (via `clarify-ask`), not a full answer.
- After you reply, the agent answers in plain language and unloads (ask it to if it does not); output includes `Unloaded workflow: polite-clarify`.
- After unload, later `REQUEST:` lines no longer list `clarify-ask` among the tools and no longer contain the skill’s instructions. The earlier `clarify-ask` call stays in the history inside those lines.

## Next steps

- [plugins/workflow/README.md](/plugins/workflow/README.md) — skill file layout and load semantics.
- [reference-internals-extension-points.md](./reference-internals-extension-points.md) — “Add a skill” and other hooks.
- [tutorial-03-writing-a-custom-tool.md](./tutorial-03-writing-a-custom-tool.md) — global / plugin MeTTa tools.
- [Agent Skills specification](https://agentskills.io/specification) — frontmatter and packaging rules.
