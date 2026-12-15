# Tutorial 06 — Writing a Custom Skill

**Goal:** add a new skill the agent can load through the workflow plugin, end-to-end.

## Prerequisites

- A local clone of Omega (so you can edit files under `plugins/workflow/instructions`).
- Familiarity with running the agent — see [Usage](/README.md#usage).
- The workflow plugin enabled (it is on in the stock configs).

This tutorial is about **skills** (instruction packages). For MeTTa **tools** registered with `add-skill`, see [tutorial-03-writing-a-custom-tool.md](./tutorial-03-writing-a-custom-tool.md).

## The anatomy of a skill

A skill is a directory the workflow plugin can list and load. Working layout:

```
plugins/workflow/instructions/my-skill/
├── SKILL.md          # Agent Skills frontmatter + instructions (exact filename)
└── skill.metta       # required for a complete load (see below)
```

- **`SKILL.md`** (required) — YAML frontmatter plus Markdown body in the [Agent Skills](https://agentskills.io/specification) format. The filename must be exactly `SKILL.md` (case-sensitive). The frontmatter must include `description` (what the skill does and when to use it). Prefer also setting `name` to the directory name (lowercase letters, digits, hyphens; no spaces). The workflow plugin lists skills by **directory name** and shows each entry’s frontmatter `description`. When loaded, the whole `SKILL.md` becomes the active instructions. Keep the file under 500 lines and `description` under 1024 characters, or the skill is neither listed nor loaded.
- **`skill.metta`** (required for load/unload to finish) — `workflow-load-instructions` always `import!`s `skill.metta`. If the file is missing, the call can still inject `SKILL.md` into the prompt but never marks the skill active, never sends `Loaded workflow: …`, and `workflow-unload-instructions` reports that nothing is loaded (instructions can stick until restart). Ship `skill.metta` even when you only need tools later: declare tools with `(skill NAME "description" (args…))` and define them with `(= (NAME …) …)`. Those tools exist only while the skill is loaded; unload removes them.

Skills live under `plugins/workflow/instructions` by default, or under the directory set by `pluginWorkflowInstructionsDir`. The workflow plugin exposes three tools:

| Tool | Role |
|------|------|
| `workflow-refresh-list` | Rescan the instructions directory |
| `workflow-load-instructions` | Load a skill by id, set active instructions, import `skill.metta` |
| `workflow-unload-instructions` | Clear active instructions and drop that skill’s tools |

Built-in examples: [research-workflow](/plugins/workflow/instructions/research-workflow) and [test-workflow](/plugins/workflow/instructions/test-workflow) (both ship `SKILL.md` and `skill.metta`). See also [plugins/workflow/README.md](/plugins/workflow/README.md).

## Example: a `polite-clarify` skill

We'll add `polite-clarify`, which asks one clarifying question via a skill-local tool, then unloads.

### Step 1 — Create the directory

```bash
mkdir -p plugins/workflow/instructions/polite-clarify
```

If you use a custom instructions root, create the same folder under that path instead. The directory name is the skill id: use only letters, digits, `_`, `-`, and `.` (no spaces).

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
- Call `(workflow-unload-instructions)`.
```

`skill.metta` (same directory; required):

```metta
(skill clarify-ask "Send one clarifying question to the user" (question))

(= (clarify-ask $question)
   (send $question))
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

A complete load sends `Loaded workflow: polite-clarify` (IRC / agent output) and registers `clarify-ask` in the tool list. The agent should ask one clarifying question (via that tool), wait for your reply, then answer and unload. If it leaves the skill loaded, ask it to unload.

To switch skills, unload first, then load the other id. While a skill is active, `workflow-load-instructions` rejects a second load with an active-workflow error.

## Adding more tools later

Edit `skill.metta` and the body of `SKILL.md`, then unload if active, refresh if needed, and load again. After unload, skill-local tools no longer appear in the tool list.

The same pattern ships as `test-skill` in [test-workflow](/plugins/workflow/instructions/test-workflow/skill.metta).

## Conventions

- The skill id is the directory name; keep frontmatter `name` equal to that directory when you set it.
- Frontmatter `description` is required for listing and load — say what the skill does and when to use it.
- Prefer wrapping existing primitives (`send`, `shell`, …) in `skill.metta` unless you need new Python.
- Keep long reference material in `SKILL.md` when you can. Relative Markdown links to sibling files are **not** resolved into the skill directory for the agent: the loaded prompt is only the text of `SKILL.md`. If you must point at another file, give an absolute path under the instructions root (for example `/PeTTa/repos/Omega/plugins/workflow/instructions/polite-clarify/checklist.md` in the stock container layout).
- Do not confuse skill packages with the `add-skill` / `(skill …)` registration helpers — those register **tools**.

## Common pitfalls

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Skill missing from the workflow list | No frontmatter, invalid YAML, or missing `description` | Fix `SKILL.md` frontmatter; `description` is required |
| Skill missing from the list with **no** skip log | Wrong filename (`skill.md` instead of `SKILL.md`), or a space / invalid character in the directory name | Rename to exact `SKILL.md`; use a valid directory id (no spaces) |
| Skill skipped after you add it | Unquoted `: ` inside `description`, or `description` / file over the size limits | Quote the description string; keep `description` ≤1024 characters and `SKILL.md` ≤500 lines; keep detail in `SKILL.md` or absolute-path siblings |
| Load returns success but no `Loaded workflow: …`; unload says nothing is loaded; instructions stick | Missing `skill.metta` | Add `skill.metta` next to `SKILL.md`, then unload/restart if needed and load again |
| `workflow-load-instructions` fails or does nothing useful | Skill not in the list, or another workflow is already active | Call `workflow-refresh-list` (or restart); unload the active skill before loading another |
| New or edited skill not visible | Files changed on disk, but the agent still has the old list | `workflow-refresh-list`, or restart the agent |
| Skill-only tool missing or “unknown” | Skill not loaded, or already unloaded | Load the skill first; tools from `skill.metta` exist only while that skill is active |
| Confused by `(skill …)` / `add-skill` | Those helpers register a **tool**, not a skill package | Use a skill directory + `SKILL.md` + `skill.metta`; see [tutorial-03](./tutorial-03-writing-a-custom-tool.md) for tools |

When a skill is skipped for catalog reasons (bad/missing frontmatter, size limits), the agent log line comes from the **`skill_catalog`** module and names the file and the reason — search for `skill_catalog`, not only `workflow-plugin`.

## Verification

After refresh or restart:

- The agent’s workflow list includes `polite-clarify` (text from frontmatter `description`).

After `(workflow-load-instructions "polite-clarify")` and a matching user request:

- Output includes `Loaded workflow: polite-clarify`.
- A `REQUEST:` line while the skill is loaded lists `clarify-ask` among the tools.
- The first reply is one clarifying question (via `clarify-ask`), not a full answer.
- After you reply, the agent answers in plain language and should unload (ask it to if it does not).
- After unload, `clarify-ask` no longer appears in the tool list for later requests.

## Next steps

- [plugins/workflow/README.md](/plugins/workflow/README.md) — skill file layout and load semantics.
- [reference-internals-extension-points.md](./reference-internals-extension-points.md) — “Add a skill” and other hooks.
- [tutorial-03-writing-a-custom-tool.md](./tutorial-03-writing-a-custom-tool.md) — global / plugin MeTTa tools.
- [Agent Skills specification](https://agentskills.io/specification) — frontmatter and packaging rules.
