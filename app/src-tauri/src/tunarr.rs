//! What is on TV: Tunarr's channels, their guide and who is watching.
use crate::system::{api, http_bytes};
use serde::Serialize;
use serde_json::Value;
use std::{process::{Command, Stdio}, thread};
use std::os::unix::process::CommandExt;

pub struct Tunarr {
    base: String,
}

#[derive(Serialize, Debug)]
pub struct Channel {
    pub id: String,
    pub number: f64,
    pub name: String,
    /// Path of the logo on Tunarr, like images/uploads/x.png
    pub logo: Option<String>,
    /// Tunarr is encoding it now, perhaps for nobody
    pub running: bool,
    pub watching: u64,
    pub programs: Vec<Program>,
}

#[derive(Serialize, Debug)]
pub struct Program {
    /// Milliseconds since 1970
    pub start: f64,
    pub stop: f64,
    pub title: String,
    /// Season, episode and its name; or the year of a film
    pub part: String,
    pub about: String,
}

fn valid_id(id: &str) -> Result<&str, String> {
    if !id.is_empty() && id.chars().all(|c| c.is_ascii_hexdigit() || c == '-') { Ok(id) } else { Err("Wrong channel".into()) }
}
fn valid_logo(path: &str) -> bool {
    path.starts_with("images/") && !path.contains("..") && path.chars().all(|c| c.is_ascii_alphanumeric() || "/._-".contains(c))
}
fn valid_time(t: &str) -> bool {
    !t.is_empty() && t.len() < 30 && t.chars().all(|c| c.is_ascii_digit() || "-:.TZ".contains(c))
}

fn program(p: &Value) -> Option<Program> {
    let (start, stop, x) = (p["start"].as_f64()?, p["stop"].as_f64()?, &p["program"]);
    let name = x["title"].as_str().or(p["title"].as_str()).filter(|t| !t.is_empty());
    let show = x["show"]["title"].as_str().filter(|t| !t.is_empty());
    let part = match show {
        Some(_) => {
            let episode = x["season"]["index"].as_u64().zip(x["episodeNumber"].as_u64()).map(|(s, e)| format!("Season {s}, episode {e}"));
            [episode, name.map(String::from)].into_iter().flatten().collect::<Vec<_>>().join(": ")
        }
        None => x["year"].as_u64().filter(|y| *y > 0).map(|y| y.to_string()).unwrap_or_default(),
    };
    let about = [&x["summary"], &x["plot"], &x["tagline"]].iter().find_map(|t| t.as_str().filter(|t| !t.is_empty())).unwrap_or("").to_string();
    // Without a programme it is a gap in the schedule
    Some(Program { start, stop, title: show.or(name).unwrap_or("Nothing planned").into(), part, about })
}

impl Tunarr {
    pub fn new(address: &str) -> Self {
        Self { base: address.trim_end_matches('/').into() }
    }

    fn call(&self, method: &str, path: &str) -> Result<Value, String> {
        let (code, value) = api("Tunarr", method, &format!("{}{path}", self.base), "", None, 30)?;
        if !(200..300).contains(&code) {
            return Err(format!("Tunarr said no: {} ({code})", value["message"].as_str().unwrap_or("no reason given")));
        }
        Ok(value)
    }

    pub fn count(&self) -> Result<usize, String> {
        self.call("GET", "/api/channels").map(|v| v.as_array().map_or(0, Vec::len))
    }

    /// The channels and what they show between two times, like 2027-01-31T20:00:00.000Z
    pub fn guide(&self, from: &str, to: &str) -> Result<Vec<Channel>, String> {
        if !valid_time(from) || !valid_time(to) {
            return Err("Wrong time".into());
        }
        let path = format!("/api/guide/channels?dateFrom={from}&dateTo={to}");
        let (channels, guide) = thread::scope(|s| {
            let guide = s.spawn(|| self.call("GET", &path));
            (self.call("GET", "/api/channels"), guide.join().unwrap_or_else(|_| Err("Tunarr's guide could not be read".into())))
        });
        let (channels, guide) = (channels?, guide?);
        let mut all: Vec<Channel> = channels.as_array().into_iter().flatten().filter_map(|c| {
            let id = c["id"].as_str()?;
            let sessions = c["sessions"].as_array();
            Some(Channel {
                id: id.into(),
                number: c["number"].as_f64()?,
                name: c["name"].as_str().unwrap_or("").into(),
                // Tunarr writes its own address in front, which may be one this computer does not use
                logo: c["icon"]["path"].as_str().and_then(|p| p.find("/images/").map(|i| p[i + 1..].to_string())).filter(|p| valid_logo(p)),
                running: sessions.is_some_and(|s| !s.is_empty()),
                watching: sessions.into_iter().flatten().filter_map(|s| s["numConnections"].as_u64()).sum(),
                programs: guide[id]["programs"].as_array().into_iter().flatten().filter_map(program).collect(),
            })
        }).collect();
        all.sort_by(|a, b| a.number.total_cmp(&b.number));
        Ok(all)
    }

    /// End a channel's encoding, also when somebody watches
    pub fn stop(&self, id: &str) -> Result<(), String> {
        self.call("DELETE", &format!("/api/channels/{}/sessions", valid_id(id)?)).map(|_| ())
    }

    pub fn logo(&self, path: &str) -> Option<Vec<u8>> {
        let (code, bytes) = valid_logo(path).then(|| http_bytes("GET", &format!("{}/{path}", self.base), &[], None, 5)).flatten()?;
        (code == 200).then_some(bytes)
    }

    /// Open a channel in the first video player this computer has
    pub fn watch(&self, id: &str, name: &str) -> Result<(), String> {
        let url = format!("{}/stream/channels/{}.m3u8", self.base, valid_id(id)?);
        let title = format!("--force-media-title={name}");
        let players: [(&str, Vec<&str>); 3] = [("mpv", vec!["--force-window=immediate", &title, &url]), ("vlc", vec![&url]), ("celluloid", vec![&url])];
        for (player, args) in players {
            // Its own group, so the player stays open when this app closes
            match Command::new(player).args(args).process_group(0).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn() {
                Ok(mut child) => {
                    thread::spawn(move || child.wait());
                    return Ok(());
                }
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
                Err(e) => return Err(format!("{player}: {e}")),
            }
        }
        Err("No video player found. Install mpv or VLC.".into())
    }
}

/// The kind of picture, from its first bytes
pub fn picture_type(b: &[u8]) -> &'static str {
    match b {
        [0x89, b'P', b'N', b'G', ..] => "image/png",
        [b'G', b'I', b'F', ..] => "image/gif",
        [b'R', b'I', b'F', b'F', ..] => "image/webp",
        [0xff, 0xd8, ..] => "image/jpeg",
        _ => "image/svg+xml",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::system::pretend;
    use serde_json::json;

    #[test]
    fn programmes_are_named() {
        let p = |v| program(&v).map(|p| (p.title, p.part)).unwrap();
        assert_eq!(p(json!({"start":1,"stop":2,"program":{"title":"Pilot","episodeNumber":1,"season":{"index":2},"show":{"title":"Show"},"year":1999}})), ("Show".into(), "Season 2, episode 1: Pilot".into()));
        assert_eq!(p(json!({"start":1,"stop":2,"program":{"title":"Film","year":1999}})), ("Film".into(), "1999".into()));
        assert_eq!(p(json!({"start":1,"stop":2,"type":"flex"})), ("Nothing planned".into(), "".into()));
        assert!(program(&json!({"type":"flex"})).is_none());
    }

    #[test]
    fn stopping_uses_the_right_call() {
        let (base, heard) = pretend(200, "");
        Tunarr::new(&base).stop("ab-12").unwrap();
        assert!(heard.recv().unwrap().starts_with("DELETE /api/channels/ab-12/sessions "));
    }

    #[test]
    fn wrong_input_sends_nothing() {
        let t = Tunarr::new("http://127.0.0.1:1");
        assert!(t.stop("../x").unwrap_err().contains("Wrong channel"));
        assert!(t.watch("a b", "x").unwrap_err().contains("Wrong channel"));
        assert!(t.guide("2027-01-01", "x&y").unwrap_err().contains("Wrong time"));
        assert!(t.logo("api/settings").is_none() && !valid_logo("images/../api") && !valid_logo("images/a?b"));
    }

    #[test]
    fn logos_keep_their_bytes() {
        let (base, _heard) = pretend(200, "\u{89}PNG\r\n\r\nrest");
        assert_eq!(Tunarr::new(&base).logo("images/a.png").unwrap(), "\u{89}PNG\r\n\r\nrest".as_bytes());
    }
}
