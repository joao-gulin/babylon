//! Downloads and the library, read from Sonarr and Radarr. Their keys stay here: the page never sees them.
use crate::system::api;
use serde::Serialize;
use serde_json::{json, Value};
use std::{collections::HashMap, fs, path::{Path, PathBuf}, thread};

pub struct Arr {
    /// "sonarr" or "radarr"
    pub(crate) app: &'static str,
    pub(crate) base: String,
    pub(crate) key: String,
}

#[derive(Serialize, Debug)]
pub struct Download {
    pub app: &'static str,
    pub id: u64,
    /// Sonarr's or Radarr's number for the title, for its picture; null when the download is unknown to them
    pub media: Option<u64>,
    pub title: String,
    /// Which episodes, for a show
    pub part: String,
    pub release: String,
    /// good, warn, bad or empty
    pub level: &'static str,
    pub state: String,
    /// Why it is stuck
    pub why: Vec<String>,
    /// Bytes; null while the size is not known
    pub size: Option<f64>,
    pub left: Option<f64>,
    /// 00:12:30
    pub time_left: String,
    pub added: String,
}

#[derive(Serialize, Debug)]
pub struct Title {
    pub app: &'static str,
    pub id: u64,
    /// TMDB number, 0 when unknown
    pub tmdb: u64,
    pub title: String,
    pub sort: String,
    pub year: u64,
    /// here, partly, missing, waiting (not out yet) or ignored (not looked for)
    pub state: &'static str,
    /// Films or episodes
    pub have: u64,
    pub want: u64,
    pub size: f64,
}

#[derive(Serialize, Debug)]
pub struct Coming {
    pub app: &'static str,
    pub media: u64,
    pub title: String,
    pub about: String,
    /// A day for films, an exact time for shows
    pub when: String,
}

/// One service failing must not hide what the other one says
#[derive(Serialize)]
pub struct Both<T> {
    pub items: Vec<T>,
    pub problems: Vec<String>,
}

pub(crate) fn list(v: &Value) -> impl Iterator<Item = &Value> {
    v.as_array().into_iter().flatten()
}
fn text(v: &Value) -> String {
    v.as_str().unwrap_or("").to_string()
}

pub fn app_name(app: &str) -> Result<&'static str, String> {
    match app {
        "sonarr" => Ok("sonarr"),
        "radarr" => Ok("radarr"),
        _ => Err(format!("Unknown app {app}")),
    }
}

/// The key Sonarr, Radarr or Prowlarr made for itself
pub fn read_key(root: &Path, app: &str) -> Result<String, String> {
    let file = fs::read_to_string(root.join(format!("config/{app}/config.xml"))).map_err(|e| format!("{app} is not set up yet (config.xml: {e})"))?;
    file.split_once("<ApiKey>").and_then(|(_, r)| r.split_once("</ApiKey>")).map(|(k, _)| k.trim().to_string())
        .filter(|k| !k.is_empty() && k.chars().all(|c| c.is_ascii_alphanumeric())).ok_or(format!("{app} has no API key yet"))
}

/// The small poster Sonarr or Radarr already keeps, from an address like /radarr/12
pub fn poster(root: &Path, path: &str) -> Option<PathBuf> {
    let (app, id) = path.strip_prefix('/')?.split_once('/')?;
    let id: u64 = id.parse().ok()?;
    Some(root.join(format!("config/{}/MediaCover/{id}/poster-250.jpg", app_name(app).ok()?)))
}

/// Ask both at the same time
pub fn both<T: Send>(apps: Vec<Result<Arr, String>>, work: impl Fn(&Arr) -> Result<Vec<T>, String> + Sync) -> Both<T> {
    let work = &work;
    let answers: Vec<_> = thread::scope(|s| {
        let jobs: Vec<_> = apps.into_iter().map(|a| s.spawn(move || a.and_then(|a| work(&a)))).collect();
        jobs.into_iter().map(|j| j.join().unwrap_or_else(|_| Err("Something went wrong while reading an answer".into()))).collect()
    });
    let mut out = Both { items: vec![], problems: vec![] };
    for a in answers {
        match a {
            Ok(items) => out.items.extend(items),
            Err(e) => out.problems.push(e),
        }
    }
    out
}

/// "Season 1, episode 3", or a count when one download holds several
fn episodes(records: &[&Value]) -> String {
    let mut found: Vec<(u64, u64)> = records.iter()
        .filter_map(|r| Some((r["episode"]["seasonNumber"].as_u64()?, r["episode"]["episodeNumber"].as_u64()?))).collect();
    found.sort();
    found.dedup();
    match found[..] {
        [] => String::new(),
        [(s, e)] => format!("Season {s}, episode {e}"),
        [(first, _), .., (last, _)] if first == last => format!("Season {first}, {} episodes", found.len()),
        [(first, _), .., (last, _)] => format!("Seasons {first} to {last}, {} episodes", found.len()),
    }
}

pub(crate) fn state(r: &Value) -> (&'static str, String) {
    let status = r["status"].as_str().unwrap_or("");
    let trouble = matches!(r["trackedDownloadStatus"].as_str(), Some("warning" | "error"));
    let (level, label) = match (r["trackedDownloadState"].as_str().unwrap_or(""), status) {
        ("failed" | "failedPending", _) | (_, "failed") => ("bad", "Failed"),
        ("importBlocked", _) => ("bad", "Cannot be added to the library"),
        ("importing", _) => ("good", "Being added to the library"),
        ("importPending", _) if trouble => ("bad", "Cannot be added to the library"),
        ("importPending", _) | (_, "completed") => ("good", "Downloaded, waiting to be added"),
        (_, "warning") => ("bad", "Stuck"),
        (_, "downloadClientUnavailable") => ("bad", "The download app does not answer"),
        (_, "paused") => ("warn", "Paused"),
        (_, "queued") => ("", "Waiting to start"),
        (_, "delay") => ("", "Waiting for a better version"),
        (_, "downloading") => ("", "Downloading"),
        (_, other) => ("", other),
    };
    (if trouble && level != "bad" { "warn" } else { level }, label.to_string())
}

/// The download app answered, but failed to delete. Decypharr does this for names longer than Linux allows,
/// and then the download could never be removed or replaced. Not when the app is only switched off.
fn cannot_delete(code: u16, v: &Value) -> bool {
    let said = v["description"].as_str().unwrap_or("");
    code == 500 && said.contains("[500:") && said.contains("/torrents/delete")
}

impl Arr {
    pub fn new(root: &Path, app: &str, address: &str) -> Result<Self, String> {
        let app = app_name(app)?;
        let key = read_key(root, app)?;
        Ok(Self { app, base: format!("{}/api/v3", address.trim_end_matches('/')), key })
    }

    fn name(&self) -> &'static str {
        if self.app == "sonarr" { "Sonarr" } else { "Radarr" }
    }

    pub(crate) fn call(&self, method: &str, path: &str, body: Option<Value>) -> Result<Value, String> {
        let (code, value) = api(self.name(), method, &format!("{}{path}", self.base), &self.key, body, 30)?;
        self.check(code, value)
    }

    fn check(&self, code: u16, value: Value) -> Result<Value, String> {
        let name = self.name();
        if !(200..300).contains(&code) {
            // Wrong input is told as a list
            let why = value["message"].as_str().or(value[0]["errorMessage"].as_str()).unwrap_or("no reason given");
            return Err(if code == 404 { format!("{name} no longer has this. It may have just finished.") } else { format!("{name} said no: {why} ({code})") });
        }
        Ok(value)
    }

    pub fn downloads(&self) -> Result<Vec<Download>, String> {
        let shows = self.app == "sonarr";
        let more = if shows { "includeSeries=true&includeEpisode=true&includeUnknownSeriesItems=true" } else { "includeMovie=true&includeUnknownMovieItems=true" };
        let v = self.call("GET", &format!("/queue?page=1&pageSize=1000&{more}"), None)?;
        // Sonarr lists a season once per episode, though it is one download
        let mut groups: Vec<Vec<&Value>> = vec![];
        let mut known: HashMap<&str, usize> = HashMap::new();
        for r in list(&v["records"]) {
            let download = r["downloadId"].as_str().filter(|d| !d.is_empty());
            match download.and_then(|d| known.get(d)) {
                Some(&i) => groups[i].push(r),
                None => {
                    if let Some(d) = download { known.insert(d, groups.len()); }
                    groups.push(vec![r]);
                }
            }
        }
        Ok(groups.iter().filter_map(|g| {
            let r = g[0];
            let (media, id) = if shows { (&r["series"], &r["seriesId"]) } else { (&r["movie"], &r["movieId"]) };
            let (level, state) = state(r);
            let mut why: Vec<String> = vec![];
            for w in r["errorMessage"].as_str().into_iter().chain(list(&r["statusMessages"]).flat_map(|m| list(&m["messages"])).filter_map(Value::as_str)) {
                if !w.is_empty() && !why.iter().any(|x| x == w) { why.push(w.into()); }
            }
            let size = r["size"].as_f64().filter(|s| *s > 0.0);
            Some(Download {
                app: self.app, id: r["id"].as_u64()?, media: id.as_u64().filter(|i| *i > 0),
                title: media["title"].as_str().or(r["title"].as_str()).unwrap_or("Unknown").into(),
                part: episodes(g), release: text(&r["title"]), level, state, why,
                left: size.and(r["sizeleft"].as_f64()).filter(|l| *l >= 0.0), size, time_left: text(&r["timeleft"]), added: text(&r["added"]),
            })
        }).collect())
    }

    /// remove: stop and delete the download. replace: also never take this release again, and look for another.
    /// True when the download app could not delete its part, so that stays behind there.
    pub fn download_action(&self, id: u64, action: &str) -> Result<bool, String> {
        let block = match action {
            "remove" => false,
            "replace" => true,
            _ => return Err(format!("Unknown action {action}")),
        };
        let path = |client: bool| format!("/queue/{id}?removeFromClient={client}&blocklist={block}&skipRedownload=false");
        let (code, value) = api(self.name(), "DELETE", &format!("{}{}", self.base, path(true)), &self.key, None, 30)?;
        if !cannot_delete(code, &value) {
            return self.check(code, value).map(|_| false);
        }
        self.call("DELETE", &path(false), None).map(|_| true)
    }

    pub fn titles(&self) -> Result<Vec<Title>, String> {
        let shows = self.app == "sonarr";
        let v = self.call("GET", if shows { "/series" } else { "/movie" }, None)?;
        Ok(list(&v).filter_map(|t| {
            let stats = &t["statistics"];
            let count = |k: &str| stats[k].as_u64().unwrap_or(0);
            // Sonarr's episodeCount leaves out episodes that are not out yet or not wanted
            let (have, want) = if shows { (count("episodeFileCount"), count("episodeCount")) } else { (t["hasFile"].as_bool()? as u64, 1) };
            let out = if shows { want > 0 } else { t["isAvailable"].as_bool().unwrap_or(false) };
            let state = match () {
                _ if want > 0 && have >= want => "here",
                _ if !t["monitored"].as_bool().unwrap_or(false) => "ignored",
                _ if !out => "waiting",
                _ if have > 0 => "partly",
                _ => "missing",
            };
            Some(Title {
                app: self.app, id: t["id"].as_u64()?, tmdb: t["tmdbId"].as_u64().unwrap_or(0), title: text(&t["title"]), sort: text(&t["sortTitle"]),
                year: t["year"].as_u64().unwrap_or(0), state, have, want,
                size: stats["sizeOnDisk"].as_f64().or(t["sizeOnDisk"].as_f64()).unwrap_or(0.0),
            })
        }).collect())
    }

    fn kind(&self) -> &'static str {
        if self.app == "sonarr" { "series" } else { "movie" }
    }

    /// A film or show by its TMDB number, as Sonarr or Radarr know it
    pub fn find(&self, tmdb: u64) -> Result<Option<Value>, String> {
        Ok(list(&self.call("GET", &format!("/{}", self.kind()), None)?).find(|t| t["tmdbId"].as_u64() == Some(tmdb)).cloned())
    }

    /// Change the quality of a title that is already there: Seerr does not do that. Gives back the old one.
    pub fn set_quality(&self, tmdb: u64, profile: u64) -> Result<Option<u64>, String> {
        let Some(mut t) = self.find(tmdb)? else { return Ok(None) };
        let old = t["qualityProfileId"].as_u64().ok_or("Its quality could not be read")?;
        if old == profile { return Ok(None); }
        t["qualityProfileId"] = profile.into();
        self.call("PUT", &format!("/{}/{}", self.kind(), t["id"]), Some(t)).map(|_| Some(old))
    }

    /// Look again for what is missing of one title
    pub fn search(&self, id: u64) -> Result<(), String> {
        let command = if self.app == "sonarr" { json!({"name": "MissingEpisodeSearch", "seriesId": id}) } else { json!({"name": "MoviesSearch", "movieIds": [id]}) };
        self.call("POST", "/command", Some(command)).map(|_| ())
    }

    /// Days like 2027-01-31
    pub fn coming(&self, from: &str, to: &str) -> Result<Vec<Coming>, String> {
        if [from, to].iter().any(|d| d.len() != 10 || !d.chars().all(|c| c.is_ascii_digit() || c == '-')) {
            return Err("Wrong day".into());
        }
        let v = self.call("GET", &format!("/calendar?start={from}&end={to}&unmonitored=false&includeSeries=true"), None)?;
        Ok(list(&v).filter(|x| x["hasFile"].as_bool() != Some(true)).filter_map(|x| {
            if self.app == "sonarr" {
                let (s, e) = (x["seasonNumber"].as_u64()?, x["episodeNumber"].as_u64()?);
                let name = x["title"].as_str().filter(|t| !t.is_empty()).map(|t| format!(": {t}")).unwrap_or_default();
                return Some(Coming { app: self.app, media: x["seriesId"].as_u64()?, title: text(&x["series"]["title"]),
                    about: format!("Season {s}, episode {e}{name}"), when: x["airDateUtc"].as_str()?.into() });
            }
            let (when, about) = [("inCinemas", "In cinemas"), ("digitalRelease", "Digital release"), ("physicalRelease", "Disc release")].iter()
                .filter_map(|(k, label)| Some((x[*k].as_str()?.get(..10)?, *label)))
                .filter(|(d, _)| *d >= from && *d <= to).min()?;
            Some(Coming { app: self.app, media: x["id"].as_u64()?, title: text(&x["title"]), about: about.into(), when: when.into() })
        }).collect())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::system::pretend;

    fn arr(app: &'static str, base: String) -> Arr {
        Arr { app, base: base + "/api/v3", key: "secretkey".into() }
    }

    #[test]
    fn a_season_is_one_download() {
        let (base, heard) = pretend(200, r#"{"records":[
            {"id":1,"downloadId":"A","seriesId":4,"series":{"title":"Show"},"episode":{"seasonNumber":2,"episodeNumber":1},"title":"Show.S02","status":"downloading","trackedDownloadStatus":"ok","trackedDownloadState":"downloading","size":100,"sizeleft":25,"timeleft":"00:01:00"},
            {"id":2,"downloadId":"A","seriesId":4,"series":{"title":"Show"},"episode":{"seasonNumber":2,"episodeNumber":2},"title":"Show.S02","status":"downloading","size":100,"sizeleft":25},
            {"id":3,"seriesId":4,"episode":{"seasonNumber":3,"episodeNumber":5},"title":"x","status":"delay"},
            {"id":4,"title":"unknown","status":"completed","trackedDownloadState":"importPending","trackedDownloadStatus":"warning","statusMessages":[{"title":"t","messages":["No files found","No files found"]}],"size":0,"sizeleft":0}]}"#);
        let d = arr("sonarr", base).downloads().unwrap();
        let sent = heard.recv().unwrap();
        assert!(sent.starts_with("GET /api/v3/queue?") && sent.contains("X-Api-Key: secretkey\r\n"), "{sent}");
        assert_eq!(d.iter().map(|x| (x.id, x.title.as_str(), x.part.as_str(), x.level)).collect::<Vec<_>>(),
            [(1, "Show", "Season 2, 2 episodes", ""), (3, "x", "Season 3, episode 5", ""), (4, "unknown", "", "bad")]);
        assert_eq!((d[0].size, d[0].left, d[2].size, d[2].left), (Some(100.0), Some(25.0), None, None));
        assert_eq!((d[2].media, d[2].why.clone()), (None, vec!["No files found".to_string()]));
    }

    #[test]
    fn a_stuck_film_says_why() {
        let (base, _heard) = pretend(200, r#"{"records":[{"id":9,"movieId":7,"movie":{"title":"Film"},"title":"r","status":"warning","trackedDownloadStatus":"ok","trackedDownloadState":"downloading","errorMessage":"an error","size":-1,"sizeleft":-1}]}"#);
        let d = &arr("radarr", base).downloads().unwrap()[0];
        assert_eq!((d.level, d.state.as_str(), d.why[0].as_str(), d.size, d.left), ("bad", "Stuck", "an error", None, None));
    }

    #[test]
    fn actions_use_the_right_call() {
        for (action, block) in [("remove", false), ("replace", true)] {
            let (base, heard) = pretend(200, "");
            arr("radarr", base).download_action(7, action).unwrap();
            assert!(heard.recv().unwrap().starts_with(&format!("DELETE /api/v3/queue/7?removeFromClient=true&blocklist={block}&skipRedownload=false ")));
        }
        for (app, body) in [("sonarr", json!({"name": "MissingEpisodeSearch", "seriesId": 3})), ("radarr", json!({"name": "MoviesSearch", "movieIds": [3]}))] {
            let (base, heard) = pretend(201, "{}");
            arr(app, base).search(3).unwrap();
            let sent = heard.recv().unwrap();
            assert!(sent.starts_with("POST /api/v3/command "));
            assert_eq!(serde_json::from_str::<Value>(sent.split_once("\r\n\r\n").unwrap().1).unwrap(), body);
        }
    }

    #[test]
    fn only_a_failed_delete_goes_around_the_download_app() {
        let v = |d: &str| json!({"message": "Failed to connect to qBittorrent, check your settings.", "description": d});
        let failed = "HTTP request failed: [500:InternalServerError] [POST] at [http://decypharr:8282/api/v2/torrents/delete]";
        assert!(cannot_delete(500, &v(failed)));
        assert!(!cannot_delete(500, &v("Connection refused (decypharr:8282)")));
        assert!(!cannot_delete(200, &v(failed)) && !cannot_delete(500, &Value::Null));
    }

    #[test]
    fn wrong_input_sends_nothing() {
        let a = arr("radarr", "http://127.0.0.1:1".into());
        assert!(a.download_action(1, "x").unwrap_err().contains("Unknown action"));
        assert!(a.coming("2026-01-01", "2026&a=b-1").unwrap_err().contains("Wrong day"));
        assert!(app_name("../x").is_err());
    }

    #[test]
    fn titles_know_what_is_missing() {
        let (base, _heard) = pretend(200, r#"[
            {"id":1,"title":"A","hasFile":true,"monitored":false,"isAvailable":true,"statistics":{"sizeOnDisk":5}},
            {"id":2,"title":"B","hasFile":false,"monitored":true,"isAvailable":true},
            {"id":3,"title":"C","hasFile":false,"monitored":true,"isAvailable":false},
            {"id":4,"title":"D","hasFile":false,"monitored":false,"isAvailable":true}]"#);
        assert_eq!(arr("radarr", base).titles().unwrap().iter().map(|t| t.state).collect::<Vec<_>>(), ["here", "missing", "waiting", "ignored"]);
        let (base, _heard) = pretend(200, r#"[
            {"id":1,"monitored":true,"statistics":{"episodeFileCount":5,"episodeCount":5,"totalEpisodeCount":9}},
            {"id":2,"monitored":true,"statistics":{"episodeFileCount":2,"episodeCount":5}},
            {"id":3,"monitored":true,"statistics":{"episodeFileCount":0,"episodeCount":5}},
            {"id":4,"monitored":true,"statistics":{"episodeFileCount":0,"episodeCount":0}}]"#);
        assert_eq!(arr("sonarr", base).titles().unwrap().iter().map(|t| t.state).collect::<Vec<_>>(), ["here", "partly", "missing", "waiting"]);
    }

    #[test]
    fn coming_takes_the_next_date() {
        let (base, _heard) = pretend(200, r#"[
            {"id":1,"title":"A","hasFile":false,"inCinemas":"2026-01-01T00:00:00Z","digitalRelease":"2026-03-05T00:00:00Z","physicalRelease":"2026-04-01T00:00:00Z"},
            {"id":2,"title":"B","hasFile":true,"physicalRelease":"2026-03-05T00:00:00Z"}]"#);
        let c = arr("radarr", base).coming("2026-03-01", "2026-05-01").unwrap();
        assert_eq!((c.len(), c[0].when.as_str(), c[0].about.as_str()), (1, "2026-03-05", "Digital release"));
    }

    #[test]
    fn one_failing_does_not_hide_the_other() {
        let (base, _heard) = pretend(200, r#"[{"id":1,"hasFile":true}]"#);
        let b = both(vec![Err("Sonarr is off".into()), Ok(arr("radarr", base))], Arr::titles);
        assert_eq!((b.items.len(), b.problems), (1, vec!["Sonarr is off".to_string()]));
    }

    #[test]
    fn cut_off_answers_are_not_an_empty_list() {
        let (base, _heard) = pretend(200, r#"[{"id":1,"#);
        assert!(arr("radarr", base).titles().unwrap_err().contains("not complete"));
    }

    #[test]
    fn posters_stay_in_their_folder() {
        assert_eq!(poster(Path::new("/r"), "/radarr/12").unwrap(), Path::new("/r/config/radarr/MediaCover/12/poster-250.jpg"));
        for bad in ["/radarr/../../x", "/seerr/1", "/radarr/1/2", "radarr/1", "/radarr/"] {
            assert!(poster(Path::new("/r"), bad).is_none(), "{bad}");
        }
    }
}
