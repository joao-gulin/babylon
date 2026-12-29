//! What Sonarr and Radarr are doing for one title, season by season: searching, comparing, downloading, adding.
//! It is put together from their running commands, their queue, their history and their log.
use crate::arr::{list, state, Arr};
use serde::Serialize;
use serde_json::Value;
use std::{collections::{BTreeMap, HashMap}, thread};

#[derive(Serialize, Debug, PartialEq)]
pub struct Activity {
    pub id: u64,
    pub title: String,
    pub busy: bool,
    pub now: String,
    pub parts: Vec<Part>,
    /// Newest first
    pub log: Vec<Line>,
}

/// A season, or the whole film
#[derive(Serialize, Debug, PartialEq)]
pub struct Part {
    pub season: Option<u64>,
    pub have: u64,
    pub want: u64,
    /// good, warn, bad, busy or empty
    pub level: &'static str,
    pub state: String,
    /// 0 to 1
    pub done: Option<f64>,
}

#[derive(Serialize, Debug, PartialEq)]
pub struct Line {
    pub at: String,
    pub level: &'static str,
    pub text: String,
}

/// One title in the corner popup
#[derive(Serialize, Debug, PartialEq)]
pub struct Work {
    pub app: &'static str,
    pub id: u64,
    pub title: String,
    /// waiting, searching, downloading, adding or problem: each has its own colour
    pub stage: &'static str,
    pub text: String,
    pub done: Option<f64>,
    pub added: String,
}

const SEARCHES: [&str; 5] = ["SeasonSearch", "SeriesSearch", "MissingEpisodeSearch", "EpisodeSearch", "MoviesSearch"];

fn active(c: &Value) -> bool {
    matches!(c["status"].as_str(), Some("queued" | "started"))
}
fn is_search(c: &Value) -> bool {
    c["name"].as_str().is_some_and(|n| SEARCHES.contains(&n))
}
fn has(v: &Value, id: u64) -> bool {
    list(v).any(|x| x.as_u64() == Some(id))
}
/// Seconds are enough to compare, and both write them the same way
fn second(t: &str) -> &str {
    t.get(..19).unwrap_or(t)
}
fn plural(n: usize, one: &str) -> String {
    format!("{n} {one}{}", if n == 1 { "" } else { "s" })
}

/// "Searching indexers for [Show : S13E02]. 6 active indexers": what is searched for, season, episode, sites
fn searched(message: &str) -> Option<(&str, Option<u64>, Option<u64>, u64)> {
    let (what, rest) = message.strip_prefix("Searching indexers for [")?.rsplit_once("]. ")?;
    let sites = rest.split(' ').next()?.parse().ok()?;
    let number = |s: &str| s.chars().take_while(char::is_ascii_digit).collect::<String>().parse().ok();
    // A title may have " : " in it too, so only the last one counts, and only before a season
    match what.rsplit_once(" : ") {
        Some((title, code)) if code.starts_with('S') => Some((title, number(&code[1..]), code.split_once('E').and_then(|(_, e)| number(e)), sites)),
        Some((title, code)) if code.starts_with(|c: char| c.is_ascii_digit()) => Some((title, None, None, sites)),
        _ => Some((what, None, None, sites)),
    }
}

/// A running search in plain words
fn step(message: &str) -> String {
    if let Some((_, _, episode, sites)) = searched(message) {
        let episode = episode.map(|e| format!(" for episode {e}")).unwrap_or_default();
        return format!("Searching {}{episode}", plural(sites as usize, "site"));
    }
    if let Some((n, all)) = message.strip_prefix("Processing release ").and_then(|r| r.split_once('/')) {
        return format!("Comparing releases, {n} of {all}");
    }
    match message.strip_prefix("Processing ").and_then(|r| r.strip_suffix(" releases")) {
        Some(n) => format!("Comparing {n} releases"),
        None => "Searching".into(),
    }
}

struct Facts<'a> {
    show: bool,
    title: &'a Value,
    commands: &'a Value,
    queue: &'a Value,
    history: &'a Value,
    episodes: &'a Value,
    log: &'a Value,
    since: &'a str,
}

fn describe(f: &Facts) -> Activity {
    let id = f.title["id"].as_u64().unwrap_or(0);
    let name = f.title["title"].as_str().unwrap_or("");
    let season_of: HashMap<u64, u64> = list(f.episodes).filter_map(|e| Some((e["id"].as_u64()?, e["seasonNumber"].as_u64()?))).collect();
    let mut lines: Vec<Line> = vec![];

    // The log, oldest first. A line without a title belongs to the search before it.
    let mut log: Vec<&Value> = list(&f.log["records"]).collect();
    log.sort_by_key(|r| r["time"].as_str().unwrap_or(""));
    let (mut ours, mut last) = (false, None);
    let mut searches: BTreeMap<u64, &str> = BTreeMap::new();
    for r in log {
        let (at, message) = (r["time"].as_str().unwrap_or(""), r["message"].as_str().unwrap_or(""));
        if second(at) < second(f.since) { continue; }
        let mut say = |level, text: String| lines.push(Line { at: at.into(), level, text });
        if let Some((what, season, episode, sites)) = searched(message) {
            ours = what == name;
            if !ours { continue; }
            last = season;
            if let Some(s) = season { searches.insert(s, at); }
            let part = match (season, episode) { (Some(s), Some(e)) => format!(" for season {s}, episode {e}"), (Some(s), None) => format!(" for season {s}"), _ => String::new() };
            say("", format!("Searching {}{part}", plural(sites as usize, "site")));
        } else if r["logger"] == "RssSyncService" {
            ours = false;
        } else if ours && message.starts_with("Processing ") {
            say("", step(message));
        } else if ours && message == "No results found" {
            say("warn", "Nothing found".into());
        } else if ours && message.starts_with("Couldn't add release") {
            let why = message.rsplit_once("queue.: ").map_or("no reason given", |x| x.1);
            // Decypharr speaks qBittorrent's language, so they call it that
            say("warn", format!("The download app did not take a release: {}", why.replace("qBittorrent", "it")));
        }
    }

    // One download has an entry for every episode
    let mut events: Vec<(String, Line, usize, Option<u64>, &Value)> = vec![];
    for h in list(f.history) {
        let (kind, at) = (h["eventType"].as_str().unwrap_or(""), h["date"].as_str().unwrap_or(""));
        if second(at) < second(f.since) || !matches!(kind, "grabbed" | "downloadFolderImported" | "downloadFailed") { continue; }
        let season = h["episodeId"].as_u64().and_then(|e| season_of.get(&e)).copied();
        let key = format!("{kind}|{}|{season:?}", h["downloadId"].as_str().unwrap_or(""));
        match events.iter_mut().find(|e| e.0 == key) {
            Some(e) => { e.2 += 1; if at > e.1.at.as_str() { e.1.at = at.into(); } }
            None => events.push((key, Line { at: at.into(), level: "", text: kind.into() }, 1, season, h)),
        }
    }
    // How the last chosen release of every season ended, if it was chosen after the last search began
    let mut ended: BTreeMap<Option<u64>, (String, String)> = BTreeMap::new();
    for (_, line, _, season, _) in &events {
        let searched = season.map_or_else(|| lines.iter().filter(|l| l.text.starts_with("Searching ")).map(|l| l.at.as_str()).max(), |s| searches.get(&s).copied());
        if searched.is_some_and(|s| second(&line.at) < second(s)) { continue; }
        let e = ended.entry(*season).or_default();
        if line.at >= e.0 { *e = (line.at.clone(), line.text.clone()); }
    }
    for (_, mut line, n, season, h) in events {
        let part = season.map(|s| format!("Season {s}: ")).unwrap_or_default();
        let start = |s: &str| if part.is_empty() { let mut c = s.chars(); c.next().map(|x| x.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default() } else { format!("{part}{s}") };
        (line.level, line.text) = match line.text.as_str() {
            "grabbed" => {
                let from = h["data"]["indexer"].as_str().map(|i| format!(", from {}", i.trim_end_matches(" (Prowlarr)"))).unwrap_or_default();
                let quality = h["quality"]["quality"]["name"].as_str().map(|q| format!(" ({q}{from})")).unwrap_or_default();
                ("", start(&format!("chosen {}{quality}", h["sourceTitle"].as_str().unwrap_or("a release"))))
            }
            "downloadFailed" => ("bad", start(&format!("download failed. {}", h["data"]["message"].as_str().unwrap_or("")))),
            _ if f.show => ("good", start(&format!("{} added to the library", plural(n, "episode")))),
            _ => ("good", "Added to the library".into()),
        };
        lines.push(line);
    }
    lines.sort_by(|a, b| b.at.cmp(&a.at));
    lines.truncate(80);

    // What runs now: season (or none for a film) -> what it does
    let mut running: BTreeMap<Option<u64>, String> = BTreeMap::new();
    let (mut whole, mut reading) = (None, false);
    for c in list(f.commands).filter(|c| active(c)) {
        let (body, message) = (&c["body"], c["message"].as_str().unwrap_or(""));
        let episode = list(&body["episodeIds"]).filter_map(Value::as_u64).find_map(|e| season_of.get(&e).copied());
        let mine = if f.show { body["seriesId"].as_u64() == Some(id) || has(&body["seriesIds"], id) || episode.is_some() } else { has(&body["movieIds"], id) };
        if !mine { continue; }
        if !is_search(c) { reading |= matches!(c["name"].as_str(), Some("RefreshSeries" | "RefreshMovie")); continue; }
        if !f.show { running.insert(None, step(message)); continue; }
        if c["status"] == "queued" {
            if let Some(s) = body["seasonNumber"].as_u64() { running.entry(Some(s)).or_insert("Waiting for its turn".into()); } else if episode.is_none() { whole.get_or_insert(""); }
            continue;
        }
        let named = body["seasonNumber"].as_u64().or(episode);
        if named.is_none() { whole = Some(c["started"].as_str().unwrap_or("")); }
        // Between two sites the message has no season: then it is the one searched last
        if let Some(s) = named.or(searched(message).and_then(|x| x.1)).or(last.filter(|_| message.starts_with("Processing"))) { running.insert(Some(s), step(message)); }
    }

    let part = |season: Option<u64>, have: u64, want: u64, monitored: bool| {
        let queued: Vec<&Value> = list(f.queue).filter(|q| !f.show || q["episode"]["seasonNumber"].as_u64().or(q["seasonNumber"].as_u64()) == season).collect();
        let mut done = None;
        let (level, state) = if let Some(text) = running.get(&season) {
            ("busy", text.clone())
        } else if let Some(q) = queued.first() {
            done = q["size"].as_f64().filter(|s| *s > 0.0).zip(q["sizeleft"].as_f64()).map(|(all, left)| (1.0 - left / all).clamp(0.0, 1.0));
            let (level, text) = state(q);
            (if level.is_empty() { "busy" } else { level }, text)
        } else if want > 0 && have >= want {
            ("good", "In your library".into())
        } else if !monitored {
            ("", "Not requested".into())
        } else if want == 0 {
            ("", "Not out yet".into())
        } else if whole.is_some_and(|w| season.and_then(|s| searches.get(&s)).is_none_or(|at| w.is_empty() || second(at) < second(w))) {
            ("", "Waiting for its turn".into())
        } else if let Some((_, how)) = ended.get(&season) {
            match how.as_str() {
                "grabbed" => ("", "Release chosen, waiting for the download".into()),
                "downloadFailed" => ("bad", "The download failed".into()),
                _ => ("warn", format!("{} not added from the chosen release", plural(want.saturating_sub(have) as usize, "episode"))),
            }
        } else if season.map_or(!f.show && lines.iter().any(|l| l.text.starts_with("Searching ")), |s| searches.contains_key(&s)) {
            ("warn", "Searched, nothing suitable found".into())
        } else {
            ("", if have > 0 { "Partly here".into() } else { "Missing".into() })
        };
        Part { season, have, want, level, state, done }
    };
    let parts: Vec<Part> = if f.show {
        list(&f.title["seasons"]).filter_map(|s| {
            let n = s["seasonNumber"].as_u64()?;
            let count = |k: &str| s["statistics"][k].as_u64().unwrap_or(0);
            let monitored = s["monitored"] == true;
            (n > 0 || monitored || count("episodeFileCount") > 0).then(|| part(Some(n), count("episodeFileCount"), count("episodeCount"), monitored))
        }).collect()
    } else {
        let out = f.title["isAvailable"] == true;
        vec![part(None, (f.title["hasFile"] == true) as u64, out as u64, f.title["monitored"] == true)]
    };
    let seasons: Vec<String> = running.keys().flatten().map(u64::to_string).collect();
    let now = match (&seasons[..], parts.iter().any(|p| p.level == "busy")) {
        ([], _) if !running.is_empty() || whole.is_some() => "Searching".into(),
        ([one], _) => format!("Searching for season {one}"),
        ([first @ .., end], _) => format!("Searching for seasons {} and {end}", first.join(", ")),
        ([], _) if reading => "Reading what belongs to this title".into(),
        ([], true) => "Downloading".into(),
        ([], false) => String::new(),
    };
    Activity { id, title: name.into(), busy: !now.is_empty(), now, parts, log: lines }
}

impl Arr {
    pub fn activity(&self, id: Option<u64>, tmdb: Option<u64>, since: &str) -> Result<Option<Activity>, String> {
        if since.len() != 24 || !since.chars().all(|c| c.is_ascii_digit() || "-:.TZ".contains(c)) {
            return Err("Wrong time".into());
        }
        let show = self.app == "sonarr";
        let kind = if show { "series" } else { "movie" };
        let title = match (id, tmdb) {
            (Some(id), _) => self.call("GET", &format!("/{kind}/{id}"), None)?,
            (None, Some(tmdb)) => match self.find(tmdb)? { Some(t) => t, None => return Ok(None) },
            _ => return Err("No title".into()),
        };
        let id = title["id"].as_u64().ok_or("This title has no number")?;
        let get = |path: String| self.call("GET", &path, None);
        let filter = if show { format!("seriesId={id}") } else { format!("movieId={id}") };
        thread::scope(|s| {
            let commands = s.spawn(|| get("/command".into()));
            let queue = s.spawn(|| get(format!("/queue/details?{filter}{}", if show { "&includeEpisode=true" } else { "" })));
            let history = s.spawn(|| get(format!("/history/{kind}?{filter}")));
            let log = s.spawn(|| get("/log?page=1&pageSize=500&sortKey=time&sortDirection=descending".into()));
            let episodes = if show { get(format!("/episode?{filter}"))? } else { Value::Null };
            let read = |j: thread::ScopedJoinHandle<Result<Value, String>>| j.join().unwrap_or_else(|_| Err("Something went wrong while reading an answer".into()));
            // The log can be switched off: then there are fewer lines, and the rest still works
            let log = read(log).unwrap_or(Value::Null);
            Ok(Some(describe(&Facts { show, title: &title, commands: &read(commands)?, queue: &read(queue)?, history: &read(history)?, episodes: &episodes, log: &log, since })))
        })
    }

    pub fn working(&self) -> Result<Vec<Work>, String> {
        let show = self.app == "sonarr";
        let commands = self.call("GET", "/command", None)?;
        let mut found: BTreeMap<u64, (bool, Vec<String>)> = BTreeMap::new();
        for c in list(&commands).filter(|c| active(c) && is_search(c)) {
            let (body, message) = (&c["body"], c["message"].as_str().unwrap_or(""));
            let mut season = body["seasonNumber"].as_u64().or(searched(message).and_then(|x| x.1));
            let ids: Vec<u64> = if !show { list(&body["movieIds"]).filter_map(Value::as_u64).collect() } else if let Some(id) = body["seriesId"].as_u64() { vec![id] } else {
                let Some(e) = body["episodeIds"][0].as_u64() else { continue };
                let e = self.call("GET", &format!("/episode/{e}"), None)?;
                season = season.or(e["seasonNumber"].as_u64());
                e["seriesId"].as_u64().into_iter().collect()
            };
            // A search for many films works through them one by one: these first
            for id in ids.into_iter().take(5) {
                let runs = c["status"] == "started";
                let text = if runs { step(message) } else { "Waiting to search".into() };
                let f = found.entry(id).or_default();
                f.0 |= runs;
                f.1.push(season.map_or(text.clone(), |s| format!("Season {s}: {text}")));
            }
        }
        let mut out = vec![];
        for (id, (runs, texts)) in found {
            let title = self.call("GET", &format!("/{}/{id}", if show { "series" } else { "movie" }), None)?;
            out.push(Work { app: self.app, id, title: title["title"].as_str().unwrap_or("").into(), stage: if runs { "searching" } else { "waiting" }, text: texts.join("\n"), done: None, added: String::new() });
        }
        for d in self.downloads()? {
            let Some(id) = d.media else { continue };
            let stage = match (d.level, d.state.as_str()) {
                ("bad", _) => "problem",
                ("good", _) => "adding",
                (_, "Downloading") => "downloading",
                _ => "waiting",
            };
            let text = if d.part.is_empty() { d.state } else { format!("{}: {}", d.part, d.state) };
            out.push(Work { app: self.app, id, title: d.title, stage, text, done: d.size.zip(d.left).map(|(all, left)| 1.0 - left / all), added: d.added });
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn searches_are_understood() {
        assert_eq!(searched("Searching indexers for [Archer (2009) : S13]. 6 active indexers"), Some(("Archer (2009)", Some(13), None, 6)));
        assert_eq!(searched("Searching indexers for [A : B : S01E02]. 1 active indexers"), Some(("A : B", Some(1), Some(2), 1)));
        assert_eq!(searched("Searching indexers for [Alien : Romulus]. 6 active indexers"), Some(("Alien : Romulus", None, None, 6)));
        assert_eq!(searched("Performing search for 1 movies"), None);
        assert_eq!([step("Processing release 7/179"), step("Processing 252 releases"), step("Performing search for 140 episodes")], ["Comparing releases, 7 of 179", "Comparing 252 releases", "Searching"]);
    }

    fn season(n: u64, monitored: bool, have: u64, want: u64) -> Value {
        json!({"seasonNumber": n, "monitored": monitored, "statistics": {"episodeFileCount": have, "episodeCount": want}})
    }

    #[test]
    fn every_season_has_its_own_step() {
        let title = json!({"id": 37, "title": "Show", "seasons": [season(0, false, 0, 0), season(1, true, 2, 2), season(2, true, 0, 2), season(3, true, 0, 2), season(4, true, 1, 2), season(5, true, 0, 2), season(6, false, 0, 2), season(7, true, 0, 0)]});
        let commands = json!([
            {"name": "MissingEpisodeSearch", "status": "started", "started": "2026-12-29T02:11:45Z", "message": "Searching indexers for [Show : S03]. 6 active indexers", "body": {"seriesId": 37}},
            {"name": "SeasonSearch", "status": "started", "message": "Processing release 9/20", "body": {"seriesId": 37, "seasonNumber": 4}},
            {"name": "SeasonSearch", "status": "completed", "message": "x", "body": {"seriesId": 37, "seasonNumber": 5}},
            {"name": "SeasonSearch", "status": "started", "message": "", "body": {"seriesId": 99, "seasonNumber": 5}}]);
        let queue = json!([{"episode": {"seasonNumber": 2}, "status": "downloading", "trackedDownloadState": "downloading", "size": 100, "sizeleft": 25}]);
        let episodes = json!([{"id": 11, "seasonNumber": 1}, {"id": 12, "seasonNumber": 1}, {"id": 21, "seasonNumber": 2}]);
        let history = json!([
            {"eventType": "downloadFolderImported", "date": "2026-12-29T02:12:30Z", "episodeId": 11, "downloadId": "A"},
            {"eventType": "downloadFolderImported", "date": "2026-12-29T02:12:31Z", "episodeId": 12, "downloadId": "A"},
            {"eventType": "grabbed", "date": "2026-12-29T02:12:40Z", "episodeId": 21, "downloadId": "B", "sourceTitle": "Show.S02", "quality": {"quality": {"name": "WEBDL-1080p"}}, "data": {"indexer": "Knaben (Prowlarr)"}},
            {"eventType": "grabbed", "date": "2026-12-01T00:00:00Z", "episodeId": 21, "downloadId": "old"}]);
        let line = |t: &str, m: &str| json!({"time": format!("2026-12-29T{t}Z"), "logger": "x", "message": m});
        let log = json!({"records": [line("02:13:00", "Searching indexers for [Show : S03]. 6 active indexers"), line("02:12:35", "Processing 91 releases"), line("02:12:32", "Searching indexers for [Show : S02]. 6 active indexers"),
            line("02:12:05", "Processing 5 releases"), line("02:12:00", "Searching indexers for [Other : S01]. 6 active indexers")]});
        let a = describe(&Facts { show: true, title: &title, commands: &commands, queue: &queue, history: &history, episodes: &episodes, log: &log, since: "2026-12-29T00:00:00.000Z" });
        assert_eq!(a.now, "Searching for seasons 3 and 4");
        let said: Vec<(u64, &str, &str)> = a.parts.iter().map(|p| (p.season.unwrap(), p.level, p.state.as_str())).collect();
        assert_eq!(said, [(1, "good", "In your library"), (2, "busy", "Downloading"), (3, "busy", "Searching 6 sites"), (4, "busy", "Comparing releases, 9 of 20"), (5, "", "Waiting for its turn"), (6, "", "Not requested"), (7, "", "Not out yet")]);
        assert_eq!(a.parts[1].done, Some(0.75));
        let log: Vec<&str> = a.log.iter().map(|l| l.text.as_str()).collect();
        assert_eq!(log, ["Searching 6 sites for season 3", "Season 2: chosen Show.S02 (WEBDL-1080p, from Knaben)", "Comparing 91 releases", "Searching 6 sites for season 2", "Season 1: 2 episodes added to the library"]);
    }

    #[test]
    fn a_release_that_was_added_in_part() {
        let title = json!({"id": 37, "title": "Show", "seasons": [season(1, true, 1, 8), season(2, true, 0, 2), season(3, true, 0, 2), season(4, true, 0, 2)]});
        let episodes = json!([{"id": 1, "seasonNumber": 1}, {"id": 2, "seasonNumber": 2}, {"id": 3, "seasonNumber": 3}, {"id": 4, "seasonNumber": 4}]);
        let h = |t: &str, kind: &str, e: u64| json!({"eventType": kind, "date": format!("2026-12-29T02:{t}Z"), "episodeId": e, "downloadId": e.to_string()});
        let history = json!([h("16:54", "downloadFolderImported", 1), h("16:03", "grabbed", 1), h("16:10", "grabbed", 2), h("16:20", "downloadFailed", 3), h("16:05", "grabbed", 3), h("10:00", "grabbed", 4)]);
        let s = |t: &str, n: u64| json!({"time": format!("2026-12-29T02:{t}Z"), "message": format!("Searching indexers for [Show : S0{n}]. 6 active indexers")});
        let log = json!({"records": [s("15:00", 1), s("15:01", 2), s("15:02", 3), s("15:03", 4)]});
        let a = describe(&Facts { show: true, title: &title, commands: &json!([]), queue: &json!([]), history: &history, episodes: &episodes, log: &log, since: "2026-12-29T00:00:00.000Z" });
        let said: Vec<&str> = a.parts.iter().map(|p| p.state.as_str()).collect();
        assert_eq!(said, ["7 episodes not added from the chosen release", "Release chosen, waiting for the download", "The download failed", "Searched, nothing suitable found"]);
    }

    #[test]
    fn a_film_that_was_not_found() {
        let title = json!({"id": 5, "title": "Film", "monitored": true, "isAvailable": true, "hasFile": false});
        let log = json!({"records": [{"time": "2026-12-29T02:00:01Z", "message": "No results found"}, {"time": "2026-12-29T02:00:00Z", "message": "Searching indexers for [Film]. 1 active indexers"}]});
        let f = |commands: &Value| describe(&Facts { show: false, title: &title, commands, queue: &json!([]), history: &json!([]), episodes: &Value::Null, log: &log, since: "2026-12-29T00:00:00.000Z" });
        let a = f(&json!([]));
        assert_eq!((a.busy, a.parts[0].state.as_str(), a.log[0].text.as_str()), (false, "Searched, nothing suitable found", "Nothing found"));
        let a = f(&json!([{"name": "MoviesSearch", "status": "started", "message": "Processing 3 releases", "body": {"movieIds": [5]}}]));
        assert_eq!((a.now.as_str(), a.parts[0].state.as_str()), ("Searching", "Comparing 3 releases"));
    }

    /// Reads the real servers, changes nothing: BABYLON_TEST_ROOT, and BABYLON_TEST_TITLE as service:TMDB number
    #[test]
    #[ignore]
    fn live_activity() {
        let title = std::env::var("BABYLON_TEST_TITLE").unwrap();
        let (app, tmdb) = title.split_once(':').unwrap();
        let a = Arr::new(std::path::Path::new(&std::env::var("BABYLON_TEST_ROOT").unwrap()), app, if app == "sonarr" { "http://localhost:8989" } else { "http://localhost:7878" }).unwrap();
        let x = a.activity(None, tmdb.parse().ok(), &std::env::var("BABYLON_TEST_SINCE").unwrap()).unwrap().unwrap();
        println!("{} | {} | busy {}", x.title, x.now, x.busy);
        for p in &x.parts { println!("  {:?} {}/{} [{}] {} {:?}", p.season, p.have, p.want, p.level, p.state, p.done); }
        for l in x.log.iter().take(22) { println!("  {} [{}] {}", &l.at[11..19], l.level, l.text); }
        println!("working: {:?}", a.working().unwrap());
    }
}
