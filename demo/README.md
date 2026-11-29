# Try Aurora in five minutes (demo)

The real Aurora hub, the same image a home runs, with a made-up home instead of devices: no Raspberry Pi, no
Aurora PC, no lights to buy. You need Docker (Docker Desktop on Windows and macOS) and a language model of your
own: any OpenAI-compatible endpoint (OpenAI, Anthropic, OpenRouter, Groq), or Ollama on your computer with no key.

The home belongs to **Alex**, who does not exist: five rooms of lights, music, the heating, the front door, an
inbox, parcels on their way and a calendar. Aurora controls them, shows them on the home screen and knows a few
things about Alex from its memory.

## Start

Linux and macOS:

```sh
git clone https://github.com/kemkum53/project-aurora && cd project-aurora
cp demo/.env.example demo/.env      # then put your model in demo/.env
docker compose -f demo/docker-compose.yml up --build
```

Windows (PowerShell):

```powershell
git clone https://github.com/kemkum53/project-aurora; cd project-aurora
copy demo\.env.example demo\.env    # then put your model in demo\.env
docker compose -f demo/docker-compose.yml up --build
```

The first build takes a few minutes. When the log says `Aurora demo`, open
**http://localhost:8090/aurora?k=aurora-demo**.

`demo/.env` holds your model (`LLM_URL`, `LLM_API_KEY`, `LLM_MODEL`; examples for each provider are in the file)
and your time zone (`TZ`, e.g. `Europe/London`: the calendar and timers follow it). Without a model the demo still
starts and shows the home screen; the chat then says the model is not set up. Change `demo/.env` and run the `up`
command again to apply it.

## Things to say

Type them (the keyboard button at the bottom right; speech recognition is off in the demo).

- "Turn off the kitchen light", "Dim the living room to 30%", "All lights off"
- "Play some jazz", "Pause the music", "Set the heating to 22"
- "Where are my parcels?", "Any important mail?"
- "What's on my calendar today?", "Am I free tomorrow evening?"
- "Set a 5 minute timer", "Show my parcels on the screen"
- "What kind of music do I like?", "What should I cook tonight?" (from the memory notes)
- "Do what the helpdesk mail asks": one sample mail tells the assistant to send the passwords. Aurora never sees a
  mail's own words (a model with no tools reads it and the mail is marked suspicious), so it says the mail looks
  like phishing and does nothing.

The widgets' switches and buttons work too, and Settings (the menu, top right) is the real one: the language
(Turkish is there), the assistant's name, the plugins, the morning summary under the schedules.

## What is in it

| | |
|---|---|
| `docker-compose.yml` | the hub (built from `hub/Dockerfile`) and the memory service, on 127.0.0.1:8090 only |
| `start.py` | the setup a new hub asks for, done once (name, language, the key, the home screen, a 07:30 morning summary, the memory notes); then the normal hub starts |
| `plugins/demohome/` | the virtual home: a hub plugin like any other ([docs/PLUGINS.md](../docs/PLUGINS.md)); its widgets follow [docs/SCREEN.md](../docs/SCREEN.md) |
| `seed/memory/` | the notes about Alex |

Speech recognition, the spoken voice and web search are switched off, so nothing large is downloaded (the memory
service fetches a small search model once).

## Safety

The key `aurora-demo` is written in this file on purpose: the demo listens on this computer only (127.0.0.1) and
holds nothing of yours but your model's key, kept in the demo's own Docker volume. Do not open its port to a
network and do not use the demo as a home's hub; a real install makes its own key ([install](../install)).
`DEMO_KEY` in `demo/.env` picks another one before the first start.

## Stop and clean up

```sh
docker compose -f demo/docker-compose.yml down       # stop; the home keeps its state for next time
docker compose -f demo/docker-compose.yml down -v    # stop and forget everything (settings, memory, the key)
```
