# Tutorial 06 — Writing a Custom Skill

**Goal:** add a new skill the agent can load through the workflow plugin, end-to-end.

## Prerequisites

- A local clone of Omega (so you can edit files under `plugins/workflow/instructions`).
- Familiarity with running the agent — see [Usage](/README.md#usage).
- The workflow plugin enabled (it is on in the stock configs).

This tutorial is about **skills** (instruction packages). For MeTTa **tools** registered with `add-skill`, see [tutorial-03-writing-a-custom-tool.md](./tutorial-03-writing-a-custom-tool.md).

## The anatomy of a skill

A skill is a directory the workflow plugin can list and load. Minimum layout:

```
plugins/workflow/instructions/my-skill/
└── SKILL.md          # Agent Skills frontmatter + instructions
```

Optional:

```
└── skill.metta       # tools registered only while this skill is loaded
```

- **`SKILL.md`** (required) — YAML frontmatter plus Markdown body in the [Agent Skills](https://agentskills.io/specification) format. The frontmatter must include `description` (what the skill does and when to use it). Prefer also setting `name` to the directory name (lowercase letters, digits, hyphens). The workflow plugin lists skills by **directory name** and shows each entry’s frontmatter `description`. When loaded, the whole `SKILL.md` becomes the active instructions. Keep the file under 500 lines and `description` under 1024 characters, or the skill is neither listed nor loaded.
- **`skill.metta`** (optional) — declares tools with `(skill NAME "description" (args…))` and defines them with `(= (NAME …) …)`. Despite the atom name, each entry registers a **tool** the same way `add-skill` does. Those tools exist only while the skill is loaded; `workflow-unload-instructions` removes them.

Skills live under `plugins/workflow/instructions` by default, or under the directory set by `pluginWorkflowInstructionsDir`. The workflow plugin exposes three tools:

| Tool | Role |
|------|------|
| `workflow-refresh-list` | Rescan the instructions directory |
| `workflow-load-instructions` | Load a skill by id, set active instructions, run `skill.metta` if present |
| `workflow-unload-instructions` | Clear active instructions and drop that skill’s tools |

Built-in examples: [research-workflow](/plugins/workflow/instructions/research-workflow) and [test-workflow](/plugins/workflow/instructions/test-workflow) (both ship `SKILL.md`; `test-workflow` also has `skill.metta`). See also [plugins/workflow/README.md](/plugins/workflow/README.md).

## Example: a `polite-clarify` skill

We'll add `polite-clarify`, which makes the agent ask one clarifying question before answering, then unload.

### Step 1 — Create the directory

```bash
mkdir -p plugins/workflow/instructions/polite-clarify
```

If you use a custom instructions root, create the same folder under that path instead.

### Step 2 — Write `SKILL.md`

```markdown
---
name: polite-clarify
description: Ask one clarifying question before answering. Use when the
  request is ambiguous or the user wants a careful reply.
---

# Polite clarify

## Rules

1. Do **not** answer the user's request yet.
2. Send **exactly one** short clarifying question (one sentence).
3. After the user replies, answer normally in plain language.
4. When finished, call `(workflow-unload-instructions)`.

## Do not

- Do not invent tools for this skill.
- Do not keep this skill loaded after the answer is done.
```

If a `description` value contains an unquoted `: ` (for example `Use when: ...`), quote the whole string or the frontmatter may fail to parse and the skill will be skipped.

### Step 3 — Refresh the list

Restart the agent, or ask it to rescan:

```
Please call (workflow-refresh-list) and list the workflows you see.
```

`polite-clarify` should appear with text from the frontmatter `description` (wording may be shortened when the agent replies in chat).

### Step 4 — Load and try it

Ask something that matches the description:

```
Please load polite-clarify with (workflow-load-instructions "polite-clarify"). I need a careful answer: what should I prioritize today?
```

The agent loads the skill, asks one clarifying question, waits for your reply, then answers. The skill body tells it to call `workflow-unload-instructions` when finished; if it leaves the skill loaded, ask it to unload.

To switch skills, unload first, then load the other id. While a skill is active, `workflow-load-instructions` rejects a second load with an active-workflow error. Unload also drops that skill’s tools from `skill.metta`, if any.

## Optional: tools for this skill only

When the skill needs dedicated tools that should not stay registered globally, add `skill.metta` next to `SKILL.md`.

### Step 1 — Add `skill.metta`

```metta
(skill clarify-ask "Send one clarifying question to the user" (question))

(= (clarify-ask $question)
   (send $question))
```

### Step 2 — Point the instructions at the tool

Update the body of `SKILL.md` so the agent must use it (keep the same frontmatter):

```markdown
## Step 1

- Call `clarify-ask` with a single clarifying question string.
- Wait for the user.
```

### Step 3 — Reload

Unload if the skill is still active, refresh if you only changed files on disk, then load again. While loaded, the LLM sees `clarify-ask` in the tool list. After `workflow-unload-instructions`, that tool is gone.

The same pattern ships as `test-skill` in [test-workflow](/plugins/workflow/instructions/test-workflow/skill.metta).

## Conventions

- The skill id is the directory name; keep frontmatter `name` equal to that directory when you set it.
- Frontmatter `description` is required for listing and load — say what the skill does and when to use it.
- Prefer wrapping existing primitives (`send`, `shell`, …) in `skill.metta` unless you need new Python.
- Put long reference material in sibling files under the skill directory and link them with relative paths from `SKILL.md`; keep the main body focused.
- Do not confuse skill packages with the `add-skill` / `(skill …)` registration helpers — those register **tools**.

## Common pitfalls

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Skill missing from the workflow list | No frontmatter, invalid YAML, or missing `description` | Fix `SKILL.md` frontmatter; `description` is required |
| Skill skipped after you add it | Unquoted `: ` inside `description` (e.g. `Use when: …`), or `description` / file over the size limits | Quote the description string; keep `description` ≤1024 characters and `SKILL.md` ≤500 lines; move long detail to sibling files |
| `workflow-load-instructions` fails or does nothing useful | Skill not in the list, or another workflow is already active | Call `workflow-refresh-list` (or restart); unload the active skill before loading another |
| New or edited skill not visible | Files changed on disk, but the agent still has the old list | `workflow-refresh-list`, or restart the agent |
| Skill-only tool missing or “unknown” | Skill not loaded, or already unloaded | Load the skill first; tools from `skill.metta` exist only while that skill is active |
| Confused by `(skill …)` / `add-skill` | Those helpers register a **tool**, not a skill package | Use a skill directory + `SKILL.md` for instructions; see [tutorial-03](./tutorial-03-writing-a-custom-tool.md) for tools |

Check the agent log for workflow-plugin messages when a skill is skipped — the log names the file and the reason.

## Verification

After refresh or restart:

- The agent’s workflow list includes `polite-clarify` (text from frontmatter `description`).

After `(workflow-load-instructions "polite-clarify")` and a matching user request:

- The first reply is one clarifying question, not a full answer.
- After you reply, the agent answers in plain language and should unload (ask it to if it does not).

If you added `skill.metta`:

- A `REQUEST:` line while the skill is loaded lists `clarify-ask` among the tools.
- A successful turn shows a tool call to `clarify-ask` and a `COMMAND_RETURN:` for that call (same log shape as in [tutorial-03](./tutorial-03-writing-a-custom-tool.md#verification)).
- After unload, `clarify-ask` no longer appears in the tool list for later requests.

## Next steps

- [plugins/workflow/README.md](/plugins/workflow/README.md) — skill file layout and load semantics.
- [reference-internals-extension-points.md](./reference-internals-extension-points.md) — “Add a skill” and other hooks.
- [tutorial-03-writing-a-custom-tool.md](./tutorial-03-writing-a-custom-tool.md) — global / plugin MeTTa tools.
- [Agent Skills specification](https://agentskills.io/specification) — frontmatter and packaging rules.
