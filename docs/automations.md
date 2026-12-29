# Automations

An automation is: *when* something happens, run these *steps*. Make them in the app under **Automation > New automation**. systemd runs them, so they also work when the app is closed, as long as you are signed in to the computer.

## When

| Choice | Notes |
|---|---|
| At a time | On the days you choose. If the computer was off, it runs when you are back |
| Every few hours | 1, 2, 3, 4, 6, 8 or 12, counted from midnight |
| When something new arrives | A film in Radarr or episodes in Sonarr. Checked every 10 minutes; it waits until 5 minutes have passed since the last arrival, so a season counts once. Better versions of a film you have count too |
| When a server stops answering | After two checks, 5 minutes apart. It runs once, and again only after the server has answered in between. A server you stopped yourself counts too |
| When you sign in | Two minutes later |

**Wait until nobody watches a channel** holds the steps back for 6 hours at most; then that run fails. *Run now* does not wait.

## Steps
They run one after the other. When one fails, the rest is skipped and a message on the desktop says why.

- **Run a task:** everything on the Tasks page except Setup, and *Build*, *New clips* and *Draw cards* for your channels. Your own buttons from `catalog.local.json` are there too. A task that normally asks a question asks it when you save, not when it runs.
- **Start, stop or restart a server**
- **Show a message.** `{new}` becomes the titles that arrived.
- **Wait** some minutes

## Examples
- *New film arrives* → Show new titles to Tunarr → Build `movie-night` → message "Now on TV: {new}". Tick *Wait until nobody watches*, because Build makes a new schedule. A channel with `"only_listed": true` never takes new films.
- *Jellyfin stops answering* → Restart Jellyfin → message "Jellyfin was restarted".
- *Every Sunday at 04:00* → Build `saturday-cartoons`, so its 30 days never run out.

## Files and commands
`config/automations.json` has the settings, `cache/automations/` the last output of each. The timers are `babylon-auto-NAME.timer`.

    scripts/automation.py list        # all of them, as JSON
    scripts/automation.py run NAME    # now
    scripts/automation.py sync        # write the timers again, after moving the folder or restoring a backup
