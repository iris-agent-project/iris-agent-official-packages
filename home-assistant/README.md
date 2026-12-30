# Home Assistant

This extension lets your agents check your home and control everyday things in it, through your own Home Assistant. You sign in at your Home Assistant yourself. The extension runs in My Agent, and you add nothing to Home Assistant.

## What an agent can do

| | What it covers | What it's allowed to do |
|---|---|---|
| **Check the home** | Every device your Home Assistant user can read, its rooms, and its to-do lists | Look, and nothing else |
| **Control everyday things** | Lights, switches, fans, media players, heating and cooling, humidity, vacuums, and to-do lists. Also blinds, curtains, shades, shutters and awnings | Any action Home Assistant has for them. On a to-do list, add an item or tick one off |

You choose which of these each agent gets. An agent that may control everyday things does so without asking you first.

**Caution:** A relay set up as a switch counts as everyday, whatever it opens. If a switch in Home Assistant opens a gate or a door, an agent with **Control everyday things** can open it. To keep it out, change the switch's type to a cover or a lock in Home Assistant.

### What an agent can't do yet

An agent can see locks, garage doors, gates, valves, alarms, sirens, buttons, scenes, scripts and automations, and it can't control them. Do that in Home Assistant. The same holds for a cover that doesn't say what kind it is, and for any kind of device that Home Assistant adds later.

## Whose rights apply

- **An agent can do what your Home Assistant user can do, and no more.** Home Assistant decides, each time.
- **The list of devices you share with Home Assistant's voice assistants doesn't apply here.** An agent can see and control everyday things that aren't on it.
- **To give agents less than you have,** make a user in Home Assistant for them, and sign in as that user when you connect.

## Connect it

You need a Home Assistant that My Agent can reach, and a user in it. The extension was tried with Home Assistant 2026.12.3.

1. An administrator adds the extension to My Agent, and gives and approves your Home Assistant's address, such as `http://homeassistant.local:8123`. Use an address that opens both in your browser and from the machine My Agent runs on.
2. In My Agent, open **Keys and logins** and choose Home Assistant. Your own Home Assistant's sign-in page opens.
3. Sign in there. My Agent never sees your password.

If you connect more than one home, name each one in a way you would say it, such as "Cabin". An agent never chooses between homes: it asks which one you mean.

## When something doesn't work

- **"Needs reconnecting":** Home Assistant ended the sign-in. Connect it again.
- **Home Assistant blocks My Agent:** if Home Assistant is set to ban an address after failed sign-ins, it counts each action it refuses as one. An agent never repeats a refused action by itself. If My Agent is banned, remove its address from `ip_bans.yaml` in Home Assistant and restart it. If your user isn't allowed to do much, set a higher limit, or none.
- **A device isn't found:** the agent looks by a device's name, room and kind, as they are in Home Assistant. A device in no room isn't found by a room's name.

## Disconnect it

In My Agent, disconnect Home Assistant. That ends the sign-in at Home Assistant too. If Home Assistant can't be reached at that moment, end it there: open your profile, then **Security**, and delete My Agent's entry under **Refresh tokens**.

## What it reads and keeps

The extension keeps nothing of your home between requests. It asks your Home Assistant each time, at the address your administrator approved and no other. What an agent reads becomes part of its chat, names and states among it. It never passes on a camera's picture or a link from your home.

The My Agent Project makes this extension. Home Assistant and the Open Home Foundation neither make nor endorse it.
