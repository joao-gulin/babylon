//! Indexers: the sites Prowlarr searches for Sonarr and Radarr.
//! Prowlarr's key and saved passwords stay here: the page only hears that something is saved.
use crate::{arr::read_key, system::api};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::{path::Path, sync::Mutex, thread};

pub struct Prowlarr {
    base: String,
    key: String,
}

#[derive(Serialize, Debug)]
pub struct Indexer {
    pub id: u64,
    /// The first two parts of the key in the catalogue. They stay the same when the user gives it another name
    pub site: String,
    pub name: String,
    pub enable: bool,
    pub usenet: bool,
    pub privacy: String,
    pub priority: u64,
    /// Prowlarr leaves it alone until then, after errors
    pub paused_until: Option<String>,
    pub searches: u64,
    pub failed: u64,
    /// Average answer time in milliseconds
    pub speed: u64,
    /// The Cloudflare helper it goes through
    pub helper: Option<String>,
    /// The site is known to check browsers, but no helper is set
    pub wants_helper: bool,
}

/// One of the sites Prowlarr knows how to search
#[derive(Serialize, Debug)]
pub struct Known {
    pub key: String,
    pub name: String,
    pub about: String,
    pub language: String,
    pub usenet: bool,
    pub privacy: String,
}

#[derive(Serialize, Debug, Clone)]
pub struct Helper {
    pub name: String,
    pub tag: u64,
}

#[derive(Serialize, Debug)]
pub struct Form {
    pub name: String,
    pub about: String,
    pub enable: bool,
    pub priority: u64,
    /// Tag of the chosen Cloudflare helper
    pub helper: Option<u64>,
    pub helpers: Vec<Helper>,
    pub fields: Vec<Field>,
}

#[derive(Serialize, Debug)]
pub struct Field {
    pub name: String,
    pub label: String,
    pub help: String,
    /// textbox, password, number, checkbox, select, info or cardigannCaptcha
    pub kind: String,
    pub advanced: bool,
    pub value: Value,
    /// A password is saved already, but not told
    pub saved: bool,
    /// Name and value pairs for a select
    pub options: Vec<(String, Value)>,
}

/// What the page sends back
#[derive(Deserialize)]
pub struct Filled {
    pub name: String,
    pub enable: bool,
    pub priority: u64,
    /// Find out whether a Cloudflare helper is needed, and which one works
    #[serde(default)]
    pub auto: bool,
    pub helper: Option<u64>,
    pub values: Map<String, Value>,
}

fn list(v: &Value) -> impl Iterator<Item = &Value> {
    v.as_array().into_iter().flatten()
}
fn text(v: &Value) -> String {
    v.as_str().unwrap_or("").to_string()
}
fn known_key(v: &Value) -> String {
    format!("{}|{}", site(v), text(&v["name"]))
}
fn site(v: &Value) -> String {
    [&v["implementation"], &v["definitionName"]].map(text).join("|")
}
fn secret(f: &Value) -> bool {
    let name = f["name"].as_str().unwrap_or("").to_lowercase();
    f["type"] == "password" || !matches!(f["privacy"].as_str(), None | Some("normal")) || ["cookie", "passkey", "apikey", "token"].iter().any(|w| name.contains(w))
}
fn shown(f: &Value) -> bool {
    // The note about FlareSolverr is for people who set tags by hand
    f["hidden"].as_str().unwrap_or("visible") == "visible" && f["name"] != ASKS
}
/// Prowlarr's catalogue has this note on sites that check browsers
const ASKS: &str = "info_flaresolverr";
/// The profile in Prowlarr of an indexer that is not asked for what is new
const SEARCHES: &str = "Searches only (Babylon)";
fn asks_for_helper(v: &Value) -> bool {
    list(&v["fields"]).any(|f| f["name"] == ASKS)
}
/// Whether it has films, and usual shows. One with only anime does not tell of other shows.
fn films_and_shows(v: &Value) -> [bool; 2] {
    let ids: Vec<u64> = list(&v["capabilities"]["categories"]).flat_map(|c| std::iter::once(c).chain(list(&c["subCategories"]))).filter_map(|c| c["id"].as_u64()).collect();
    [ids.contains(&2000), [5030, 5040, 5045].iter().any(|i| ids.contains(i))]
}
fn tags(v: &Value) -> Vec<u64> {
    list(&v["tags"]).filter_map(Value::as_u64).collect()
}
fn current<'a>(v: &Value, helpers: &'a [Helper]) -> Option<&'a Helper> {
    let tags = tags(v);
    helpers.iter().find(|h| tags.contains(&h.tag))
}
/// The same indexer with this helper, or none. Other tags stay.
fn with_helper(v: &Value, helpers: &[Helper], helper: Option<u64>) -> Value {
    let mut tags: Vec<u64> = tags(v).into_iter().filter(|t| !helpers.iter().any(|h| h.tag == *t)).collect();
    tags.extend(helper);
    let mut v = v.clone();
    v["tags"] = json!(tags);
    v
}
/// Would another helper change this answer? A wrong password would only be sent again.
fn blocked(why: &str, helped: bool) -> bool {
    let why = why.to_lowercase();
    why.contains("cloudflare") || helped && ["flaresolverr", "trawl", "timed out", "timeout", "canceled"].iter().any(|w| why.contains(w))
}
/// Prowlarr's notes hold small pieces of HTML
fn plain(html: &str) -> String {
    let mut out = String::new();
    let mut inside = false;
    for c in html.replace("<br>", "\n").replace("<li>", "\n- ").chars() {
        match c {
            '<' => inside = true,
            '>' if inside => inside = false,
            c if !inside => out.push(c),
            _ => {}
        }
    }
    out.replace("&nbsp;", " ").replace("&quot;", "\"").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").trim().to_string()
}

fn form(v: &Value, helpers: Vec<Helper>, new: bool) -> Form {
    let fields = list(&v["fields"]).filter(|f| shown(f)).map(|f| {
        let (kind, name) = (text(&f["type"]), text(&f["name"]));
        let mut value = if f["value"].is_null() { f["defaultValue"].clone() } else { f["value"].clone() };
        let mut options: Vec<(String, Value)> = list(&f["selectOptions"]).map(|o| (text(&o["name"]), o["value"].clone())).collect();
        if name == "baseUrl" && kind == "select" {
            options = list(&v["indexerUrls"]).map(|u| (text(u), u.clone())).collect();
            // An address that is no longer in the list must not be lost
            if value.is_string() && value != "" && !options.iter().any(|(_, o)| *o == value) {
                options.push((text(&value), value.clone()));
            }
            if value.is_null() { value = v["indexerUrls"][0].clone(); }
        }
        let saved = !new && secret(f) && !value.is_null() && value != "";
        if kind == "info" { value = plain(value.as_str().unwrap_or("")).into(); }
        if saved { value = "".into(); }
        Field { name, label: text(&f["label"]), help: plain(f["helpText"].as_str().unwrap_or("")), kind, advanced: f["advanced"] == true, value, saved, options }
    }).collect();
    Form {
        name: text(&v["name"]), about: text(&v["description"]), enable: new || v["enable"] == true, priority: v["priority"].as_u64().unwrap_or(25),
        helper: current(v, &helpers).map(|h| h.tag), helpers, fields,
    }
}

fn fill(v: &mut Value, filled: &Filled, helpers: &[Helper]) -> Result<(), String> {
    if filled.name.trim().is_empty() || !(1..=50).contains(&filled.priority) {
        return Err("It needs a name and a priority from 1 to 50".into());
    }
    if filled.helper.is_some_and(|t| !helpers.iter().any(|h| h.tag == t)) {
        return Err("Unknown Cloudflare helper".into());
    }
    if !filled.auto { *v = with_helper(v, helpers, filled.helper); }
    v["name"] = filled.name.trim().into();
    v["enable"] = filled.enable.into();
    v["priority"] = filled.priority.into();
    for f in v["fields"].as_array_mut().into_iter().flatten() {
        let Some(value) = f["name"].as_str().and_then(|n| filled.values.get(n)) else { continue };
        // An empty password means: keep the saved one
        if !shown(f) || f["type"] == "info" || (secret(f) && (value.is_null() || value == "")) {
            continue;
        }
        f["value"] = value.clone();
    }
    Ok(())
}

impl Prowlarr {
    pub fn new(root: &Path, address: &str) -> Result<Self, String> {
        Ok(Self { base: format!("{}/api/v1", address.trim_end_matches('/')), key: read_key(root, "prowlarr")? })
    }

    fn call(&self, method: &str, path: &str, body: Option<Value>) -> Result<Value, String> {
        // Saving and testing visit the site itself, sometimes through a Cloudflare helper
        let (code, value) = api("Prowlarr", method, &format!("{}{path}", self.base), &self.key, body, 150)?;
        if (200..300).contains(&code) {
            return Ok(value);
        }
        let mut why: Vec<String> = list(&value).map(|e| text(&e["errorMessage"])).filter(|e| !e.is_empty()).collect();
        if why.is_empty() { why.push(value["message"].as_str().unwrap_or("no reason given").into()); }
        Err(format!("Prowlarr said no: {} ({code})", why.join(" ")))
    }

    pub fn indexers(&self) -> Result<Vec<Indexer>, String> {
        let (all, status, stats, helpers) = thread::scope(|s| {
            let helpers = s.spawn(|| self.helpers());
            let (status, stats) = (s.spawn(|| self.call("GET", "/indexerstatus", None)), s.spawn(|| self.call("GET", "/indexerstats", None)));
            // Only extras: without them the list is still useful
            let extra = |j: thread::ScopedJoinHandle<Result<Value, String>>| j.join().ok().and_then(Result::ok).unwrap_or(Value::Null);
            (self.call("GET", "/indexer", None), extra(status), extra(stats), helpers.join().unwrap_or_default())
        });
        let mut out: Vec<Indexer> = list(&all?).filter_map(|v| {
            let id = v["id"].as_u64()?;
            let number = |s: &Value, keys: &[&str]| keys.iter().filter_map(|k| s[*k].as_u64()).sum::<u64>();
            let s = list(&stats["indexers"]).find(|s| s["indexerId"] == id).unwrap_or(&Value::Null);
            Some(Indexer {
                id, site: site(v), name: text(&v["name"]), enable: v["enable"] == true, usenet: v["protocol"] == "usenet", privacy: text(&v["privacy"]),
                priority: v["priority"].as_u64().unwrap_or(25),
                paused_until: list(&status).find(|s| s["indexerId"] == id).and_then(|s| s["disabledTill"].as_str()).map(String::from),
                searches: number(s, &["numberOfQueries", "numberOfRssQueries"]), failed: number(s, &["numberOfFailedQueries", "numberOfFailedRssQueries"]),
                speed: number(s, &["averageResponseTime"]),
                helper: current(v, &helpers).map(|h| h.name.clone()), wants_helper: !helpers.is_empty() && asks_for_helper(v) && current(v, &helpers).is_none(),
            })
        }).collect();
        out.sort_by_key(|i| i.name.to_lowercase());
        Ok(out)
    }

    pub fn known(&self) -> Result<Vec<Known>, String> {
        let mut out: Vec<Known> = list(&self.call("GET", "/indexer/schema", None)?).map(|v| Known {
            key: known_key(v), name: text(&v["name"]), about: text(&v["description"]), language: text(&v["language"]),
            usenet: v["protocol"] == "usenet", privacy: text(&v["privacy"]),
        }).collect();
        out.sort_by_key(|k| k.name.to_lowercase());
        Ok(out)
    }

    fn helpers(&self) -> Vec<Helper> {
        // A helper works for the indexers that share its tag
        self.call("GET", "/indexerproxy", None).ok().iter().flat_map(list)
            .filter_map(|p| Some(Helper { name: text(&p["name"]), tag: p["tags"][0].as_u64()? })).collect()
    }

    /// A saved indexer, or an empty one from the catalogue
    fn find(&self, id: Option<u64>, key: &str) -> Result<Value, String> {
        match id {
            Some(id) => self.call("GET", &format!("/indexer/{id}"), None),
            None => list(&self.call("GET", "/indexer/schema", None)?).find(|v| known_key(v) == key).cloned().ok_or("Prowlarr does not know this indexer".into()),
        }
    }

    pub fn form(&self, id: Option<u64>, key: &str) -> Result<Form, String> {
        Ok(form(&self.find(id, key)?, self.helpers(), id.is_none()))
    }

    /// Prowlarr tests it first. With force it is saved even when that fails.
    pub fn save(&self, id: Option<u64>, key: &str, filled: &Filled, force: bool) -> Result<(), String> {
        let mut v = self.find(id, key)?;
        fill(&mut v, filled, &self.helpers())?;
        if v["appProfileId"].as_u64().unwrap_or(0) == 0 {
            v["appProfileId"] = self.call("GET", "/appprofile", None)?[0]["id"].clone();
        }
        let (method, path) = match id {
            Some(id) => ("PUT", format!("/indexer/{id}")),
            None => ("POST", "/indexer".into()),
        };
        if !filled.auto {
            return self.call(method, &format!("{path}?forceSave={force}"), Some(v)).map(|_| ());
        }
        let helpers = self.helpers();
        if force {
            // Saved without a test: go by what the catalogue says
            let helper = current(&v, &helpers).or(helpers.first().filter(|_| asks_for_helper(&v))).map(|h| h.tag);
            return self.call(method, &format!("{path}?forceSave=true"), Some(with_helper(&v, &helpers, helper))).map(|_| ());
        }
        if id.is_none() && !asks_for_helper(&v) {
            // Prowlarr lends an unsaved indexer FlareSolverr without saying so. Only a saved one shows whether it can do without.
            self.test(&v)?;
            let new = self.call("POST", "/indexer?forceSave=true", Some(v))?;
            let id = new["id"].as_u64().ok_or("Prowlarr did not say where it saved this")?;
            return self.repair(&new, &helpers).inspect_err(|_| { let _ = self.action(id, "delete"); });
        }
        let v = self.working(&v, &helpers)?;
        self.call(method, &format!("{path}?forceSave=true"), Some(v)).map(|_| ())
    }

    /// FlareSolverr opens a browser each time Sonarr and Radarr look for new releases, day and night. Such an indexer is only
    /// for searches, as long as others tell what is new, for films as well as shows. Looks at all of them again after each
    /// change, so that one also gets its old job back. What does not work out here waits for the next time.
    pub fn settle(&self) {
        static ONE: Mutex<()> = Mutex::new(());  // "Test all" comes here several times at once
        let _one = ONE.lock().unwrap_or_else(|e| e.into_inner());
        let helpers = self.helpers();
        let (Ok(profiles), Ok(all)) = (self.call("GET", "/appprofile", None), self.call("GET", "/indexer", None)) else { return };
        let slow = |v: &Value| current(v, &helpers).is_some_and(|h| h.name.eq_ignore_ascii_case("flaresolverr"));
        let usual = profiles[0]["id"].clone();
        let mut ours = list(&profiles).find(|p| p["name"] == SEARCHES).map(|p| p["id"].clone());
        let tells = |v: &Value| v["enable"] == true && !slow(v) && (ours.as_ref() == Some(&v["appProfileId"]) || list(&profiles).any(|p| p["id"] == v["appProfileId"] && p["enableRss"] == true));
        let told: Vec<bool> = (0..2).map(|kind| list(&all).any(|v| tells(v) && films_and_shows(v)[kind])).collect();
        for v in list(&all) {
            let has = films_and_shows(v);
            let quiet = slow(v) && has != [false; 2] && (0..2).all(|kind| !has[kind] || told[kind]);
            // A profile that somebody chose stays
            let profile = if quiet && v["appProfileId"] == usual {
                if ours.is_none() {
                    let new = json!({"name": SEARCHES, "enableRss": false, "enableAutomaticSearch": true, "enableInteractiveSearch": true, "minimumSeeders": profiles[0]["minimumSeeders"]});
                    ours = self.call("POST", "/appprofile", Some(new)).ok().map(|p| p["id"].clone()).filter(Value::is_u64);
                }
                ours.clone()
            } else if !quiet && ours.as_ref() == Some(&v["appProfileId"]) { Some(usual.clone()) } else { None };
            if let Some(id) = profile {
                let mut v = v.clone();
                v["appProfileId"] = id;
                let _ = self.call("PUT", &format!("/indexer/{}?forceSave=true", v["id"]), Some(v));
            }
        }
    }

    fn test(&self, v: &Value) -> Result<(), String> {
        self.call("POST", "/indexer/test", Some(v.clone())).map(|_| ())
    }

    /// Try the indexer as it is, then with each helper, and give back the one that works
    fn working(&self, v: &Value, helpers: &[Helper]) -> Result<Value, String> {
        let now = current(v, helpers).map(|h| h.tag);
        let mut order = vec![now];
        if now.is_none() && asks_for_helper(v) { order.clear(); }
        order.extend(helpers.iter().map(|h| Some(h.tag)).filter(|t| *t != now));
        if order.is_empty() { order.push(None); }
        let mut why = String::new();
        for helper in order {
            let next = with_helper(v, helpers, helper);
            match self.test(&next) {
                Ok(()) => return Ok(next),
                Err(e) => {
                    let again = blocked(&e, helper.is_some());
                    why = e;
                    if !again { break; }
                }
            }
        }
        if helpers.is_empty() && blocked(&why, false) { why += " No Cloudflare helper is linked: run scripts/setup-prowlarr.py"; }
        Err(why)
    }

    /// Test a saved indexer, and save it again when it needs another helper
    fn repair(&self, v: &Value, helpers: &[Helper]) -> Result<(), String> {
        let good = self.working(v, helpers)?;
        if tags(&good) == tags(v) { return Ok(()); }
        self.call("PUT", &format!("/indexer/{}?forceSave=true", v["id"]), Some(good)).map(|_| ())
    }

    pub fn action(&self, id: u64, action: &str) -> Result<(), String> {
        let path = format!("/indexer/{id}");
        match action {
            "delete" => self.call("DELETE", &path, None),
            "test" => return self.repair(&self.call("GET", &path, None)?, &self.helpers()),
            "on" | "off" => {
                let mut v = self.call("GET", &path, None)?;
                v["enable"] = (action == "on").into();
                self.call("PUT", &format!("{path}?forceSave=true"), Some(v))
            }
            _ => return Err(format!("Unknown action {action}")),
        }.map(|_| ())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::system::pretend;

    fn site() -> Value {
        json!({"name": "Site", "enable": false, "priority": 25, "tags": [7, 9], "indexerUrls": ["https://a/", "https://b/"], "fields": [
            {"name": "definitionFile", "type": "textbox", "hidden": "hidden", "value": "site"},
            {"name": "baseUrl", "type": "select", "label": "Base Url", "privacy": "normal"},
            {"name": "username", "type": "textbox", "privacy": "userName", "value": "me"},
            {"name": "password", "type": "password", "privacy": "normal", "value": "hunter2"},
            {"name": "cookie", "type": "textbox", "privacy": "normal", "value": "uid=1"},
            {"name": "info", "type": "info", "value": "See <a href=\"https://x\">the <b>site</b></a>.<br>A &amp; B"},
            {"name": "sort", "type": "select", "privacy": "normal", "value": 2, "selectOptions": [{"value": 2, "name": "Seeders"}]}]})
    }
    fn helper() -> Vec<Helper> {
        vec![Helper { name: "FlareSolverr".into(), tag: 9 }, Helper { name: "Trawl".into(), tag: 3 }]
    }
    fn filled(values: Value) -> Filled {
        Filled { name: "Mine".into(), enable: true, priority: 10, auto: false, helper: Some(3), values: values.as_object().unwrap().clone() }
    }

    #[test]
    fn saved_passwords_are_not_told() {
        let f = form(&site(), helper(), false);
        let told = serde_json::to_string(&f).unwrap();
        assert!(!told.contains("hunter2") && !told.contains("uid=1") && !told.contains("definitionFile"), "{told}");
        assert_eq!(f.fields.iter().filter(|x| x.saved).map(|x| x.name.as_str()).collect::<Vec<_>>(), ["username", "password", "cookie"]);
        assert_eq!((f.helper, f.fields[0].value.as_str(), f.fields[0].options.len()), (Some(9), Some("https://a/"), 2));
        assert_eq!(f.fields[4].value, "See the site.\nA & B");
    }

    #[test]
    fn empty_passwords_keep_the_saved_one() {
        let mut v = site();
        fill(&mut v, &filled(json!({"username": "you", "password": "", "cookie": null, "sort": 4, "definitionFile": "evil", "new": 1})), &helper()).unwrap();
        let value = |n: &str| list(&v["fields"]).find(|f| f["name"] == n).map(|f| f["value"].clone());
        assert_eq!([value("username"), value("password"), value("cookie"), value("sort"), value("definitionFile"), value("new")],
            [Some(json!("you")), Some(json!("hunter2")), Some(json!("uid=1")), Some(json!(4)), Some(json!("site")), None]);
        // Other tags stay, only the helper changes
        assert_eq!((v["tags"].clone(), v["name"].clone(), v["enable"].clone(), v["priority"].clone()), (json!([7, 3]), json!("Mine"), json!(true), json!(10)));
        assert!(fill(&mut site(), &Filled { helper: Some(99), ..filled(json!({})) }, &helper()).is_err());
        assert!(fill(&mut site(), &Filled { priority: 0, ..filled(json!({})) }, &helper()).is_err());
    }

    /// A Prowlarr where only some tags get through. Gives back what was asked of it.
    fn site_behind(works: &'static [u64], error: &'static str) -> (Prowlarr, std::sync::Arc<std::sync::Mutex<Vec<String>>>) {
        use std::io::{BufRead, BufReader, Read, Write};
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", l.local_addr().unwrap());
        let heard = std::sync::Arc::new(std::sync::Mutex::new(vec![]));
        let log = heard.clone();
        thread::spawn(move || for s in l.incoming() {
            let mut s = BufReader::new(s.unwrap());
            let (mut first, mut long) = (String::new(), 0);
            s.read_line(&mut first).unwrap();
            loop {
                let mut h = String::new();
                s.read_line(&mut h).unwrap();
                if let Some(n) = h.to_lowercase().strip_prefix("content-length:") { long = n.trim().parse().unwrap(); }
                if h.trim().is_empty() { break; }
            }
            let mut body = vec![0; long];
            s.read_exact(&mut body).unwrap();
            let v: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
            let what = first.rsplit_once(' ').unwrap().0.to_string();
            log.lock().unwrap().push(format!("{what} {}", v["tags"]));
            // Like the real one: an unsaved indexer without a helper gets one in secret
            let ok = !what.contains("/indexer/test") || works.iter().any(|t| tags(&v).contains(t)) || (v["id"].is_null() && !works.is_empty());
            let mut saved = v.clone();
            if ok && !v.is_null() { saved["id"] = 5.into(); }
            let (code, out) = if ok { ("200 OK", saved.to_string()) } else { ("400 Bad Request", json!([{"errorMessage": error}]).to_string()) };
            write!(s.get_mut(), "HTTP/1.1 {code}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{out}", out.len()).unwrap();
        });
        (Prowlarr { base, key: "k".into() }, heard)
    }
    const CF: &str = "Unable to access x, blocked by CloudFlare Protection.";

    /// What settle() changes in a Prowlarr with these indexers: "id>profile"
    fn settled(all: Value, ours: bool) -> Vec<String> {
        use std::io::{BufRead, BufReader, Read, Write};
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let p = Prowlarr { base: format!("http://{}", l.local_addr().unwrap()), key: String::new() };
        let heard = std::sync::Arc::new(std::sync::Mutex::new(vec![]));
        let log = heard.clone();
        thread::spawn(move || for s in l.incoming() {
            let mut s = BufReader::new(s.unwrap());
            let (mut first, mut long) = (String::new(), 0);
            s.read_line(&mut first).unwrap();
            loop {
                let mut h = String::new();
                s.read_line(&mut h).unwrap();
                if let Some(n) = h.to_lowercase().strip_prefix("content-length:") { long = n.trim().parse().unwrap(); }
                if h.trim().is_empty() { break; }
            }
            let mut body = vec![0; long];
            s.read_exact(&mut body).unwrap();
            let v: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
            let mut profiles = vec![json!({"id": 1, "name": "Standard", "enableRss": true, "minimumSeeders": 3}), json!({"id": 2, "name": "Mine", "enableRss": true})];
            if ours { profiles.push(json!({"id": 4, "name": SEARCHES, "enableRss": false})); }
            let out = match first.split(' ').take(2).collect::<Vec<_>>()[..] {
                ["GET", path] if path.ends_with("/indexerproxy") => json!([{"name": "FlareSolverr", "tags": [9]}, {"name": "Trawl", "tags": [3]}]),
                ["GET", path] if path.ends_with("/appprofile") => json!(profiles),
                ["GET", _] => all.clone(),
                ["POST", _] => { log.lock().unwrap().push(format!("new {} {} {}", v["enableRss"], v["enableAutomaticSearch"], v["minimumSeeders"])); json!({"id": 8}) }
                _ => { log.lock().unwrap().push(format!("{}>{}", v["id"], v["appProfileId"])); v }
            }.to_string();
            write!(s.get_mut(), "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{out}", out.len()).unwrap();
        });
        p.settle();
        let out = heard.lock().unwrap().clone();
        out
    }

    #[test]
    fn a_browser_is_only_opened_for_searches() {
        let site = |id: u64, on: bool, tags: Value, profile: u64, kinds: &[u64]| json!({"id": id, "enable": on, "tags": tags, "appProfileId": profile,
            "capabilities": {"categories": [{"id": 1, "subCategories": kinds.iter().map(|k| json!({"id": k})).collect::<Vec<_>>()}]}});
        let (all, films, shows, anime): (&[u64], &[u64], &[u64], &[u64]) = (&[2000, 5000, 5040], &[2000], &[5000, 5030], &[5000, 5070]);
        let slow = |profile| site(5, true, json!([7, 9]), profile, all);
        let none: Vec<String> = vec![];
        assert_eq!(settled(json!([slow(1), site(6, true, json!([]), 1, all)]), true), ["5>4"]);
        assert_eq!(settled(json!([slow(1), site(6, true, json!([3]), 1, all)]), false), ["new false true 3", "5>8"], "Trawl is light");
        assert_eq!(settled(json!([slow(1), site(6, true, json!([]), 1, films), site(7, true, json!([]), 1, shows)]), true), ["5>4"]);
        assert_eq!(settled(json!([slow(4), site(6, true, json!([]), 1, all)]), true), none);
        assert_eq!(settled(json!([slow(2), site(6, true, json!([]), 1, all)]), true), none, "a profile that somebody chose");
        // Somebody must tell what is new, of films and of shows. Those that were quiet speak again
        for others in [vec![], vec![site(6, false, json!([]), 1, all)], vec![site(6, true, json!([]), 1, films)], vec![site(6, true, json!([]), 1, films), site(7, true, json!([]), 1, anime)], vec![site(6, true, json!([]), 1, shows)]] {
            assert_eq!(settled(json!([vec![slow(1)], others.clone()].concat()), true), none);
            assert_eq!(settled(json!([vec![slow(4)], others].concat()), true), ["5>1"]);
        }
        // Another helper, or none, since
        assert_eq!(settled(json!([site(5, true, json!([3]), 4, all), slow(1)]), true).len(), 2);
        assert_eq!(settled(json!([]), true), none);
    }

    #[test]
    fn the_helper_that_works_is_found() {
        let asks = json!({"id": 5, "tags": [7], "fields": [{"name": ASKS, "type": "info"}]});
        // Straight to the helpers when the catalogue says so; other tags stay
        let (p, heard) = site_behind(&[3], CF);
        p.repair(&asks, &helper()).unwrap();
        assert_eq!(*heard.lock().unwrap(), ["POST /indexer/test [7,9]", "POST /indexer/test [7,3]", "PUT /indexer/5?forceSave=true [7,3]"]);
        // One that works is not touched
        let (p, heard) = site_behind(&[3], CF);
        p.repair(&json!({"id": 5, "tags": [3]}), &helper()).unwrap();
        assert_eq!(*heard.lock().unwrap(), ["POST /indexer/test [3]"]);
        // A wrong password is sent once
        let (p, heard) = site_behind(&[], "Wrong password");
        assert!(p.repair(&json!({"id": 5, "tags": []}), &helper()).unwrap_err().contains("Wrong password"));
        assert_eq!(heard.lock().unwrap().len(), 1);
        // Nothing works: nothing is saved
        let (p, heard) = site_behind(&[], CF);
        assert!(p.repair(&asks, &helper()).is_err());
        assert!(!heard.lock().unwrap().iter().any(|h| h.starts_with("PUT")));
        assert!(p.repair(&asks, &[]).unwrap_err().contains("setup-prowlarr.py"));
    }

    #[test]
    fn the_secret_loan_is_seen_through() {
        // The unsaved test passes, but the saved indexer is blocked
        let (p, heard) = site_behind(&[9], CF);
        let v = json!({"tags": [], "fields": []});
        p.test(&v).unwrap();
        let new = p.call("POST", "/indexer?forceSave=true", Some(v)).unwrap();
        p.repair(&new, &helper()).unwrap();
        assert_eq!(heard.lock().unwrap().last().unwrap(), "PUT /indexer/5?forceSave=true [9]");
        assert!(!shown(&json!({"name": ASKS})));
    }

    /// On a throwaway Prowlarr with both helpers linked. BABYLON_TEST_PROWLARR is its address, BABYLON_TEST_ROOT has config/prowlarr/config.xml.
    #[test]
    #[ignore]
    fn throwaway_prowlarr_finds_a_helper() {
        let p = Prowlarr::new(Path::new(&std::env::var("BABYLON_TEST_ROOT").unwrap()), &std::env::var("BABYLON_TEST_PROWLARR").unwrap()).unwrap();
        let known = p.known().unwrap();
        for name in std::env::var("BABYLON_TEST_SITES").unwrap().split(',') {
            let key = &known.iter().find(|k| k.name == name).unwrap().key;
            let f = Filled { name: name.into(), enable: true, priority: 25, auto: true, helper: None, values: Map::new() };
            let saved = p.save(None, key, &f, false);
            let now = p.indexers().unwrap().into_iter().find(|i| i.name == name);
            println!("{name}: {saved:?}, saved {}, helper {:?}", now.is_some(), now.as_ref().and_then(|i| i.helper.clone()));
            assert_eq!(saved.is_ok(), now.is_some());
            let Some(i) = now else { continue };
            // Take the tag away, as if it was added on Prowlarr's own page
            let mut v = p.find(Some(i.id), "").unwrap();
            v["tags"] = json!([]);
            p.call("PUT", &format!("/indexer/{}?forceSave=true", i.id), Some(v)).unwrap();
            let bare = p.indexers().unwrap().into_iter().find(|i| i.name == name).unwrap();
            println!("  without tag: wants helper {}; test: {:?}; helper after it {:?}", bare.wants_helper, p.action(i.id, "test"), p.indexers().unwrap().into_iter().find(|i| i.name == name).unwrap().helper);
        }
    }

    #[test]
    fn refusals_are_told() {
        let (base, _heard) = pretend(400, r#"[{"errorMessage":"Unable to connect."},{"errorMessage":"Check the address."}]"#);
        let p = Prowlarr { base, key: "k".into() };
        assert_eq!(p.action(3, "delete").unwrap_err(), "Prowlarr said no: Unable to connect. Check the address. (400)");
        assert!(p.action(3, "../x").unwrap_err().contains("Unknown action"));
    }
}
