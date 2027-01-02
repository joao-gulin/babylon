<p align="center"><img src="docs/images/logo.svg" width="72" alt=""></p>
<h1 align="center">Babylon</h1>
<p align="center">A desktop app for running your own TV station at home.<br>Every show and film you have, on channels you design.</p>

Babylon is a **Linux desktop app**, written in Rust with [Tauri](https://tauri.app). It installs, watches and controls a set of
well-known open source servers that run in Docker on your computer, and adds what they lack: one place to see everything,
live logs, and a builder for real TV channels with schedules, ad breaks, bumps and "tonight" cards.

The name comes from Jorge Luis Borges' story *The Library of Babel*, a library that holds every possible book, and from the city its tower stood in.

> **Status: early (0.2).** It runs one real installation, on Arch Linux with AMD and NVIDIA graphics. The first-time setup and the transfer of existing servers
> were tested in an isolated Docker, but **not yet on a separate clean computer**. If you try it, please open an issue and say how it went.

![The dashboard](docs/images/dashboard.png)

## Contents
- [What the app does](#what-the-app-does)
- [How it fits together](#how-it-fits-together)
- [What you need](#what-you-need)
- [Install](#install)
- [First-time setup](#first-time-setup)
- [Using the app](#using-the-app)
- [Your first channel](#your-first-channel)
- [The TV guide](#the-tv-guide)
- [Watch on a TV](#watch-on-a-tv)
- [When something goes wrong](#when-something-goes-wrong)
- [Backups, updates, uninstall](#backups-updates-uninstall)
- [Settings](#settings)
- [Security](#security)
- [For developers](#for-developers)
- [Legal and licence](#legal-and-licence)

## What the app does

| Page | What you do there |
|---|---|
| **Dashboard** | See processor and memory use of every container, heat, disk, battery, graphics card, and how many people are watching. Start, stop and restart containers |
| **Channels** | A TV guide of every Tunarr channel: what is on, who is watching, watch or stop it. Also design channels: which shows or films, how often, at what time of the day or year, when the breaks come and what fills them |
| **Library** | Search for films and shows, request them, follow requests and downloads, and see what you have and what is missing |
| **Needs attention** | Films no channel can show, missing dubs, files that are another film, and stuck downloads, each with a button to repair it, and one for all films with the wrong sound. The tab appears at the top, in red, only when there is something new; what you looked at before stays reachable from the Dashboard |
| **Automation** | Make your own: when a film arrives, at a time, or when a server stops answering, run the steps you choose ([docs/automations.md](docs/automations.md)). Also turn the included nightly and weekly jobs on or off |
| **Indexers** | The sites Prowlarr searches: add one from its catalogue of over 600, test, change, turn off or delete |
| **Logs** | Live terminals that follow the containers side by side. Errors are red and counted |
| **Setup** | Check what is missing, enter your settings, configure the servers, look up the passwords |
| **Pages** | Open Jellyfin, Tunarr, Seerr, Sonarr, Radarr, Prowlarr and Decypharr, each in its own app window |

## How it fits together

    You ask for a film          Seerr
                                  |
    It is searched for          Sonarr (shows), Radarr (films)  <-  Prowlarr (indexers)
                                  |                                   ^ FlareSolverr or Trawl
    It goes to your debrid      Decypharr
                                  |
    It appears as a file        /srv/media  (Decypharr shows your debrid files here)
                                  |
    It joins your library       Jellyfin  ------------------->  phones, TVs, browsers
                                  |
    It goes on a channel        Tunarr  <-  Babylon's channel builder
                                  |
    You watch TV                Jellyfin Live TV, or any IPTV app

| Server | Job | Address |
|---|---|---|
| [Jellyfin](https://jellyfin.org) | Library and player | `http://localhost:8096` |
| [Tunarr](https://tunarr.com) | TV channels and the guide | `http://localhost:8000` |
| [Seerr](https://github.com/seerr-team/seerr) | Requests | `http://localhost:5055` |
| [Sonarr](https://sonarr.tv) / [Radarr](https://radarr.video) | Find shows / films | `http://localhost:8989` / `:7878` |
| [Prowlarr](https://prowlarr.com) | Indexers for both | `http://localhost:9696` |
| [Decypharr](https://github.com/sirrobot01/decypharr) | Sends downloads to your debrid services and shows their files | `http://localhost:8282` |
| [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr), [Trawl](https://github.com/germondai/trawl) | Pass Cloudflare checks for Prowlarr | no page |

The app is only the control panel. The servers keep running when you close it.

## What you need
- **Linux with systemd**, on a 64-bit Intel or AMD processor
- **Docker** with the **Compose** plugin. Babylon installs them if they are missing (tested on Arch, Debian, Ubuntu and Fedora)
- **A graphics chip that can encode video.** Check that `ls /dev/dri` lists a `renderD...` file. Almost every Intel or AMD chip from the last ten years works. An NVIDIA card is optional; install its driver first
- **An account at a debrid service**, and its API key: [TorBox](https://torbox.app), [Real-Debrid](https://real-debrid.com), [AllDebrid](https://alldebrid.com), [Premiumize](https://www.premiumize.me) or [Debrid-Link](https://debrid-link.com). You can use several side by side. Only TorBox has been tested with a real account so far; for the others, please open an issue and say how it went
- **`git`, Python 3, `curl`, `jq`, `ffmpeg` and `fontconfig`** for the scripts, and `ufw` if you want the setup to open the firewall
- About 8 GB of memory (16 GB is comfortable), and 10 GB of disk space for the servers and their settings. Films stay at the debrid service

On Arch:

    sudo pacman -S git python curl jq ffmpeg fontconfig

On Debian and Ubuntu:

    sudo apt install git python3 curl jq ffmpeg fontconfig

## Install

### 1. Get the project
Put it where it can stay: the servers keep their settings in this folder. The app finds it by itself in your home folder.

    git clone https://github.com/joao-gulin/babylon.git ~/babylon
    cd ~/babylon

### 2. Get the app
**Ready-made:** take the `.deb` (Debian, Ubuntu), `.rpm` (Fedora) or `.AppImage` from the [latest release](https://github.com/joao-gulin/babylon/releases/latest), for computers with an Intel or AMD processor (x86-64). You still need the project folder from step 1: if it is not `~/babylon`, the app asks where it is. When you update one, update the other.

**Or build it yourself.** You need a current stable [Rust](https://rustup.rs) (tested with 1.101) and the libraries that Tauri uses:

    # Arch
    sudo pacman -S --needed base-devel webkit2gtk-4.1 librsvg
    # Debian, Ubuntu
    sudo apt install build-essential libwebkit2gtk-4.1-dev librsvg2-dev libssl-dev

Then build and start it:

    cd app/src-tauri
    cargo build --release --features tauri/custom-protocol
    ./target/release/babylon

The app looks for the project in the folder it was started from, the ones above it, and `~/babylon`. If it finds none, it asks.

To make a .deb, .rpm or AppImage, you also need Node.js: `cd app && npx @tauri-apps/cli@2 build`.

## First-time setup
![The first steps](docs/images/first-steps.png)

The first time, the app says in a few words what it does, and shows **Start here** and nothing else. Each step opens when the one before it is finished, and the other parts of the app appear when you can use them:

1. **Prepare this computer.** Installs Docker and the small programs from the list above if you do not have them, makes `/srv/media`, lets your account use Docker, and opens ports 8096 and 8000 for your home network if you use `ufw`. It asks for your password.
2. **Connect a debrid service.** Paste its API key. Babylon checks the key with the service first.
3. **Install the servers.** This finds your time zone and graphics chip, downloads the servers, makes the accounts and passwords, and connects everything. Servers you already have can come along, see below.
4. **Add an indexer.** Without one, nothing can be found.
5. **Add your first film or show** in the Library.
6. **Make a TV channel** from what you have. Optional.

**Show me around** at the bottom left is a short tour of every page; after the last step the Dashboard offers it too. **Find** (Ctrl K) leads to any page, setting, job or channel.

Everything else is under **Setup**: more services, the graphics device, the timers, and the passwords that were made. If you know your way around, *Skip the guide* shows it all at once.

### Bringing servers you already have
Step 3 lists the Jellyfin, Sonarr, Radarr, Prowlarr and Seerr (also Jellyseerr) containers on this computer. For the ones you choose:

- Settings, users, libraries and history are **copied**. Media folders stay where they are and keep their names, and the login of Sonarr and Radarr stays the same.
- The old containers are **stopped, not deleted**, and no longer start by themselves. If any step fails, everything goes back and they run again.
- *Undo the transfer* under Setup starts the old ones again and moves Babylon's copies to `backups/`.
- Jellyfin needs the login of an administrator, and must be version 10.10.7 or later. A version before 12 is upgraded in the copy; added plugins are set aside in `plugins.before-babylon`, as Jellyfin advises.

What cannot come along: servers installed without Docker, versions newer than Babylon's, data in a separate Postgres database, and Overseerr with Plex. If you do not transfer a server that uses the same port, stop it first; the installation tells you which one. If another program starts your old containers, such as `docker compose up` in their own folder, they will fight over the ports.

Without the app, the same steps are:

    cp .env.example .env && chmod 600 .env      # then add the key of your debrid service
    sudo bash scripts/setup-root.sh
    scripts/import-containers.py find           # servers you already have; see the top of the file for taking them over
    scripts/setup-all.sh

**Intel graphics, installed with version 0.2.1 or older?** That version gave Tunarr AMD's driver, so channels probably do not play. Update the project folder, then run `python3 scripts/setup-tunarr.py` in it once: it finds the right driver and encodes a test picture. It also puts the bitrate and sound of that encoding profile back to the defaults. Your channels stay as they are.

**NVIDIA card.** If your computer has one and its driver runs, steps 1 and 3 set it up: they install [nvidia-container-toolkit](https://github.com/NVIDIA/nvidia-container-toolkit), lend the card to Tunarr, encode a test picture and add the profile *TV 1080p NVIDIA*. On an installation you already have, the app offers this once, and it stays under **Setup** (or run `scripts/setup-nvidia.py on`). Then choose that profile for a channel under **Channels**. With no AMD or Intel graphics beside it, all channels use the card by themselves. Babylon never installs the driver. The installation was tested on Arch, Debian, Ubuntu and Fedora; openSUSE is untested. If you have your own `compose.override.yaml`, it is left alone: copy the lines from `compose.nvidia.example.yaml` yourself.

## Using the app

### Dashboard
"CPU" counts one processor core as 100%, so a busy Tunarr can show 200%. Point at a line to see the value at that moment.
Before stopping something that would interrupt viewers, the app tells you how many are watching.

### Logs
![Live logs](docs/images/logs.png)

- Press a container's name to open or close its terminal. The app remembers your choice.
- Errors are red and warnings yellow. The red number on a button counts the errors since you opened it.
- **Only problems** hides everything else. The search box shows only lines with your text.
- **Pause** holds the picture still while you read; nothing is lost. Scroll up and it stops following; scroll to the end and it continues.
- When a container stops, its terminal says so and waits for it to come back.
- **Copy** takes the shown lines, for a bug report. **Logs can hold keys, addresses and titles: read them before you post them.**

### Run something once
At the bottom of **Automation** are the included scripts, to start by hand: backup, health check, adding shows, preparing commercials. Each card says what it does. Tasks that interrupt viewers or replace something ask first. **Stop** ends a task and everything it started.
Closing the app also stops running tasks, but not the servers or the timers.

### Library: asking for a show or film
![The Library page](docs/images/library.png)

- **Discover** shows what is popular and what comes out soon, or searches for a title. Labels on the posters say what you already have. Green ones are what you asked for.
- Open a title and press **Request**. For a show, choose the seasons. **Video quality** lists the quality profiles of Sonarr and Radarr, and *Standard* is the one set in Seerr. They keep one quality for each title, so choosing another for a show you already have changes the whole show.
- **Whole seasons first:** a show is searched season by season, because one season pack is faster than many episodes. Turn on **Automation > Search missing episodes one by one** for the rest: every 15 minutes it searches the episodes that no season search brought, 10 at a time.
- It is then searched for, added to your debrid service, and shown in Jellyfin. A film that is not out yet stays on the list until it is.
- **Popups** in the top right corner show what Sonarr and Radarr are doing now: blue is searching, purple downloading, turquoise adding to the library, green done, grey waiting and red a problem. Click one, or press **Follow** on a title, to see every season: which sites are searched, how many releases are compared, which one was chosen, and what went wrong.
- **Requests** lists all requests and where they are. You can approve, decline, try again or delete one. Deleting removes only the request, never files.

- **Downloads** shows what Sonarr and Radarr are fetching, how far it is, and why something is stuck. *Try another* deletes a download, blocks that release and looks for a different one. *Remove* deletes the download only; the title stays wanted, so it can be found again later. Both ask first. A download that has received nothing for 15 minutes is marked, because often nobody shares that release any more.
- **My library** lists every film and show, with filters for what is missing or not out yet. Open a title to search again for what is missing. **Calendar** shows what comes out in the next 90 days.

![The Downloads tab](docs/images/downloads.png)

Requests go through Seerr, so those made there and here are the same. People without this app can keep using Seerr, signing in with their Jellyfin account.
Seerr looks at your library once a night, so a title can say "On its way" for some hours after it has arrived.

If it is at your debrid service already, use *Preview a show from your debrid files* and then *Add a show from your debrid files* under **Automation > Run something once**. New files can take 10 minutes to appear.

### Subtitles, optional
Under **Setup > Subtitles** you connect an account of OpenSubtitles.com and choose the languages. Babylon then gets subtitles for the films and shows you have, what is on a channel soonest first. How channels show them: [docs/channels.md](docs/channels.md#subtitles). Many were made for another release and come too early or too late. When the video has a subtitle inside, in any language, Babylon puts the new one in time with it. For that it reads an episode whole and five minutes of a film, one title at a time.

**Listen for subtitles**, a built-in job under **Automation**, goes further. A title without a separate subtitle gets a copy of the one inside the video. Without one there, Whisper listens to the sound on your own computer and makes a subtitle in the spoken language, or in English when you did not choose that language. One that Babylon got in the spoken language gets back the words it left out. Listening needs a graphics chip with about 2 GB of free memory. See [docs/channels.md](docs/channels.md#subtitles-from-the-video).

### Save data, experimental
**Setup > Experimental > Save data** is for weak Wi-Fi, and to spare the disk. Every encoding profile in Tunarr goes down to 720p and 4 Mbit/s at most. It hardly helps the processor, because a graphics chip encodes 1080p with about the same work. Turning it off puts back what it changed, except what you changed yourself in the meantime.

### Other sources, all optional
Under **Setup > Other sources**:

- **qBittorrent with Mullvad** downloads to your own disk. Paste the WireGuard file from your Mullvad account. qBittorrent shares the network of the VPN container ([gluetun](https://github.com/qdm12/gluetun)) and has none of its own, so without the VPN it has no internet. Before connecting it to Sonarr and Radarr, Babylon checks that it really appears behind Mullvad. Decypharr stays first; qBittorrent is used when Decypharr is not available. It stops sharing a file at ratio 1 or after two days.
- **Usenet** streams through Decypharr. It needs a paid provider, and Usenet indexers under Indexers. **Not yet tested with a real provider:** please open an issue and say how it went.
- **A drive on your home network** (NAS or another computer) with your own films and shows, through SMB or NFS. It is connected read-only as `/srv/media/nas/NAME` and added to Jellyfin's Movies and Shows. When it is off, it is tried again every 2 minutes. This needs `cifs-utils` or `nfs-utils`, and your password. NFS is not yet tested.

### Several debrid services
Under **Setup > Debrid services** you can connect, change or disconnect a service at any time, and see until when it is paid. Decypharr restarts for each change, so anything playing from it stops for a moment. After disconnecting a service, films and shows that only it has stop playing until you connect it again.

### Indexers: where to search
![The Indexers page](docs/images/indexers.png)

Indexers are the sites Prowlarr searches. Sonarr and Radarr get every change by themselves.

- Search the catalogue and press **Add**. Public sites need no account; for the others, fill in what the site gives its members.
- **Test and save** visits the site first. If the site checks your browser (Cloudflare), Babylon finds out which helper gets through, FlareSolverr or Trawl, and sets it. You never add tags yourself. **Save anyway** skips the test.
- **Test** does the same for an indexer you already have: if its helper stopped working, it tries the other one. Indexers added on Prowlarr's own page are repaired when you open this page. To choose a helper yourself, see *More settings* in the form.
- FlareSolverr opens a browser for each visit, which is heavy. A site that needs it is only searched and not asked every 15 minutes for what is new, as long as your other sites tell that for films and for shows. What only such a site has does not come by itself: search for it. In Prowlarr this is the profile *Searches only (Babylon)*; an indexer to which you gave a profile of your own keeps it.
- A label says when many searches fail or when Prowlarr paused a site after errors.

Use only sites and files you have the right to use.

## Your first channel
![The channel editor](docs/images/channels.png)

1. Have some shows or films in Jellyfin, and let Tunarr find them (it scans every few hours; to do it now, use the scan button in Tunarr's settings).
2. In **Channels**, type a name such as `saturday-cartoons`, choose *Shows* or *Films*, and press **Create**.
3. Add shows to a group. With several groups, each gets its share of the airtime. For films, choose genres and years.
4. Save, then press **Preview** to see what would be on the channel.
5. Press **Build**. The channel is now in Tunarr with a schedule for 30 days.
6. Under the **…** button of the channel, press **Draw cards** for simple "Back in a moment", "We're back" and "Tonight" cards, then **New clips**.
7. To add ads, promos and bumps, put `.mp4` files in `/srv/media/channels/NAME/ads`, `promos` and `bumps`, and press **New clips**.

A break then runs like on real TV: *back in a moment*, *tonight*, ads and promos, *we're back*.

**[docs/channels.md](docs/channels.md)** explains every setting, your own card backgrounds, commercials from the Internet Archive, and the command line.

## The TV guide
![The TV guide](docs/images/guide.png)

**Channels > On air** shows every channel in Tunarr, also those not made in Babylon. To change one of those, press **Edit in Babylon** under *Your channels*. **Later** moves three hours ahead. Click a programme to read about it.

- **Watch** opens the channel in mpv, VLC or Celluloid, whichever is installed.
- **Stop** ends the encoding of a channel, and asks first when somebody is watching. "Running for nobody" means the last viewer left and Tunarr has not stopped yet. It also helps when a channel keeps showing an error screen.

## Watch on a TV
Use this computer's address in place of `COMPUTER`; `ip -4 addr` shows it.

- **Jellyfin app:** connect to `http://COMPUTER:8096`. The channels are under Live TV.
- **Any IPTV app** (UHF, TiviMate, VLC and others): playlist `http://COMPUTER:8000/api/channels.m3u`, guide `http://COMPUTER:8000/api/xmltv.xml`.

IPTV apps keep an old guide for a while. After rebuilding a channel, refresh the playlist in the app.

## Coming from version 0.1.0
That version showed TorBox files with rclone in `/srv/media/torbox`. Decypharr's folder has them too, so rclone is gone:

    scripts/move-torbox-links.py            # preview
    scripts/move-torbox-links.py --apply    # move the links; prints how to undo it
    docker rm -f tv-rclone

## When something goes wrong
Start with **Automation > Run something once > Everyday > Health check**, then open **Logs** for the server that looks wrong.

| What you see | What to do |
|---|---|
| "Docker works without sudo" stays red | Log out and in after *System setup*. Check with `docker ps` |
| The app shows no containers | The project folder under Setup must be the one the containers were started from |
| A container restarts all the time | Read its log. Most often a port is taken or a folder belongs to another user: compare `PUID` and `PGID` in `.env` with `id` |
| `/srv/media/decypharr/__all__` is empty | Look at Debrid services under Setup, then restart Decypharr and read its log |
| Films are listed but do not play | Decypharr must be running: the library links to its files |
| A channel shows an error screen | Follow Tunarr's log while you open the channel. "No device" or "vaapi" means the wrong graphics device: change it under Setup, then in Tunarr's encoding profile. A channel can keep the error screen until everyone has left it |
| HDR films look grey, or fail | `TUNARR_TONEMAP_ENABLED` in `compose.yaml` converts the colours. On AMD that conversion can fail: use an NVIDIA profile for channels with HDR films, or leave those films out |
| Picture stutters | See if the processor is hot or full on the dashboard. Each channel that is being watched is one more video to encode |
| "Tunarr sees 3 of the 5 clips" | A clip is damaged, or the scan is still busy. Play the clips, then try again |
| A show is "SKIPPED, not in the library" | The name must be exactly as in Jellyfin. The channel editor suggests the names |
| The guide on the TV is wrong | Refresh the playlist in the TV app |

Still stuck? Open an issue with the output of the health check and the lines from the log. Take out keys and addresses first.

## Backups, updates, uninstall
- **Backup:** *Back up settings* under **Automation > Run something once**, or the weekly timer. It pauses the servers for some seconds. Copies are in `backups/`, and **contain your keys and passwords**.
- **Restore:** `docker compose down`, unpack the archive over the project folder (`tar --zstd -xf backups/NAME.tar.zst`), then `docker compose up -d`.
- **Update the servers:** change the version numbers in `compose.yaml`, then run *Start everything*. Make a backup first, and read the server's release notes.
- **Update Babylon:** `git pull`, then build again. Your own files are not touched: git ignores them.
- **Uninstall:** `docker compose down`, delete your automations in the app, remove the timers (`systemctl --user disable --now tv-backup.timer babylon-tonight.timer babylon-repair.timer babylon-subtitles.timer babylon-listen.timer babylon-episodes.timer`), then delete the project folder and `/srv/media`. This deletes your settings and clips.

## Use it from an AI assistant
Babylon is also an MCP server, so Claude and other assistants can check on your station, request titles, and design channels and automations. **[docs/mcp.md](docs/mcp.md)** shows how to connect it, and what it can and cannot do.

## Settings
**`.env`** (written by Setup, private):

| Name | Meaning |
|---|---|
| `TORBOX_API_KEY`, `REALDEBRID_API_KEY`, `ALLDEBRID_API_KEY`, `PREMIUMIZE_API_KEY`, `DEBRIDLINK_API_KEY` | Your debrid keys, at least one. Setup writes them; after the first start, change them there and not here |
| `TZ` | Time zone, such as `Europe/Lisbon` |
| `PUID`, `PGID` | The user and group that own the files: `id -u`, `id -g` |
| `RENDER_DEVICE`, `RENDER_GID` | The graphics device, and the group that may use it |

**Your own files**, all ignored by git:

| File | Use |
|---|---|
| `channels/NAME.json` | Your channels |
| `catalog.local.json` | Your own buttons and pages in the app |
| `compose.override.yaml` | Your own changes to the containers |
| `config/automations.json` | Your automations. The app writes it |
| `config/movies.json` | Films to link by hand: `{"Title (Year)": "path inside /srv/media/decypharr/__all__"}` |

**A button for your own script.** Make `catalog.local.json`; no rebuild is needed, only a restart of the app:

    {
      "tasks": [{
        "id": "hello", "group": "Mine", "name": "Say hello", "about": "Greets someone.",
        "command": ["scripts/hello.sh", "{who}"],
        "fields": [{ "id": "who", "label": "Who", "default": "world" }],
        "confirm": "Say it now?"
      }]
    }

`services` and `timers` work the same way; `catalog.json` has examples of both. An entry with the same `id` as a public one replaces it.

The containers and the backup timer have names that start with `tv-`.

## Security
- **Keep it at home.** Tunarr has no password, so anyone who reaches port 8000 controls it. Do not open these ports to the internet. For watching away from home, use a VPN such as WireGuard or Tailscale.
- *System setup* gives your account access to Docker. That is as powerful as administrator access.
- `.env`, `config/` and `backups/` hold your keys and passwords. Never share them.
- Pages such as Sonarr open in windows that cannot use the app's commands, so a bad page cannot control Docker. What you type into a task goes to the script as one argument, never to a shell.
- The app runs what `catalog.json` and `catalog.local.json` list. Read a change to them as you would read a script.
- Babylon has no tracking and no server of its own. The Library page loads posters under Discover and Requests, and in a title's window, from [TMDB](https://www.themoviedb.org), so TMDB sees your address and which posters are shown, as with Seerr's own page. Downloads and My library use the pictures Sonarr and Radarr already keep on your computer. The servers contact the services they need.
- The app reads the keys of Seerr, Sonarr, Radarr and Prowlarr from `config/` and uses each only to talk to that service. The page never gets them, nor the passwords saved for indexers. Your Mullvad key is in `.env`, and the password of a network drive in `/etc/babylon`, readable only by the administrator.

## For developers

    app/ui/                 the page: plain HTML, CSS and JavaScript, no packages
    app/src-tauri/src/      main.rs (commands), arr.rs (Sonarr and Radarr), catalog.rs, channels.rs, debrid.rs, extras.rs, mcp.rs (for AI assistants), prowlarr.rs, seerr.rs, settings.rs, system.rs, tunarr.rs
    app/src-tauri/capabilities/   which window may use which command
    catalog.json            services, tasks and timers the app shows
    channels/examples/      starting points for new channels
    scripts/                everything the buttons do; each also works on its own
    systemd/                timer templates
    compose.yaml            the servers

Tests:

    cd app/src-tauri && cargo test
    python3 -m unittest discover tests

A new command needs three entries: the function in `main.rs`, its name in `build.rs`, and its permission in `capabilities/main.json`.
Never add the `svc-*` windows to a capability, and never show a server's page in an iframe: on Linux, Tauri cannot tell an iframe from the page around it.

Run `scripts/check-public.sh` before you commit. It looks for keys, media files and home addresses.
To try `scripts/channel.py` safely, start a second Tunarr and point `TUNARR_URL` at it.

Bug reports and pull requests are welcome, above all from people who tried the setup on another system.

## Legal and licence
Babylon has the [MIT licence](LICENSE). It contains no films, shows, music, logos or fonts.
One optional task downloads old TV commercials from the Internet Archive.
Only use media that you have the right to use, and follow the terms of the services you connect. Babylon is not affiliated with any of the projects or services named here.
This product uses the TMDB API (through Seerr) but is not endorsed or certified by TMDB.
