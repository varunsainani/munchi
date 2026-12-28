# Munchi

Speak into your phone, and your laptop does the task.

A *munshi* is the trusted clerk who writes your letters and keeps your ledger. Munchi is that clerk as a wrist band: no screen, just a button and a microphone. The band is not built yet, so an Android phone takes its place in this prototype.

```
Phone (later: band)  ->  relay on the internet  ->  laptop
      your voice          sees only sealed bytes     understands it and does it
```

The phone and the laptop can be on different networks. A USB cable also works, with no network between them at all.

## What you can say

| | |
|---|---|
| Settings | "Open settings and change my desktop theme", "set the volume to 50 percent", "turn on do not disturb", "change my wallpaper" |
| Apps and windows | "Open the calculator", "move files to the left side", "close this window", "open my resume file", "take a screenshot" |
| Web | "Play lofi music on YouTube", "search Google for Karachi weather", "open Wikipedia and look for Lahore", "open GitHub in my work profile" |
| Messages | "Send a WhatsApp message to Zohaib saying we are getting late", "send an email to Sara saying I will be ten minutes late" |
| Day to day | "Set an alarm for six thirty AM", "add two thousand rupees udhaar for Ali", "who owes me money", "what did I do today" |
| Other languages | "Send a message to Zohaib in Tamil saying we are getting late", "tell Sara in Urdu that I will call her later" |
| Your own Chrome | "Open YouTube in my work profile", "open my work profile" |
| Follow-ups | "Pause it", "play another one", "put it on the left", "tell him I'm outside", "open that in my work profile", "close everything you opened" |
| Anything on the screen | "Open Wikipedia and find the page about Lahore", "what does this page say about food", "click Compose", "open the calculator and work out 45 times 12" |
| Code | "Write a Python program that asks for marks and prints the grade", "make a web page for my tea shop", "add a search box", "show it in Chrome", "undo that" |
| New windows | "Open a new Word document", "open a new blank window", "open another terminal" |
| Control | "Stop", "undo that", "try again", "pause the video" |

**Several at once.** Keep talking while Munchi works: "play lofi music", "send a message to Zohaib", "open Wikipedia". Web pages and quiet jobs run side by side. Typing and windows wait their turn, so nothing lands in the wrong place.

These run at once, without an internet brain. With a free Gemini key, Munchi also understands harder requests and can write letters and emails.

Tap once and talk. Munchi keeps listening while it works, so you can say the next thing, answer its question ("the second one") or talk to somebody else in between. It lets you finish first: it acts after 1.5 seconds of silence, waits longer when a sentence is clearly not over, and is quick only for words like "stop". `LISTEN_PATIENCE` in the settings changes the 1.5 seconds. It stops when you tap again or say "stop listening".

Pages open as tabs in one Chrome window of its own, and your windows are left alone. A second window only comes when you ask for a window or for one side of the screen. It presses things by name, or by looking at the screen: "click the red bag", "open the first news story". "That tab", "it" and "everything you opened" mean what Munchi opened.

**Code.** Munchi writes code into files of its own in `Documents/Munchi/code` and shows them in VS Code, or in the text editor if VS Code isn't there. It never changes your other files. It doesn't start programs either: press the play button in VS Code. Web pages it can show in Chrome.

## How it stays safe

- **Only your phone.** Munchi takes commands only from a phone that was paired with this laptop. Whoever holds it can speak, with nothing to set up.
- **A fixed list of actions.** The brain can only choose from the list in `laptop/munchi/actions`. It can press buttons in any window by their name, but never ones that delete, pay or sign out, and it never touches passwords. It can't run commands of its own.
- **Its own Chrome.** Websites open in a normal Chrome window with Munchi's own profile. Your profiles are only opened when you name one, and never read or controlled.
- **Wait, ask, or stop.** Two people called Zohaib means a question. Slow internet means waiting. A dropped connection while sending means it tells you, and never sends twice.
- **Messages go to the right person, once.** In Slack and Gmail, Munchi opens the chat, checks who it is with, shows the message and counts down four seconds (`SEND_DELAY`). Say "stop" or "don't send it" to keep it back. The count stands still while somebody speaks. An unfinished message of yours is never touched. For an email to somebody new it looks in your Google Contacts, or you say the address.
- **You can always stop it.** Say "stop" or tap "Stop task" for the task, move the mouse to take the screen back, and tap the button or say "stop listening" to end the listening.
- **Sealed.** Everything between the phone and the laptop is encrypted with a key that only those two hold.
- **What leaves the laptop.** With a Gemini key, the phone's sound goes to Google's live voice service from the tap that starts listening until the tap that ends it, together with the names of your contacts and your apps, the titles of your open windows and what Munchi did last. When you ask for a change to code that Munchi wrote, that file goes along. If that service is away, each sentence goes to Groq or Google on its own. When you ask about the screen, a picture of it and the text of the window in front go to Google. `LIVE=no`, `SEE_SCREEN=no` and `HEAR_ONLINE=no` in the settings turn these off one by one; with the last one all sound stays on the laptop. Free keys may allow the provider to use what is sent to improve its services.

## Windows

Run `Munchi-Setup.exe`. It needs no administrator. Munchi's window then shows three things to do once: paste an invite code (or a free Google key of your own), scan the code with the phone, and choose the Chrome profile it should use. Afterwards it lives next to the clock.

If something doesn't work, press "Something doesn't work? Save a report" in that window (`munchi report` on Ubuntu). It puts a text file on the desktop with the apps Munchi found and how the last tasks ended. Messages, addresses, numbers and keys are left out, and nothing is sent by itself.

**New versions.** Munchi looks at the website after it starts and every six hours. If there is a newer version, its window shows a button, "Update to version ...". One press fetches it, checks it, installs it and brings Munchi back. The code, the pairing and the settings stay. What the website says is signed (`laptop/munchi/update.py`), and the key for that is only on the publisher's computer, in `~/.config/munchi/update-signing.key`. Keep a copy: without it, installed programs accept no more updates.

GitHub builds the installer (`.github/workflows/installer.yml`), installs it on a real Windows computer, starts it like a new user would and speaks to it like a phone. `.github/workflows/windows.yml` runs every test there and works on the real desktop: Notepad, Chrome, tabs, theme, the bar.

Not there yet on Windows: the accent colour, the night light and `munchi mic`.

## Invite codes

Friends don't need a Google key. They get a code, and their Munchi reaches Google through the relay, which adds a key that only the server knows (the secret `FRIENDS_GEMINI_KEY`). The key is in no app and in no answer. What goes to Google passes through the server and is not stored there.

```bash
munchi invite asked              # who asked for a code on the website, and how to reach them
munchi invite "Zohaib"           # make a code, shown once
munchi invite done "Zohaib"      # forget what they asked
munchi invite list               # who has one
munchi invite remove "Zohaib"    # take it back
munchi key code                  # on Ubuntu: use a code instead of a key
```

Requests from the website wait on the server for at most 90 days. Only the secret `OWNER_KEY` opens the list; the same value stands in `munchi.env` on the owner's computer, which also shows a notice when somebody asks.

Only a fingerprint of each code is kept. `cd relay && npm test` runs the server against a pretend Google.

## Website

`site/` holds https://munchi-app.pages.dev, where other people get Munchi for Windows and Android. It takes `Munchi-Setup.exe` and `Munchi.apk` from the top folder:

```
laptop/.venv/bin/python site/build.py https://munchi-app.pages.dev
cd site && ../relay/node_modules/.bin/wrangler pages deploy dist --project-name munchi-app --branch main --force
```

One stored file may only have 25 MB, so the installer is kept in parts and `site/worker.js` joins them during the download. `--force` keeps the short `pages.dev` address; without it Cloudflare's tool makes a Worker with a long one.

## Set it up on Ubuntu

You need Ubuntu 24.04 with "Ubuntu on Xorg", Google Chrome, `xdotool` and `ffmpeg`.

```bash
./setup.sh        # packages, speech model and the munchi command
munchi            # start it
munchi check      # see what is ready
munchi ready      # run this just before presenting
```

Build the app once, then plug in the phone with USB debugging on:

```bash
(cd android && ./gradlew assembleDebug) && cp android/app/build/outputs/apk/debug/app-debug.apk Munchi.apk
munchi phone      # installs the app and pairs it with this laptop
```

After that the cable can go. A phone that already has the app can also be paired with `munchi pair`, which shows a QR code to scan. Anyone who holds the paired phone can speak.

No phone at hand? `munchi mic` uses the laptop's microphone in its place. It is also a good spare during a presentation.

To let Munchi press things inside your own Chrome profiles, run `munchi my-chrome` once and restart Chrome. `munchi my-chrome undo` takes it back.

### Optional parts

Everything goes in `~/.config/munchi/munchi.env`, which stays on your laptop. Add keys with `munchi key gemini`, `groq`, `whatsapp` or `email`. They stay hidden while you paste, and Gemini and Groq keys are tested before they are saved.

| Part | What it needs |
|---|---|
| Any network | A free Cloudflare account. Run `cd relay && npm install && npx wrangler login && npm run deploy`, then set `RELAY_URL=wss://...` |
| Harder commands | A free Gemini key, and a free Groq key as a backup. Several models are tried in turn, because free ones are sometimes busy |
| WhatsApp | A Meta developer app with its test number: `WHATSAPP_TOKEN` and `WHATSAPP_PHONE_ID`. The person must message that number first, then Munchi can write to them for 24 hours |
| Email | `GMAIL_ADDRESS` and a 16 letter app password in `GMAIL_APP_PASSWORD` |
| People | `munchi contact "Zohaib Khan" --whatsapp 923001234567 --email zohaib@example.com` |

## Inside

| Folder | What it is |
|---|---|
| `android` | The phone app, in Kotlin and Compose |
| `laptop` | The laptop program and the bar on screen, in Python and GTK |
| `relay` | The small relay, a Cloudflare Worker |

```bash
cd laptop && .venv/bin/python -m pytest      # laptop
cd android && ./gradlew testDebugUnitTest    # phone
```

## Built with

[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) runs [Parakeet](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), which turns speech into text. The typefaces are Rozha One and Anek Latin, under the Open Font License.

Not ready yet: spoken Urdu, the band itself, and calendar events.
