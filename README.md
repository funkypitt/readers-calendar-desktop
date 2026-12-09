# Reader's Calendar (desktop)

A black-and-white, text-only desktop calendar for CalDAV servers: Infomaniak, Nextcloud, Radicale,
or any server that stores VEVENT. One window: the month and the navigation on the left; on the
right the agenda, the month, the week or the day as a time grid, or one event. The calendar an
event belongs to is a line of text and a small dot, never a coloured block. The desktop twin of
[Reader's Calendar for Android](https://github.com/funkypitt/readers-calendar), laid out like its
landscape mode. No account with the app, only your own server.

## Key points

- Views: agenda, month, week, workdays, day. Click a day for its time grid, an event for its page, an empty slot for a new event at that hour.
- Drag an event to move it: to another day in the month, by quarter hours and whole days in the grids.
- Ctrl+N new event, Ctrl+S saves, Ctrl+F search (title, place, notes, calendar; one year back, two ahead), ← / → previous and next, Escape back.
- Syncs every 5 minutes and on F5. Ctrl+T flips white on black / black on white; ⚙ or Ctrl+, holds the settings and the accounts.
- Account: server, username and password, asked at first run and kept in `config.json`, readable by you only: `~/.config/readers-calendar/` on Linux, `~/Library/Application Support/readers-calendar/` on macOS, `%APPDATA%\Readers Calendar\` on Windows. Infomaniak: `https://sync.infomaniak.com` and the `AB12345` login.
- Google Calendar: a secret iCal address as a read-only feed, or your own account, read and write, with an OAuth client you create yourself (steps in the notes). Other `.ics` feeds work too.
- A new computer: *export credentials…* writes a JSON file that Reader's Calendar, Tasks and Notes share; *import credentials…* reads it back. It holds passwords in clear: delete it once imported.
- Calendar files (`.ics`): opened from the files, a mail's attachment, the command line (`readers-calendar invitation.ics`) or dropped on the window, the event shows as a page and one click adds it to the calendar you choose; a file of several events lists them, to add one by one or all at once. An event a calendar already holds says so. The app registers itself for these files on Linux and macOS; on Windows, choose it with "Open with".
- Assistant (off by default; turned on in the settings, then Ctrl+I): a window beside the calendar where you type or dictate what to do — “dentist Thursday at 2 pm”, “what do I have next week?”, “move the dentist to Friday” — and Claude does it on your calendars: it finds, reads, creates, changes, deletes. Every change or deletion is shown first and waits for your yes. It answers through Claude Code on your own Claude plan (the `claude` command, no API key), or with an Anthropic API key, paid by use. What you ask and the events read to answer it go to Anthropic; the assistant has no other tool, no web, no files. Dictation is written down on your computer by Whisper (the Python module faster-whisper), the sound goes nowhere.
- Limits: no attendees and no reply to an invitation, events are kept in your own time zone (hours of another zone are brought to it); a Google series offers "only this event" or "the whole series", not "this and the following ones".
- English, French, German, Spanish, Portuguese and Russian, following the system language; dates follow the locale.
- 1.17.1: on a Mac opened from the Finder the days and months speak the interface's language, not English; a server certificate trusted in the Keychain is trusted by the app, and a refused one is said as such, not as an unreachable server.
- A repeating event asks what a change is for — only this event, this and the following ones, or
  the whole series — when it is edited, dragged or deleted. Occurrences changed on another device
  are shown as they were changed, and kept when the series is saved.

More detail: [docs/NOTES.md](docs/NOTES.md).

## Install

- Debian, Ubuntu, Pop!_OS: add the [apt repository](https://funkypitt.github.io/apt-repo/), then `sudo apt install readers-calendar`. Or take the `.deb` from the [latest release](https://github.com/funkypitt/readers-calendar-desktop/releases/latest): `sudo apt install ./readers-calendar_*_all.deb`.
- Arch, Manjaro: `git clone https://github.com/funkypitt/readers-calendar-desktop && cd readers-calendar-desktop/packaging && makepkg -si`.
- Windows (`.exe`) and macOS (`.dmg`, `apple-silicon` or `intel`): from the latest release. They are unsigned: on Windows *More info* › *Run anyway*; on macOS, after the first refusal, System Settings › Privacy & Security › *Open Anyway* (macOS 15 and later; right click on the app › *Open* on macOS 14), or in a Terminal `xattr -dr com.apple.quarantine "/Applications/Readers Calendar.app"`.
- Anywhere else: `python3 readers_calendar.py` with PyQt5, requests and python-dateutil installed.

## Build

`packaging/build-deb.sh` builds the .deb. The Windows and macOS binaries are built by GitHub Actions
at every `v*` tag.

## Crédits / Credits

© 2026 Pierre Gallaz. Développé avec [Claude Code](https://claude.com/claude-code) (Anthropic).
Licence MIT, voir `LICENSE`.

© 2026 Pierre Gallaz. Developed with [Claude Code](https://claude.com/claude-code) (Anthropic).
MIT licence, see `LICENSE`.
