# Events the phone reports to Aurora

The phone app does not control the phone; it reports certain things that happen on the phone to Aurora, and Aurora
acts on them (the "when" triggers of scheduled jobs, spoken announcements, home/away status). Each event is switched
on and off on its own in the phone app's Settings › Tell Aurora section. (The user's decision, 2026-11-20: no phone
control, no message reading.)

An event goes from the phone over ADP as an `event` (`phone.<name>`, e.g. `phone.arrive`); the hub turns it into a
scheduler trigger (such as `{"on": "arrive"}`). If the phone is not connected to Aurora at that moment, the event is
queued and sent with its time once the phone connects.

## iPhone

iOS does not let an app listen for these events on its own; the way to do it is **personal automations in
Shortcuts**. The Aurora app gives iOS a "Tell Aurora" action (App Intent); each automation calls this action with the
event's name. With "Run Immediately" chosen, automations run without asking, even while the app is closed.
Aurora prepares the automations (a signed shortcut, made on a Mac); the user installs each one once with "Add".

| Event | Automation trigger | Example use in Aurora |
|---|---|---|
| Arrived home / left home | Location: Arrive / Leave (home) | Home/away status (more reliable than the Wi-Fi guess), "when I leave home" jobs |
| Woke up | Alarm stopped; or Sleep: Wake Up | Morning summary |
| Going to bed | Sleep: Bedtime / Focus: Sleep turned on | Turn off the lights, put the PC to sleep, silence announcements |
| Got in / out of the car | CarPlay connected / disconnected (or the car's Bluetooth) | Traffic, time to get home |
| Headphones connected | Bluetooth: headphones connected | Speak announcements on the phone |
| Focus mode changed | Focus: Work / Driving / Do Not Disturb on-off | Hold or shorten announcements |
| Plugged in / unplugged | Charger: Connected / Disconnected | Charging at night = in bed |
| Battery low | Battery level falls below 20% | "Your phone's battery is low" warning |
| Joined / left home Wi-Fi | Wi-Fi: joins / leaves network | Supports home/away status |
| NFC tag scanned | NFC (a name per tag) | Tag at the door = "I'm leaving", tag on the desk = "starting work" |
| A certain app opened | App: is opened (e.g. Spotify) | Move the music from the PC to the phone |

Note: iOS's "When a message arrives" automation could pass a message from a certain person to Aurora; it is not in the
list because the user does not want messages read.

## Android

On Android the Aurora app listens for these events itself; no Shortcuts are needed, and permissions are given once.
The app already runs with "Stay connected in the background", so events go out at once.

| Event | How on Android | Permission |
|---|---|---|
| Arrived home / left home | Geofence | Location (all the time) |
| Woke up | First unlock after the night; or the Sleep API | — / Activity recognition |
| Got in / out of the car | The car's Bluetooth connected; or Activity recognition: in vehicle | Bluetooth / Activity recognition |
| Headphones connected | Bluetooth / headphone jack | Bluetooth |
| Do Not Disturb / Focus changed | Notification filter change | Do Not Disturb access |
| Plugged in / unplugged, battery low | System broadcasts | — |
| Joined / left home Wi-Fi | Network change | Location (for the Wi-Fi name) |
| NFC tag | Link opened by NFC | — |

## Order

1. Shared part: `phone.*` events on the hub and new scheduler triggers (`wake`, `sleep`, `car_on`, `car_off`,
   `charge`, `battery_low`, `focus`), the Settings › Tell Aurora switches on the phone, a queue while offline.
2. Android: broadcasts and geofence (can be tried on the emulator).
3. iPhone: the "Tell Aurora" App Intent and ready-made automations (on a Mac, together with the iPhone version).
