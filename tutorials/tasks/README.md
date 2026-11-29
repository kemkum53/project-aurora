# Teach Aurora a job, then make it fast

A chore you do every day or every week (renew some tokens, send a report, tidy a folder) can become a **saved
task**: Aurora does it once with you, remembers how, and does it again whenever you ask. Once it works the same way
every time, you can make it **fast**: Aurora writes the steps down as a fixed list that runs in seconds, without
the model, and never does anything else.

No code. You talk to Aurora; it needs Aurora PC on the computer where the job is done.

| Word | What it is | Where you see it |
|---|---|---|
| **Job** | something being done right now | the Jobs page, the Jobs widget |
| **Saved task** | a job Aurora knows how to do again: a note in its memory | Memory > Tasks |
| **Fast** (⚡) | a saved task's fixed steps, run without the model | Jobs > Tasks, marked ⚡ |

<p align="center"><img src="../../docs/images/hud-pc-job.webp" alt="A job running in the background, its steps on the home screen" width="80%"></p>

The reference (every step, the rules, the file format) is [docs/SCRIPTS.md](../../docs/SCRIPTS.md).

## 1. Do it once

Ask for the job as you would ask a person, with the details:

> Open the Price Board tab, and for every account whose token runs out within an hour, copy its password, sign
> in to Steam with it and run the Harvester's mint.

Aurora does it on the PC and tells you when it is done. If it went wrong, tell it what to do differently and let it
try again. The run it learns from should be a good one.

## 2. Save it as a task

> Save this as a task: "Price Board token".

Aurora writes a note in its memory (Memory > Tasks): the name, your words, and the steps that worked, with the
sites, windows and the pitfalls it met. From now on, "do the Price Board token" is enough. Every time it does the
task it reads the note, and when it finds a better way it improves the note.

Aurora may also offer to save a job on its own when it sees you will ask for it again.

## 3. Make it fast

When the task works the same way every time:

> Make the Price Board token fast.

Aurora:
1. reads the note and the last good run (which windows, which buttons, in what order);
2. writes the fixed steps: in the background where it can (reading a page, pressing its copy button, a plugin's
   step), on the screen only where it must; the model only for a part that needs judgement;
3. checks them: every step must be one it knows, and the programs and plugins it uses must be there;
4. runs a **trial**: it does the steps that only read and counts the ones that would change something (clicks,
   typing, signing in, programs), so nothing happens yet;
5. tells you it is ready.

From then on "do the Price Board token" runs the fast way. On the Jobs page, under Tasks, the ones with a fast way have a
⚡; you can see each one's steps and its last run, and start it with its inputs.

## 4. Watch it

While a fast task runs, Aurora's home screen shows its progress: how many items are finished, and the items around
the one running now:

```
Price Board token            6/14 · 1 ✗
–  FinalStage    Token not due: 11 h 35 min
▶  raiders103    Steam sign-in
•  BotAbuser
```

✓ done, ✗ failed, – skipped (a check said no), ▶ running now. At the end the done and failed ones stay and the
skipped ones are counted by reason; the panel goes by itself after 15 seconds. Aurora says the result in one or two
sentences, the skipped ones once per reason.

## 5. When it stops

A fast task stops at the first step that does not go as written (a page changed, a window did not open) and Aurora
says which step and why. It does not improvise. Then:

- **The page changed:** "the Price Board token stopped at Password, fix it". Aurora reads the run's trace, changes
  the steps, runs a trial and keeps the old version.
- **It was a one-off** (the site was down): just ask again.
- **You want it done anyway:** "do it the normal way". The agent does the saved task with the model.

## Programs and plugins

A fast task cannot run a command of its own. It can run a program only if you listed it by name in
`script-programs.json` in Aurora PC's data folder (`%LOCALAPPDATA%\Aurora`):

```json
{"price-board-mint": {"exe": "C:\\Tools\\Harvester\\Harvester.exe", "args": ["mint"]}}
```

Plugins can offer steps too (the Steam plugin signs in as another account in the background). Which plugins offer
which steps: [pc/PLUGINS.md](../../pc/PLUGINS.md), `script_tools`.

## Tips

- **Short step names.** They are what you see beside an item and what you hear when it stops: "Token not due",
  not "Check whether the token's remaining time is longer than the limit".
- **Inputs over copies.** One task with an input ("accounts", "force") is better than two tasks that differ in one
  step.
- **Background first.** A task with no screen steps leaves the mouse and keyboard to you while it runs.
- **Ask for a trial** after any change: "try the Price Board token without changing anything".
