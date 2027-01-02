# Channels

A channel is one file: `channels/NAME.json`. The app's **Channels** page edits it, and `scripts/channel.py` turns it into a Tunarr channel. Both use the same file, so you can switch between them.

## Commands

    scripts/channel.py library                    # shows, genres and encoding profiles you can use
    scripts/channel.py new saturday-cartoons      # or: new movie-night movies 12
    scripts/channel.py preview saturday-cartoons  # changes nothing
    scripts/channel.py build saturday-cartoons    # makes the channel, or a new schedule
    scripts/channel.py cards saturday-cartoons    # draws the break and tonight cards
    scripts/channel.py clips saturday-cartoons    # new clips; every programme keeps its time
    scripts/channel.py tonight all                # what the nightly timer runs
    scripts/channel.py look saturday-cartoons     # name, number, logo, sound and encoding; the schedule stays
    scripts/channel.py adopt 5                    # a settings file for a channel that is in Tunarr already
    scripts/channel.py restore old-channel        # an adopted channel as it was before
    scripts/channel.py scan                       # let Tunarr read new shows and films
    scripts/channel.py remove saturday-cartoons   # out of Tunarr; your files stay

**Build** makes a new schedule and replaces changes made in Tunarr's schedule editor. **Clips** does not move programmes. Build again when the library has new shows or films, or the 30 days are nearly over.

## Channels from before Babylon
The **Channels** page also lists the channels in Tunarr that have no settings file. **Edit in Babylon** (`adopt`) writes one from what Tunarr has: its shows with their share of the airtime or its list of films, the breaks, the clip folders, languages and encoding. Nothing changes in Tunarr yet. The output says what Babylon cannot copy, such as fixed hours.

- **Apply look** (under the **…** button, like the other steps you seldom need) changes the name, number, logo, sound and encoding. Every programme keeps its time.
- **Build** makes a new schedule from the file, like for any other channel.
- **Put back** undoes both. Before its first change, Babylon keeps the channel and its schedule in `backups/channels/`. The programmes come back; Tunarr's schedule editor starts empty.

`tunarr_id` in the file ties it to the channel, so you can change the name and the number. The logo stays as it is until you give another one.

## A channel with shows

    {
      "name": "Saturday Cartoons",
      "number": 10,
      "kind": "shows",
      "groups": [
        { "name": "Comedy", "share": 70, "shows": ["First Show", "Second Show"] },
        { "name": "Adventure", "share": 30, "shows": ["Third Show"] }
      ],
      "order": "shuffle",
      "start_every_minutes": 30
    }

- `share` is a group's part of the airtime. 70 and 30 is the same as 7 and 3. Inside a group, shows with more episodes air more often.
- `order`: `shuffle` for random episodes, `next` for the order of the show.
- `start_every_minutes`: programmes start on these times. Short episodes share a slot: two of 11 minutes fill a half hour.
- Names are as in Jellyfin; capitals do not matter. Shows without episodes are skipped, and the output says so.

## A channel with films

    {
      "name": "Movie Night",
      "number": 11,
      "kind": "movies",
      "movies": {
        "genres": ["Comedy", "Family"],
        "without_genres": ["Horror"],
        "years": [1980, 2026],
        "include": ["A Film That Must Be There"],
        "exclude": ["A Film That Must Not"]
      },
      "start_every_minutes": 10
    }

A film needs one of `genres` (an empty list means all), none of `without_genres`, and a year in the range. `include` goes past those rules, and `exclude` past everything. Two films with the same title? Write the year: `"A Film (1999)"`. With `"only_listed": true` the channel has the films in `include` and no others.

### A film comes back too soon
`"repeat_after_hours": 72` puts the films in such an order that one comes back after 72 hours at the earliest. It also counts what was on before you pressed Build. With too few films Babylon gets as close as it can, and the output says how close. With 0, or without it, Babylon still tries to keep three hours.

### An episode comes back too soon
The same setting works for a channel with shows and `"order": "shuffle"`. Every programme keeps its time; one that would come back too soon gets another episode of the same show, or another show of the same group when that show has none left. So a show with few episodes is on a little less often. The breaks take up the difference in length. After changing the number, `scripts/channel.py spread NAME` applies it to the schedule that is on, from an hour ahead, without making a new one.

### Every film on one channel
Channels with `rules` share the films between them, so no film is on two of them. A film goes to the channel that has it in `include`; otherwise to the first rule that fits, lowest `order` first. Example for three channels:

    "movies": { "rules": [{ "order": 1, "new_releases": 20 }], "without_4k_hdr": true }
    "movies": { "rules": [{ "order": 2, "without_languages": ["English"] }, { "order": 4, "years": [0, 1990] }] }
    "movies": { "rules": [{ "order": 3, "genres": ["Comedy"], "without_genres": ["Horror"] }, { "order": 5 }] }

A rule fits when everything in it is true. A rule with only an `order` takes what is left. A channel can have more than one.

| In a rule | Meaning |
|---|---|
| `genres`, `all_genres`, `without_genres` | One of these, all of these, none of these |
| `years` | From and to |
| `new_releases` | Films of this year. Last year's stay until there are this many new ones, so the channel is not empty in January |
| `languages`, `without_languages` | The original language, in English words: `"Korean"`. From Radarr |
| `audio` | The file has sound in this language: `"por"` |
| `keywords` | About one of these: `"christmas"`. TMDB's keywords, from Radarr |
| `votes` | At least this many votes on TMDB, a sign of how popular a film is. From Radarr |

- `exclude` keeps a film off this channel; the next rule that fits gets it. `only_listed`, and `genres` and `years` outside the rules, do nothing here.
- `"without_4k_hdr": true` keeps out films that are heavy to convert.
- Films with only a foreign dub (neither the original language nor the first `audio` language of a channel) are left out.
- The output of Preview lists the films that are on no channel, and why.
- After changing the rules, build all channels that share. New films join when you press Build or Plan ahead; an automation can do that every week.
- What a file sounds and looks like comes from Jellyfin, so let Jellyfin scan new films first.

### What is on when
A film channel can have a `programme`. The app has a form for it, and shows at once which films fit:

    "programme": [
      { "name": "Christmas", "dates": ["12-01", "12-31"], "keywords": ["christmas"], "only": true },
      { "name": "Space marathon", "dates": ["2027-01-16", "2027-01-16"], "from": "14:00", "to": "18:00", "titles": ["Part One", "Part Two"], "in_order": true },
      { "name": "Cartoons", "from": "06:00", "to": "12:00", "genres": ["Animation"] },
      { "name": "Big film", "from": "21:00", "to": "21:40", "votes": 5000 },
      { "name": "Horror", "days": ["fri", "sat"], "from": "23:00", "to": "04:00", "genres": ["Horror"] }
    ]

| Word | Meaning |
|---|---|
| `from`, `to` | Films that **start** between these times. After midnight still belongs to the day before |
| `days` | `mon` to `sun` |
| `dates` | Month and day for every year, or a full date for once |
| `titles`, and all words of a rule | Which films. A film in `titles` always fits |
| `only` | These films are on at no other time |
| `in_order` | A marathon: the titles one after the other. They stay off the channel before it, for as long as `repeat_after_hours` |

The first item that fits the moment and has a film ready goes first, so put special days at the top. When its films were all on a short time ago, another film comes. Babylon chooses films that end close to the moment the next item begins, so a big film at nine can start some minutes later.

### Holidays
`"holidays": true` lets a film channel celebrate by itself:

| Holiday | When | Which films |
|---|---|---|
| New Year | December 31 and January 1 | New Year's Eve in TMDB's keywords |
| Valentine's Day | February 14 | Romance |
| Easter | Good Friday to Easter Monday, worked out for every year | Easter and the story of Jesus in the keywords |
| Children's Day | June 1, from 06:00 to 21:00 | Family films and animation, without the violent ones |
| Halloween | October 25 to 31, from 18:00 to 05:00 | Horror, and Halloween in the keywords |
| Christmas | December | Christmas in the keywords. These films are on at no other time, except at Halloween or Valentine's Day when they belong there too |

- New films join by themselves at the next Build or Plan ahead.
- A holiday waits until your library has 5 films for it. Babylon tells you when one begins to count. `"enough"` in `config/holidays.json` changes the number.
- A wrong film? Press it under **Channels > Holidays**. That is remembered, for all channels.
- Holidays go before the rest of the programme, but after a marathon.

### Build or Plan ahead
**Build** makes the whole schedule again, from now. **Plan ahead** (`channel.py continue NAME`) keeps the coming three days as they are and plans up to 30 days after them, with new films and changed settings. Players keep a copy of the guide, and it stays right this way. Use it for a weekly automation. Without either, the schedule starts again from its beginning after 30 days, and its times of day no longer fit. Both are for film channels; a channel with shows has only Build.

Both end with a line that compares the schedule before and after, and with anything that looks wrong. `channel.py check` does the same for every channel, at any time: films that come back too soon or are on two channels, wrong start times, long breaks, and programmes whose file is gone. It changes nothing.

### When a file is replaced
A better file for a film or an episode is a new title to Jellyfin and Tunarr, while the schedules still have the old one, which shows an error screen. `channel.py repair` puts the new file in its place on every channel. Start times stay; the break takes the difference when the new version is a little longer or shorter. The timer **Put replaced files on the channels** (Automation) does it every 15 minutes, and Plan ahead does it first. `channel.py repair try` only says what it would do.

## Breaks

    "breaks": { "per_program": 2, "minutes": 2.5, "only_over_minutes": 15 },
    "mix": { "ads": 60, "promos": 20, "bumps": 20 }

`per_program` is the number of breaks inside a programme; 0 for none. They need at least one ad, promo or bump. The time between two programmes is always filled too. `mix` is how often each kind is chosen. Inside programmes Babylon uses `ads`; `"fill": "promos"` in `breaks` chooses another kind.

Every break has this order. Parts without clips are left out, and so are parts that do not fit in a short gap:

| Part | Folder | What it is |
|---|---|---|
| 1 | `break-out` | "Back in a moment" |
| 2 | `tonight` | What is on tonight |
| 3 | `ads`, `promos`, `bumps` | Filler, until the time is up |
| 4 | `break-in` | "We're back" |

## Clips

Put `.mp4` files in `/srv/media/channels/NAME/KIND/`. H.264 video with AAC sound works best. Use one clip for each of `break-out`, `tonight` and `break-in`: only the first is shown.

Channels can share folders:

    "clips": { "ads": ["/srv/media/commercials/2000s", "/srv/media/commercials/2010s"] }

The folders must be inside `/srv/media`, because Tunarr sees nothing else.

### Old commercials
Under **Automation > Run something once > Commercials**, the app can download American TV commercials from the Internet Archive, trim them and remove doubles. You look at contact sheets in `commercials/sheets` and approve them. They end up in `/srv/media/commercials/2000s` and `2010s`; use those folders as above. Check that you may use them where you live.

## Cards

    "cards": {
      "break_out": "Back in 2 minutes",
      "break_in": "We're back",
      "tonight": "Tonight",
      "colors": ["#12305c", "#0b1220"],
      "text_color": "#ffffff",
      "background": "",
      "music": "",
      "font": "",
      "tonight_from": 19, "tonight_hours": 8, "tonight_items": 4,
      "time_format": "%H:%M"
    }

**Draw cards** makes three clips: 5 seconds for `break-out`, 4 for `break-in`, 10 for `tonight`. Without a `background` they have two colours that slowly move. A background can be a picture or a video, which is repeated when it is too short. `music` and `font` are files as well. Paths start at the project folder, or with `/`.

`tonight` reads the guide and lists the first programmes from `tonight_from` on. The timer *Nightly "tonight" cards* draws it again every day. Its length never changes, so Tunarr needs no scan. Write 12-hour times with `"time_format": "%I:%M %p"`.

**Your own cards** are always better: put your own clip in the folder, delete the drawn one, and it is left alone from then on.

## Look and sound

| Setting | Meaning |
|---|---|
| `logo` | A png shown in the corner. Also the icon, unless `icon` is given |
| `logo_position` | `top-left`, `top-right`, `bottom-left`, `bottom-right` |
| `logo_width`, `logo_opacity` | In percent. Default 10 and 60 |
| `standby` | A picture for when nothing is on |
| `break_title` | What the guide says during a long break. Default "Break" |
| `encoding` | The name of an encoding profile in Tunarr |
| `audio` | Languages, first choice first: `["jpn", "eng"]` (three letters) |
| `subtitles` | The same for subtitles. Without it there are none |
| `no_subtitles_for` | No subtitles when the programme plays in one of these languages: `["por"]`. It goes by the sound that `audio` picks, not by everything in the file |
| `picture_subtitles` | `true` also allows subtitles that are pictures. Some 10-bit films then fail in Tunarr |

## Languages of downloads
`scripts/languages.py set English Portuguese` lets Sonarr and Radarr take only releases in these languages: one with both comes first, then the first language. Others beside them count against a release. With `--original Japanese Korean`, films and shows made in those languages may also stay as they are when nothing better is found; `subtitles` above then helps on a channel. `show` prints the rule, `off` removes it, and the settings from before are in `backups/languages/`. Names of releases can be wrong, so look at a file that surprises you.

## Subtitles
A channel shows subtitles that are separate files beside the video. Those inside a video need Tunarr's "subtitle extraction", which reads every coming film whole: too much for files that come over the internet. `scripts/subtitles.py` gets separate ones from OpenSubtitles.com:

1. In the app, open **Setup > Subtitles** and press **Connect**. Enter your account of opensubtitles.com and choose up to three languages. Babylon checks the login, puts the plugin **Open Subtitles** in Jellyfin and turns the timer **Get subtitles** on. A free account gives a few downloads a day.
2. Give the channel its `subtitles` (see above), or fill them in under **Look and sound** in its editor.

Without the app: enter your login in Jellyfin's plugin, then `scripts/subtitles.py set pt-BR pt en --not-for pt` and turn the timer on. `list` shows what is missing and `try` what it would choose.

What is on a channel soonest comes first. Subtitles made by machines are left out, and so are those that do not fit the length or the speed of the video. A title without a good one is looked up again after two weeks. The channel needs `subtitles` above.

### Subtitles from the video
Many videos have a subtitle inside, which channels do not show. `scripts/listen.py` copies it to a file beside the video when it is text in one of your languages; that needs only ffmpeg. Without one it listens:

It uses [whisper.cpp](https://github.com/ggml-org/whisper.cpp) on this computer; no sound leaves it. Install `whisper-cli` and `whisper-vad-speech-segments` with support for Vulkan or CUDA (on Arch: `whisper-cpp` and `ggml-vulkan`), choose your languages under **Setup > Subtitles**, and turn on **Listen for subtitles** under **Automation**. Without a graphics chip it only copies, because the processor alone is too slow.

- **Nothing was found for a title:** it gets a new subtitle in the spoken language if that is one of yours, else one translated to English. Whisper cannot translate to other languages, so a Portuguese subtitle for an English film still has to come from OpenSubtitles.com.
- **Babylon got a subtitle in the spoken language:** words and lines that it left out come back, where Whisper is sure of them. The rest stays as it was, because Whisper is worse at slang and names. The old file goes to `backups/subtitles-before-listening/`. Files from somebody else are never changed.

It reads each video whole, one at a time, for at most 40 minutes an hour, and waits while somebody watches a channel or Jellyfin. `scripts/listen.py list` shows what it would do, and `try` listens to one title without changing anything. Whisper makes mistakes, mostly with songs, shouting and several people at once.

## Tips
- Watch the first evening with **Logs** open on Tunarr.
- Each channel that someone watches is one video to encode. Tunarr also keeps going for a moment after the last viewer leaves.
- 4K HDR films are heavy to convert. A graphics card with 4 GB of memory can run out with more than one. A 1080p version avoids it.
- Channel numbers must be free. The builder never changes a channel that has another name, unless you adopted it.
