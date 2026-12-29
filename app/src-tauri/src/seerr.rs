//! Finding and requesting films and shows through Seerr. Its key stays here: the page never sees it.
use crate::system::api;
use serde::Serialize;
use serde_json::{json, Value};
use std::{fs, path::Path, thread};

pub struct Seerr {
    base: String,
    key: String,
}

#[derive(Serialize, Debug, PartialEq)]
pub struct Item {
    /// "movie" or "tv"
    pub kind: String,
    /// TMDB number
    pub id: u64,
    pub title: String,
    pub year: String,
    pub overview: String,
    pub poster: Option<String>,
    pub rating: f64,
    /// Seerr's number: 2 waiting for approval, 3 on its way, 4 partly here, 5 here
    pub status: u64,
}

#[derive(Serialize)]
pub struct Page {
    pub items: Vec<Item>,
    pub page: u64,
    pub pages: u64,
}

#[derive(Serialize)]
pub struct Season {
    pub number: u64,
    pub name: String,
    pub episodes: u64,
    pub status: u64,
}

/// The video qualities to choose from. They are Sonarr's and Radarr's quality profiles.
#[derive(Serialize, Debug)]
pub struct Qualities {
    pub server: u64,
    /// What Seerr takes when nothing is chosen
    pub standard: u64,
    pub list: Vec<(u64, String)>,
    /// What the title has now, when Sonarr or Radarr know it
    pub current: Option<u64>,
}

#[derive(Serialize)]
pub struct Details {
    pub item: Item,
    pub genres: Vec<String>,
    /// Minutes
    pub runtime: Option<u64>,
    pub seasons: Vec<Season>,
}

#[derive(Serialize)]
pub struct Request {
    pub id: u64,
    /// null when its title could not be read
    pub item: Option<Item>,
    /// 1 waiting for approval, 2 approved, 3 declined, 4 failed, 5 completed
    pub status: u64,
    pub media_status: u64,
    pub seasons: Vec<u64>,
    pub by: String,
    pub created: String,
}

#[derive(Serialize)]
pub struct Requests {
    pub items: Vec<Request>,
    pub total: u64,
}

fn text(v: &Value, keys: &[&str]) -> String {
    keys.iter().find_map(|k| v[*k].as_str().filter(|s| !s.is_empty())).unwrap_or("").to_string()
}

fn item(v: &Value, kind: &str) -> Item {
    Item {
        kind: kind.into(),
        id: v["id"].as_u64().unwrap_or(0),
        title: text(v, &["title", "name", "originalTitle", "originalName"]),
        year: text(v, &["releaseDate", "firstAirDate"]).chars().take(4).collect(),
        overview: text(v, &["overview"]),
        // Only the plain file names TMDB uses, because it becomes part of an address
        poster: v["posterPath"].as_str()
            .filter(|p| p.starts_with('/') && p[1..].chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c)))
            .map(String::from),
        rating: v["voteAverage"].as_f64().unwrap_or(0.0),
        status: v["mediaInfo"]["status"].as_u64().unwrap_or(1),
    }
}

/// Everything except letters, digits and -._~ becomes %XX
pub fn encode(text: &str) -> String {
    text.bytes().map(|b| if b.is_ascii_alphanumeric() || b"-._~".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") }).collect()
}

fn kind(k: &str) -> Result<&str, String> {
    if matches!(k, "movie" | "tv") { Ok(k) } else { Err(format!("Unknown kind {k}")) }
}

impl Seerr {
    pub fn new(root: &Path, address: &str) -> Result<Self, String> {
        let file = fs::read_to_string(root.join("config/seerr/settings.json")).map_err(|e| format!("Seerr is not set up yet (settings.json: {e})"))?;
        let settings: Value = serde_json::from_str(&file).map_err(|e| format!("Seerr's settings.json: {e}"))?;
        let key = settings["main"]["apiKey"].as_str().filter(|k| !k.is_empty() && !k.contains(char::is_control)).ok_or("Seerr has no API key yet")?;
        Ok(Self { base: format!("{}/api/v1", address.trim_end_matches('/')), key: key.into() })
    }

    fn call(&self, method: &str, path: &str, body: Option<Value>) -> Result<Value, String> {
        let (code, value) = api("Seerr", method, &format!("{}{path}", self.base), &self.key, body, 30)?;
        // 202: Seerr understood, but there was nothing to request
        if !(200..300).contains(&code) || code == 202 {
            let why = value["message"].as_str().unwrap_or("no reason given");
            return Err(format!("Seerr said no: {why} ({code})"));
        }
        Ok(value)
    }

    pub fn discover(&self, list: &str, query: &str, page: u64) -> Result<Page, String> {
        let path = match (query.trim(), list) {
            ("", "trending") => "/discover/trending?".into(),
            ("", "movies") => "/discover/movies?".into(),
            ("", "shows") => "/discover/tv?".into(),
            ("", "soon") => "/discover/movies/upcoming?".into(),
            ("", _) => return Err(format!("Unknown list {list}")),
            (q, _) => format!("/search?query={}&", encode(q)),
        };
        let v = self.call("GET", &format!("{path}page={}", page.clamp(1, 500)), None)?;
        // A search also finds people and collections, which cannot be requested
        let items = v["results"].as_array().into_iter().flatten()
            .filter_map(|r| kind(r["mediaType"].as_str()?).ok().map(|k| item(r, k))).collect();
        Ok(Page { items, page: v["page"].as_u64().unwrap_or(1), pages: v["totalPages"].as_u64().unwrap_or(1) })
    }

    pub fn details(&self, k: &str, id: u64) -> Result<Details, String> {
        let v = self.call("GET", &format!("/{}/{id}", kind(k)?), None)?;
        let info = &v["mediaInfo"];
        let seasons = v["seasons"].as_array().into_iter().flatten().filter_map(|s| {
            let number = s["seasonNumber"].as_u64()?;
            let known = info["seasons"].as_array().into_iter().flatten().find(|x| x["seasonNumber"].as_u64() == Some(number))
                .and_then(|x| x["status"].as_u64()).unwrap_or(1);
            // An open request counts too, before Sonarr knows about it
            let asked = info["requests"].as_array().into_iter().flatten().filter(|r| matches!(r["status"].as_u64(), Some(1 | 2)))
                .flat_map(|r| r["seasons"].as_array().into_iter().flatten()).any(|x| x["seasonNumber"].as_u64() == Some(number));
            Some(Season {
                number, name: text(s, &["name"]), episodes: s["episodeCount"].as_u64().unwrap_or(0),
                status: if known == 1 && asked { 2 } else { known },
            })
        }).filter(|s| s.episodes > 0).collect();
        Ok(Details {
            item: item(&v, k),
            genres: v["genres"].as_array().into_iter().flatten().filter_map(|g| g["name"].as_str().map(String::from)).collect(),
            runtime: v["runtime"].as_u64().filter(|m| *m > 0),
            seasons,
        })
    }

    pub fn qualities(&self, k: &str) -> Result<Qualities, String> {
        let app = if kind(k)? == "tv" { "sonarr" } else { "radarr" };
        let all = self.call("GET", &format!("/service/{app}"), None)?;
        let s = all.as_array().into_iter().flatten().find(|s| s["isDefault"] == true && s["is4k"] != true).ok_or(format!("Seerr has no standard {app}"))?;
        let server = s["id"].as_u64().ok_or("Seerr gave no number for its server")?;
        let v = self.call("GET", &format!("/service/{app}/{server}"), None)?;
        Ok(Qualities {
            server, standard: s["activeProfileId"].as_u64().unwrap_or(0), current: None,
            list: v["profiles"].as_array().into_iter().flatten().filter_map(|p| Some((p["id"].as_u64()?, p["name"].as_str()?.to_string()))).collect(),
        })
    }

    /// quality: a server and one of its profiles, or None for Seerr's own choice
    pub fn request(&self, k: &str, id: u64, seasons: &[u64], quality: Option<(u64, u64)>) -> Result<(), String> {
        let mut body = json!({ "mediaType": kind(k)?, "mediaId": id });
        if k == "tv" {
            if seasons.is_empty() {
                return Err("Choose at least one season".into());
            }
            body["seasons"] = json!(seasons);
        }
        if let Some((server, profile)) = quality {
            body["serverId"] = server.into();
            body["profileId"] = profile.into();
            // Seerr compares this with the server, and takes another server when it is missing
            body["is4k"] = false.into();
        }
        self.call("POST", "/request", Some(body)).map(|_| ())
    }

    pub fn requests(&self, filter: &str, skip: u64) -> Result<Requests, String> {
        if !matches!(filter, "all" | "pending" | "processing" | "available" | "failed") {
            return Err(format!("Unknown filter {filter}"));
        }
        let v = self.call("GET", &format!("/request?take=20&skip={skip}&filter={filter}&sort=added"), None)?;
        // The list has only numbers, so the titles are read next to each other
        let items = thread::scope(|s| {
            let work: Vec<_> = v["results"].as_array().into_iter().flatten().map(|r| s.spawn(move || {
                let media = &r["media"];
                let k = r["type"].as_str().unwrap_or("");
                let found = media["tmdbId"].as_u64().zip(kind(k).ok())
                    .and_then(|(id, k)| self.call("GET", &format!("/{k}/{id}"), None).ok().map(|d| item(&d, k)));
                Request {
                    id: r["id"].as_u64().unwrap_or(0),
                    item: found,
                    status: r["status"].as_u64().unwrap_or(0),
                    media_status: media["status"].as_u64().unwrap_or(1),
                    seasons: r["seasons"].as_array().into_iter().flatten().filter_map(|s| s["seasonNumber"].as_u64()).collect(),
                    by: text(&r["requestedBy"], &["displayName", "username", "jellyfinUsername"]),
                    created: text(r, &["createdAt"]),
                }
            })).collect();
            work.into_iter().filter_map(|w| w.join().ok()).collect()
        });
        Ok(Requests { items, total: v["pageInfo"]["results"].as_u64().unwrap_or(0) })
    }

    pub fn request_action(&self, id: u64, action: &str) -> Result<(), String> {
        let (method, path) = match action {
            "approve" | "decline" | "retry" => ("POST", format!("/request/{id}/{action}")),
            "delete" => ("DELETE", format!("/request/{id}")),
            _ => return Err(format!("Unknown action {action}")),
        };
        self.call(method, &path, None).map(|_| ())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc;

    /// A pretend Seerr that gives one answer and hands back what it was sent
    fn pretend(code: u16, answer: &str) -> (Seerr, mpsc::Receiver<String>) {
        let (base, heard) = crate::system::pretend(code, answer);
        (Seerr { base: base + "/api/v1", key: "secret-key".into() }, heard)
    }

    #[test]
    fn a_show_is_requested_with_its_seasons() {
        let (s, heard) = pretend(201, "{}");
        s.request("tv", 1396, &[1, 3], None).unwrap();
        let sent = heard.recv().unwrap();
        assert!(sent.starts_with("POST /api/v1/request HTTP/1.0\r\n") && sent.contains("X-Api-Key: secret-key\r\n"), "{sent}");
        let body: Value = serde_json::from_str(sent.split_once("\r\n\r\n").unwrap().1).unwrap();
        assert_eq!(body, json!({"mediaType": "tv", "mediaId": 1396, "seasons": [1, 3]}));
    }

    #[test]
    fn refusals_are_told() {
        let (s, _heard) = pretend(409, r#"{"message":"Request for this media already exists."}"#);
        let e = s.request("movie", 19, &[], None).unwrap_err();
        assert!(e.contains("already exists") && !e.contains("secret-key"), "{e}");
        let (s, _heard) = pretend(202, r#"{"message":"No seasons available to request"}"#);
        assert!(s.request("tv", 1, &[1], None).is_err());
    }

    #[test]
    fn wrong_input_sends_nothing() {
        let s = Seerr { base: "http://127.0.0.1:1".into(), key: "k".into() };
        assert!(s.request("tv", 1, &[], None).unwrap_err().contains("season"));
        assert!(s.request("../user", 1, &[], None).unwrap_err().contains("Unknown kind"));
        assert!(s.request_action(1, "../../settings").unwrap_err().contains("Unknown action"));
        assert!(s.requests("x&take=9999", 0).err().unwrap().contains("Unknown filter"));
    }

    #[test]
    fn actions_use_the_right_call() {
        for (action, line) in [("approve", "POST /api/v1/request/7/approve "), ("decline", "POST /api/v1/request/7/decline "), ("retry", "POST /api/v1/request/7/retry "), ("delete", "DELETE /api/v1/request/7 ")] {
            let (s, heard) = pretend(if action == "delete" { 204 } else { 200 }, "");
            s.request_action(7, action).unwrap();
            assert!(heard.recv().unwrap().starts_with(line), "{action}");
        }
    }

    #[test]
    fn search_leaves_out_people_and_encodes() {
        let (s, heard) = pretend(200, r#"{"page":1,"totalPages":2,"results":[{"mediaType":"person","id":1,"name":"P"},
            {"mediaType":"movie","id":19,"title":"Metropolis","releaseDate":"1927-01-10","posterPath":"/a-b_1.jpg","mediaInfo":{"status":5}},
            {"mediaType":"tv","id":2,"name":"T","posterPath":"/../x?y"}]}"#);
        let p = s.discover("trending", "a&b é", 1).unwrap();
        assert!(heard.recv().unwrap().starts_with("GET /api/v1/search?query=a%26b%20%C3%A9&page=1 "));
        assert_eq!(p.items.iter().map(|i| (i.title.as_str(), i.year.as_str(), i.status, i.poster.is_some())).collect::<Vec<_>>(),
            [("Metropolis", "1927", 5, true), ("T", "", 1, false)]);
    }

    #[test]
    fn seasons_know_what_is_asked_for() {
        let (s, _heard) = pretend(200, r#"{"id":1,"name":"S","seasons":[{"seasonNumber":1,"episodeCount":3,"name":"One"},{"seasonNumber":2,"episodeCount":3},{"seasonNumber":3,"episodeCount":3},{"seasonNumber":4,"episodeCount":0}],
            "mediaInfo":{"status":4,"seasons":[{"seasonNumber":1,"status":5}],"requests":[{"status":2,"seasons":[{"seasonNumber":2}]},{"status":3,"seasons":[{"seasonNumber":3}]}]}}"#);
        assert_eq!(s.details("tv", 1).unwrap().seasons.iter().map(|s| (s.number, s.status)).collect::<Vec<_>>(), [(1, 5), (2, 2), (3, 1)]);
    }
}
