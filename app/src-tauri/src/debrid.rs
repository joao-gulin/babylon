//! Debrid services. Decypharr can use several side by side; Babylon checks a key and hands it over.
//! Keys go from the page to here and never back.
use crate::{settings, system::http};
use serde::Serialize;
use serde_json::{json, Map, Value};
use std::{fs, io::Write, path::Path, process::{Command, Stdio}, thread, time::{Duration, SystemTime, UNIX_EPOCH}};

pub struct Service {
    /// Decypharr's name for it
    pub id: &'static str,
    pub name: &'static str,
    /// Its line in .env, which scripts/setup-decypharr.py reads on a new install
    pub env: &'static str,
    /// Where people find their key
    page: &'static str,
    account: &'static str,
}

pub const SERVICES: [Service; 5] = [
    Service { id: "torbox", name: "TorBox", env: "TORBOX_API_KEY", page: "torbox.app, Settings", account: "https://api.torbox.app/v1/api/user/me" },
    Service { id: "realdebrid", name: "Real-Debrid", env: "REALDEBRID_API_KEY", page: "real-debrid.com/apitoken", account: "https://api.real-debrid.com/rest/1.0/user" },
    Service { id: "alldebrid", name: "AllDebrid", env: "ALLDEBRID_API_KEY", page: "alldebrid.com/apikeys", account: "https://api.alldebrid.com/v4/user" },
    Service { id: "premiumize", name: "Premiumize", env: "PREMIUMIZE_API_KEY", page: "premiumize.me/account", account: "https://www.premiumize.me/api/account/info" },
    Service { id: "debridlink", name: "Debrid-Link", env: "DEBRIDLINK_API_KEY", page: "debrid-link.com/webapp/apikey", account: "https://debrid-link.com/api/v2/account/infos" },
];

#[derive(Serialize)]
pub struct State {
    pub id: &'static str,
    pub name: &'static str,
    pub page: &'static str,
    pub connected: bool,
    pub account: Option<Account>,
    /// Why the account could not be read
    pub problem: Option<String>,
}

#[derive(Serialize, Debug, PartialEq)]
pub struct Account {
    pub paid: bool,
    /// Milliseconds since 1970, or a time in text
    pub until: Value,
}

fn service(id: &str) -> Result<&'static Service, String> {
    SERVICES.iter().find(|s| s.id == id).ok_or(format!("Unknown service {id}"))
}

fn read_account(id: &str, code: u16, v: &Value, now: f64) -> Result<Account, String> {
    let refused = matches!(code, 401 | 403) || v["status"] == "error" || v["success"] == false;
    if refused {
        return Err("The key was refused. Copy it again from the service's page.".into());
    }
    if code != 200 {
        return Err(format!("The service answered with error {code}. Try again later."));
    }
    let seconds = |x: &Value| x.as_f64().filter(|s| *s > 0.0).map(|s| json!(s * 1000.0)).unwrap_or(Value::Null);
    Ok(match id {
        "torbox" => Account { paid: v["data"]["plan"].as_u64().unwrap_or(0) > 0, until: v["data"]["premium_expires_at"].clone() },
        "realdebrid" => Account { paid: v["type"] == "premium", until: v["expiration"].clone() },
        "alldebrid" => Account { paid: v["data"]["user"]["isPremium"] == true, until: seconds(&v["data"]["user"]["premiumUntil"]) },
        "premiumize" => { let until = v["premium_until"].as_f64().unwrap_or(0.0); Account { paid: until * 1000.0 > now, until: seconds(&v["premium_until"]) } }
        _ => { let left = v["value"]["premiumLeft"].as_f64().unwrap_or(0.0); Account { paid: left > 0.0, until: if left > 0.0 { json!(now + left * 1000.0) } else { Value::Null } } }
    })
}

/// Ask the service itself. The key goes to curl through its input, so other programs cannot see it.
fn account(s: &Service, key: &str) -> Result<Account, String> {
    let failed = |e: std::io::Error| format!("curl: {e}");
    let mut curl = Command::new("curl").args(["-s", "-m", "20", "-w", "\n%{http_code}", "-K", "-"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().map_err(failed)?;
    curl.stdin.take().ok_or("curl did not start")?.write_all(format!("url = \"{}\"\nheader = \"Authorization: Bearer {key}\"\n", s.account).as_bytes()).map_err(failed)?;
    let out = String::from_utf8_lossy(&curl.wait_with_output().map_err(failed)?.stdout).into_owned();
    let (body, code) = out.rsplit_once('\n').unwrap_or(("", "0"));
    let code = code.trim().parse().unwrap_or(0);
    if code == 0 {
        return Err(format!("{} does not answer", s.name));
    }
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |d| d.as_millis() as f64);
    read_account(s.id, code, &serde_json::from_str(body).unwrap_or(Value::Null), now)
}

/// Decypharr's own list, or None before its first start
fn configured(root: &Path) -> Result<Option<Vec<Value>>, String> {
    let text = match fs::read_to_string(root.join("config/decypharr/config.json")) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(format!("Decypharr's config.json: {e}")),
    };
    let v: Value = serde_json::from_str(&text).map_err(|e| format!("Decypharr's config.json: {e}"))?;
    Ok(Some(v["debrids"].as_array().cloned().unwrap_or_default()))
}

fn keys(root: &Path) -> Result<Vec<(&'static Service, String)>, String> {
    Ok(match configured(root)? {
        Some(list) => list.iter().filter_map(|d| Some((service(d["provider"].as_str()?).ok()?, d["api_key"].as_str()?.to_string()))).collect(),
        None => {
            let env = fs::read_to_string(root.join(".env")).unwrap_or_default();
            SERVICES.iter().filter_map(|s| Some((s, settings::get(&env, s.env)?))).collect()
        }
    })
}

pub fn any(root: &Path) -> bool {
    keys(root).is_ok_and(|k| !k.is_empty())
}

pub fn list(root: &Path) -> Result<Vec<State>, String> {
    let keys = keys(root)?;
    Ok(thread::scope(|scope| {
        let jobs: Vec<_> = SERVICES.iter().map(|s| {
            let key = keys.iter().find(|(x, _)| x.id == s.id).map(|(_, k)| k.as_str());
            (s, key.is_some(), key.map(|k| scope.spawn(move || account(s, k))))
        }).collect();
        jobs.into_iter().map(|(s, connected, job)| {
            let answer = job.map(|j| j.join().unwrap_or_else(|_| Err("The account could not be read".into())));
            let (account, problem) = match answer { Some(Ok(a)) => (Some(a), None), Some(Err(e)) => (None, Some(e)), None => (None, None) };
            State { id: s.id, name: s.name, page: s.page, connected, account, problem }
        }).collect()
    }))
}

/// Decypharr lays a new list over the old one, line by line. A setting left out would keep the value
/// of whatever stood on that line before, so every entry must name every setting.
fn complete(list: Vec<Value>) -> Vec<Value> {
    let mut empty = Map::new();
    for (k, v) in list.iter().filter_map(Value::as_object).flatten() {
        let zero = match v { Value::String(_) => json!(""), Value::Number(_) => json!(0), Value::Bool(_) => json!(false), Value::Array(_) => json!([]), _ => json!({}) };
        empty.insert(k.clone(), zero);
    }
    list.into_iter().map(|d| {
        let mut full = empty.clone();
        full.extend(d.as_object().cloned().unwrap_or_default());
        Value::Object(full)
    }).collect()
}

fn with_key(mut list: Vec<Value>, id: &str, key: &str) -> Vec<Value> {
    match list.iter_mut().find(|d| d["provider"] == id) {
        Some(d) => { d["api_key"] = key.into(); d["download_api_keys"] = json!([key]); }
        None => list.push(json!({"provider": id, "name": id, "api_key": key, "download_api_keys": [key], "download_uncached": true})),
    }
    complete(list)
}

fn hand_over(root: &Path, address: &str, list: Vec<Value>) -> Result<(), String> {
    let auth: Value = fs::read_to_string(root.join("config/decypharr/auth.json")).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or(Value::Null);
    let bearer = format!("Bearer {}", auth["api_token"].as_str().unwrap_or(""));
    let (url, body) = (format!("{}/api/config", address.trim_end_matches('/')), json!({ "debrids": list }).to_string());
    // After the change before this one it may still be restarting
    let code = (0..15).find_map(|n| {
        if n > 0 { thread::sleep(Duration::from_secs(3)); }
        http("POST", &url, &[("Authorization", &bearer)], Some(&body), 30)
    }).ok_or("Decypharr does not answer. Start it first, so the change can reach it.")?.code;
    if code == 200 { Ok(()) } else { Err(format!("Decypharr did not accept the change ({code})")) }
}

fn write_env(root: &Path, s: &Service, key: Option<&str>) -> Result<(), String> {
    let path = root.join(".env");
    let text = match fs::read_to_string(&path) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(format!(".env: {e}")), // never replace a file we could not read
    };
    let text = match key { Some(k) => settings::set(&text, s.env, k)?, None => settings::clear(&text, s.env) };
    settings::write_private(&path, &text).map_err(|e| format!(".env: {e}"))
}

/// Check a key with its service, then use it. Decypharr restarts by itself.
pub fn connect(root: &Path, address: &str, id: &str, key: &str) -> Result<Account, String> {
    let (s, key) = (service(id)?, key.trim());
    if key.is_empty() || !key.chars().all(|c| c.is_ascii_alphanumeric() || "-_.".contains(c)) {
        return Err("This does not look like an API key".into());
    }
    let account = account(s, key)?;
    if let Some(list) = configured(root)? {
        hand_over(root, address, with_key(list, id, key))?;
    }
    write_env(root, s, Some(key))?;
    Ok(account)
}

pub fn disconnect(root: &Path, address: &str, id: &str) -> Result<(), String> {
    let s = service(id)?;
    if let Some(list) = configured(root)? {
        let rest: Vec<Value> = complete(list).into_iter().filter(|d| d["provider"] != id).collect();
        if rest.is_empty() {
            return Err("Decypharr needs at least one service. Connect another one first.".into());
        }
        hand_over(root, address, rest)?;
    }
    write_env(root, s, None)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accounts_are_read() {
        let read = |id, v: Value| read_account(id, 200, &v, 1000.0).unwrap();
        assert_eq!(read("torbox", json!({"success": true, "data": {"plan": 3, "premium_expires_at": "2027-01-01"}})), Account { paid: true, until: json!("2027-01-01") });
        assert_eq!(read("realdebrid", json!({"type": "free", "expiration": "2027-01-01"})), Account { paid: false, until: json!("2027-01-01") });
        assert_eq!(read("alldebrid", json!({"status": "success", "data": {"user": {"isPremium": true, "premiumUntil": 5}}})), Account { paid: true, until: json!(5000.0) });
        assert_eq!(read("premiumize", json!({"status": "success", "premium_until": 5})), Account { paid: true, until: json!(5000.0) });
        assert_eq!(read("premiumize", json!({"status": "success", "premium_until": null})), Account { paid: false, until: Value::Null });
        assert_eq!(read("debridlink", json!({"success": true, "value": {"premiumLeft": 5}})), Account { paid: true, until: json!(6000.0) });
    }

    #[test]
    fn refused_keys_are_told() {
        // What the five services really answer to a wrong key
        for (id, code, v) in [("torbox", 401, json!({"success": false})), ("realdebrid", 401, json!({"error": "bad_token"})), ("alldebrid", 200, json!({"status": "error"})),
            ("premiumize", 200, json!({"status": "error"})), ("debridlink", 401, json!({"success": false}))] {
            assert!(read_account(id, code, &v, 0.0).unwrap_err().contains("refused"), "{id}");
        }
        assert!(read_account("torbox", 503, &Value::Null, 0.0).unwrap_err().contains("503"));
    }

    #[test]
    fn every_entry_names_every_setting() {
        let list = with_key(vec![json!({"provider": "torbox", "api_key": "a", "proxy": "p", "limit": 5, "download_api_keys": ["a"]})], "alldebrid", "b");
        assert_eq!((&list[1]["proxy"], &list[1]["limit"], &list[1]["api_key"], &list[0]["api_key"]), (&json!(""), &json!(0), &json!("b"), &json!("a")));
        let list = with_key(list, "torbox", "c");
        assert_eq!((list.len(), &list[0]["api_key"], &list[0]["download_api_keys"], &list[0]["proxy"]), (2, &json!("c"), &json!(["c"]), &json!("p")));
    }

    /// Against a real Decypharr that may be broken: BABYLON_TEST_ROOT=folder cargo test -- --ignored throwaway
    #[test]
    #[ignore]
    fn throwaway_decypharr_takes_the_list() {
        let root = std::path::PathBuf::from(std::env::var("BABYLON_TEST_ROOT").unwrap());
        let at = "http://127.0.0.1:18282";
        let now = || configured(&root).unwrap().unwrap().iter().map(|d| [&d["provider"], &d["api_key"], &d["proxy"], &d["download_api_keys"][0]].map(|v| v.as_str().unwrap_or("").to_string())).collect::<Vec<_>>();
        let wait = || thread::sleep(Duration::from_secs(6));
        hand_over(&root, at, with_key(configured(&root).unwrap().unwrap(), "alldebrid", "second")).unwrap();
        wait();
        assert_eq!(now(), [["torbox", "first", "http://127.0.0.1:9", "first"], ["alldebrid", "second", "", "second"]].map(|x| x.map(String::from)));
        disconnect(&root, at, "torbox").unwrap();
        wait();
        // The proxy of the service that stood on this line must be gone
        assert_eq!(now(), [["alldebrid", "second", "", "second"]].map(|x| x.map(String::from)));
        assert!(disconnect(&root, at, "alldebrid").unwrap_err().contains("at least one"));
    }

    #[test]
    fn odd_keys_are_refused_before_anything_is_sent() {
        for key in ["", "a b", "a\"\nurl = x", "a/b"] {
            assert!(connect(Path::new("/nowhere"), "http://127.0.0.1:1", "torbox", key).unwrap_err().contains("does not look like"));
        }
        assert!(connect(Path::new("/nowhere"), "", "other", "abc").unwrap_err().contains("Unknown service"));
    }
}
