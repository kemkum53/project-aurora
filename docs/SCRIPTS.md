# Saved tasks and their fast way

A **saved task** is a job the user wants done again and again ("renew the tokens", "post the weekly report"). It is
a note in Aurora's memory, in the folder `Tasks`: its name, the user's words, and the steps that worked. When the
user asks for it, an agent on the PC reads the note and does the job with the model, like a person following a
recipe.

A saved task can also have a **fast way**: the same job as a fixed list of steps that runs without the model. It is
far faster (seconds instead of minutes), costs nothing, and can never do anything that is not in its steps. To the
user it is the task's fast way (⚡ in the Tasks list on the Jobs page); in the code and in this document it is a *script*
(`pc/taskscripts.py`).

| | Saved task | Its fast way (script) |
|---|---|---|
| Where | a memory note, `Tasks/<name>` | `<Aurora PC data>/scripts/<name>.json`, every version kept |
| Runs with | an agent and the model | the runner, without the model |
| Started by | `task_run` (the agents plugin): the fast way when there is one, else the agent from the note; `slow: true` for the agent anyway | |
| Speed | minutes | seconds |
| When the page changes | finds its way | stops at the step that no longer fits, with the reason |
| Made by | the agent, when the user says "save this as a task" | Aurora, when the user says "make it fast" |

How to make one by talking to Aurora: [tutorials/tasks](../tutorials/tasks). This page is the reference.

## The rules a script keeps

- **No shell, files or code.** There is no such step. A program runs only if the user listed it by name in
  `script-programs.json` (below).
- **Nothing unknown.** A field the runner does not know is an error when the script is saved, not ignored.
- **Templates use only the script's inputs and the values earlier steps saved:** `{accounts}`, `{acc}`,
  `{row.name}`.
- **Secrets stay secret.** A value saved under a name that starts with `_` (`_password`) may only go into a plugin
  step's argument that the plugin declares secret. It is never said, logged or shown.
- **Any step that does not succeed stops the run**, unless the step says `on_fail`.
- **The model only where judgement is needed,** in an `ai` step: it gets the desk tools alone, may act only
  through the actions the step lists, and must answer in the step's JSON shape.

## A script

```json
{"name": "price-board-token", "title": "Price Board token", "note": "Tasks/Price Board Weekly Sync",
 "description": "Renews the accounts' tokens on Price Board. accounts: the account names as the board writes them.",
 "params": {"accounts": {"type": "list", "description": "account names", "default": []},
            "max_minutes": {"type": "number", "default": 60}},
 "steps": [
   {"do": "each", "list": "accounts", "as": "acc", "steps": [
     {"do": "hover", "text": "{acc}", "tab": "price board", "save": "card", "on_fail": "skip", "label": "Token time"},
     {"do": "check", "var": "card", "after": "Token", "max_minutes": "{max_minutes}", "on_fail": "skip",
      "label": "Token not due"},
     {"do": "copy", "tab": "price board", "button": "Password", "near": "{acc}", "save": "_pw", "on_fail": "skip",
      "label": "Password"},
     {"do": "plugin", "plugin": "steam", "tool": "sign_in", "args": {"login": "{acc}", "password": "{_pw}"},
      "on_fail": "skip", "label": "Steam sign-in"},
     {"do": "run", "program": "price-board-mint", "on_fail": "skip", "label": "Token renewal"}]}]}
```

| Field | Meaning |
|---|---|
| `name` | lowercase letters, digits and `-`, 2-49 characters; saving the same name again makes a new version |
| `title` | what the user calls it |
| `description` | when to use it and what each input means, for the assistant (it chooses the inputs from it) |
| `note` | the saved task it comes from |
| `params` | the inputs: `{name: {type: text / list / number, description, default?}}` |
| `steps` | the steps, at most 300 (a loop's steps counted once) |

Every step may also have:

| Field | Meaning |
|---|---|
| `label` | a short name: it is shown beside an item on the screen and said when the run stops or skips there ("Token not due", not "Check whether the token's time is longer than the limit and skip it") |
| `on_fail` | `stop` (the default): the run ends here. `skip`: inside a loop, leave this item and go on with the next. `continue`: go on with the next step |
| `when` | `{window?, text?, not?}`: run the step only if that window is open / that text is in it (`not`: only if it is not) |

## Steps

### In the background (no mouse, no keyboard; prefer these)

| Step | Fields | What it does |
|---|---|---|
| `hover` | `text`, `tab`, `window?`, `save?` | reads the card that appears when the mouse rests on `text` in a browser tab, through the browser extension (without `tab`: the real mouse, on the screen) |
| `copy` | `tab`, `button`, `near?`, `save: _name` | presses a page's copy button in a background tab and keeps what it would have copied, as a secret; the clipboard is untouched |
| `plugin` | `plugin`, `tool`, `args?`, `save?`, `timeout? <=300` | a tool an installed plugin offers to scripts (its manifest's `script_tools`, [pc/PLUGINS.md](../pc/PLUGINS.md)); `fast_list` lists them under `plugin_steps` |
| `steam` | `login` + `password`, or `open`, or `not_playing` | the older form of the Steam plugin's steps (sign in, open a page, stop if the account is in a game elsewhere) |
| `run` | `program`, `timeout? <=300` | a program the user listed in `script-programs.json`, by its name |
| `check` | `var`, `text?`, `after?`, `max_minutes?`, `expect?` | checks a saved value: contains `text`, or the duration after `after` ("22 h 39 min") is at most `max_minutes` |
| `pause` | `seconds <=10` | a short pause; to wait for something use `wait` |
| `say` | `text` | the result the user hears (skipped items and the time are added by the runner) |
| `each` | `list`, `as`, `steps` | the steps once for every item of a list input or saved value |

### On the screen (they take the mouse and keyboard while the script runs)

| Step | Fields | What it does |
|---|---|---|
| `focus` | `app` | brings an app forward (starts it, also from the tray) |
| `tab` | `match?`, `url?`, `browser?` | switches to a browser tab by title words, or opens `url` |
| `click` | `text`, `window?`, `role?`, `nth?`, `button?`, `double?`, `exact?`, `near?` | clicks an element by its text (OCR where an app has no UI tree); `near`: the button with that text in the row of that name |
| `type` | `text`, `enter?`, `clear?` | types into the focused field |
| `secret` | `name`, `enter?` | types a vault secret into the focused field |
| `key` | `keys`, `times?` | keys, e.g. `ctrl+v`, `enter` |
| `wait` | `text`, `window?`, `timeout? <=180`, `gone?` | until a text appears (or goes) |
| `check` | `text`, `window?`, `expect?`, `exact?` | a text is (or is not) in the window |
| `tray` | `icon`, `item?`, `button?` | a tray icon and its menu item |
| `ai` | `goal`, `returns?`, `save?`, `may?`, `timeout? <=300` | the model does this part only (read a table, pick rows) with the desk tools; `may` lists the actions it may do: `focus`, `tab`, `click`, `type`, `key`, `tray`; without `may` it can only look |

A script with none of the screen steps runs in the background: the user keeps working.

### On Aurora's screen

A script with a loop shows its progress on the home screen by itself: a bar of how many items are finished and the
items around the one running now, each marked done ✓, failed ✗, skipped – (a `check` that was not so) or running
▶, with a note beside it (its time, or the label of the step that skipped or failed it). At the end the renewed and
failed items stay as rows and the skipped ones are counted by reason; the panel goes 15 s after the run.

For a panel of its own:

| Step | Fields | What it does |
|---|---|---|
| `show` | `blocks`, `id?`, `title?`, `icon?`, `stay?` | a panel ([SCREEN.md](SCREEN.md) blocks, 1-6) the runner fills again after every step; two blocks of its own: `{"items": "<list>"}` and `{"count": "<list>"}`; `stay: true` waits for the user to close it |
| `hide` | `id?` | takes it off |

Text in a panel may use the inputs and the saved values, never a secret one.

## Programs

`<Aurora PC data>/script-programs.json` lists the programs scripts may run. A script names one; it can never give a
command of its own:

```json
{"price-board-mint": {"exe": "C:\\Tools\\Harvester\\Harvester.exe", "args": ["mint"]}}
```

Only the user edits this file.

## Saving, a trial, and the trace

- `fast_save` checks the script against the rules above and lists **warnings**: what passes but will fail when
  run (a program that is not listed, a plugin tool that is not installed, an `ai` step that must click but has no
  `may`). A script with warnings does not run until it is saved again without them.
- `task_run` with `dry: true` is a **trial**: the steps that read run, the ones that would change something
  (`focus`, `tab`, `click`, `type`, `secret`, `key`, `tray`, `ai`, `plugin`, `run`, a Steam sign-in) are only
  counted. Make one after saving a new or changed script.
- Every run writes its trace (each step, its time and result; no screen content, no secrets) to
  `scripts/runs/<task>.json`; `task_steps` reads it.

## How Aurora makes one

The steps are in the `fast_save` tool's description (`pc/plugins/agents/server.py`):

1. `fast_list` for the format, the plugins' steps and the programs.
2. The saved task's note and its last good run (`task_steps`): window names, texts, URLs and the order come from
   there. With no good run, the task is done once with the agent first.
3. The whole script in one go: background steps before screen ones, an `ai` step only where judgement is needed,
   short labels.
4. Every error and warning fixed, saved again.
5. A trial (`dry`), its trace read, fixed.
6. `- fast: <name>` added to the note, and the user told it is ready.
