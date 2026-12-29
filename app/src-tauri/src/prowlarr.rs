//! Indexers: the sites Prowlarr searches for Sonarr and Radarr.
//! Prowlarr's key and saved passwords stay here: the page only hears that something is saved.
use crate::{arr::read_key, system::api};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::{path::Path, thread};

pub struct Prowlarr {
    base: String,
    key: String,
}

#[derive(Serialize, Debug)]
pub struct Indexer {
    pub id: u64,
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

#[derive(Serialize, Debug)]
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
    [&v["implementation"], &v["definitionName"], &v["name"]].map(text).join("|")
}
fn secret(f: &Value) -> bool {
    let name = f["name"].as_str().unwrap_or("").to_lowercase();
    f["type"] == "password" || !matches!(f["privacy"].as_str(), None | Some("normal")) || ["cookie", "passkey", "apikey", "token"].iter().any(|w| name.contains(w))
}
fn shown(f: &Value) -> bool {
    f["hidden"].as_str().unwrap_or("visible") == "visible"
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
    let tags: Vec<u64> = list(&v["tags"]).filter_map(Value::as_u64).collect();
    Form {
        name: text(&v["name"]), about: text(&v["description"]), enable: new || v["enable"] == true, priority: v["priority"].as_u64().unwrap_or(25),
        helper: helpers.iter().map(|h| h.tag).find(|t| tags.contains(t)), helpers, fields,
    }
}

fn fill(v: &mut Value, filled: &Filled, helpers: &[Helper]) -> Result<(), String> {
    if filled.name.trim().is_empty() || !(1..=50).contains(&filled.priority) {
        return Err("It needs a name and a priority from 1 to 50".into());
    }
    if filled.helper.is_some_and(|t| !helpers.iter().any(|h| h.tag == t)) {
        return Err("Unknown Cloudflare helper".into());
    }
    let mut tags: Vec<u64> = list(&v["tags"]).filter_map(Value::as_u64).filter(|t| !helpers.iter().any(|h| h.tag == *t)).collect();
    tags.extend(filled.helper);
    v["tags"] = json!(tags);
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
        let (all, status, stats) = thread::scope(|s| {
            let (status, stats) = (s.spawn(|| self.call("GET", "/indexerstatus", None)), s.spawn(|| self.call("GET", "/indexerstats", None)));
            // Only extras: without them the list is still useful
            let extra = |j: thread::ScopedJoinHandle<Result<Value, String>>| j.join().ok().and_then(Result::ok).unwrap_or(Value::Null);
            (self.call("GET", "/indexer", None), extra(status), extra(stats))
        });
        let mut out: Vec<Indexer> = list(&all?).filter_map(|v| {
            let id = v["id"].as_u64()?;
            let number = |s: &Value, keys: &[&str]| keys.iter().filter_map(|k| s[*k].as_u64()).sum::<u64>();
            let s = list(&stats["indexers"]).find(|s| s["indexerId"] == id).unwrap_or(&Value::Null);
            Some(Indexer {
                id, name: text(&v["name"]), enable: v["enable"] == true, usenet: v["protocol"] == "usenet", privacy: text(&v["privacy"]),
                priority: v["priority"].as_u64().unwrap_or(25),
                paused_until: list(&status).find(|s| s["indexerId"] == id).and_then(|s| s["disabledTill"].as_str()).map(String::from),
                searches: number(s, &["numberOfQueries", "numberOfRssQueries"]), failed: number(s, &["numberOfFailedQueries", "numberOfFailedRssQueries"]),
                speed: number(s, &["averageResponseTime"]),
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
        self.call(method, &format!("{path}?forceSave={force}"), Some(v)).map(|_| ())
    }

    pub fn action(&self, id: u64, action: &str) -> Result<(), String> {
        let path = format!("/indexer/{id}");
        match action {
            "delete" => self.call("DELETE", &path, None),
            "test" => self.call("POST", "/indexer/test", Some(self.call("GET", &path, None)?)),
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
        Filled { name: "Mine".into(), enable: true, priority: 10, helper: Some(3), values: values.as_object().unwrap().clone() }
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

    #[test]
    fn refusals_are_told() {
        let (base, _heard) = pretend(400, r#"[{"errorMessage":"Unable to connect."},{"errorMessage":"Check the address."}]"#);
        let p = Prowlarr { base, key: "k".into() };
        assert_eq!(p.action(3, "delete").unwrap_err(), "Prowlarr said no: Unable to connect. Check the address. (400)");
        assert!(p.action(3, "../x").unwrap_err().contains("Unknown action"));
    }
}
