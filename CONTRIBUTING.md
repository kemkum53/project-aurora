# Contributing

Thanks for looking. Aurora is young and changes quickly, so open an issue before starting anything big; it
saves you rewriting against a moving target.

## Ground rules

- **English everywhere in code:** identifiers, comments, UI text and prompts. Translations will come
  through a language layer, not through strings in the code.
- **Plugins over core changes.** A new ability is usually a plugin: a folder with `plugin.json` and an MCP
  server. Start with [tutorials/plugins](tutorials/plugins) (a guide, an example to copy, a tool to try one
  without a hub); every field is in [docs/PLUGINS.md](docs/PLUGINS.md). A plugin that does not ship with
  Aurora goes in [store/](store).
- **Secrets never reach the model.** Anything that handles passwords, codes or tokens goes through the
  vault (`hub/app/vault.py`) and uses labels.
- **Tests with the change.** The tests are scripts in `tools/` (and `pc/tools/`, `packages/adp/tests`). Add
  `check(...)` lines for what you changed and run the ones you touched; see the README.
- **Small, focused pull requests**, with a commit message that says why.

## Style

- Python 3.11+, standard library first, 120-column lines.
- Comments say why, not what. Short, plain sentences.
- No new dependency without a reason in the pull request.

## Device protocol

Changes to ADP (`packages/adp`, `phone/lib/adp`, `docs/adp-v1.md`) need the spec, the Python package and
the Dart client changed together, with tests.
