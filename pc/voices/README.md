# Aurora PC's voices

The voices Aurora PC's voice engines (`pc/tts_engine.py`) can speak with, each with a short preview that plays
before an engine is installed. `voices.json` lists them.

<p align="center"><img src="../../docs/images/pc-voice.webp" alt="Aurora PC’s Voice page" width="80%"></p>

| Kind | What | Engines |
|---|---|---|
| `reference` | `tr/<id>.wav`: real Turkish speakers. The engine speaks in the voice of the recording. | XTTS-v2, Chatterbox |
| `studio` | XTTS-v2's own studio voices (they come with its model; only the name is here). | XTTS-v2 |
| `user` | The user's own recordings, added on the Voice page (`<AURORA_HOME>/voices`). | XTTS-v2, Chatterbox |

`default` in `voices.json` is each engine's voice when the user has not chosen one: an id for every language,
or `{language: id}` with `"*"` for the rest (Chatterbox: Deniz for Turkish, its own voice otherwise). A voice of
another language's speakers is never used for Aurora's language.

`previews/<engine>-<id>.ogg` is the preview sentence ("Merhaba, ben Aurora. Bugün sana nasıl yardımcı
olabilirim?") spoken by that engine in that voice.

## Sources

- The Turkish recordings come from [FLEURS](https://huggingface.co/datasets/google/fleurs) (Google), licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Each entry's `source` names the original file. The
  clips were cleaned (echo and noise removed, widened from 16 to 24 kHz) with Resemble Enhance and cut to 12
  seconds; the names (Deniz, Elif, ...) are ours, not the speakers'.
- The studio voices and their previews are made with XTTS-v2, under the
  [Coqui Public Model License](https://coqui.ai/cpml) (non-commercial use).
- The Chatterbox previews are made with Chatterbox Multilingual (MIT).

## A new voice in the pack

A clean recording of 8 to 15 seconds, one speaker, no music or echo: put it in `<lang>/<id>.wav` (24 kHz mono),
add an entry to `voices.json`, and make its previews with the same sentence.
