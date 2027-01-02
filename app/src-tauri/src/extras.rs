//! Optional sources beside debrid: qBittorrent behind a VPN, Usenet, and drives on the home network. Also subtitles, saving data, the transfer of containers, and the automations.
//! The work is done by scripts. Passwords reach them through their input, where other programs cannot see them.
use crate::settings;
use serde::Serialize;
use serde_json::Value;
use std::{fs, io::Write, path::Path, process::{Command, Stdio}};

#[derive(Serialize)]
pub struct Extras {
    /// A Mullvad file has been saved
    pub vpn_saved: bool,
    pub vpn_on: bool,
    pub usenet: Vec<String>,
    pub drives: Vec<Drive>,
}

#[derive(Serialize)]
pub struct Drive {
    pub name: String,
    pub address: String,
    pub connected: bool,
}

fn drive(file: &str, unit: &str, mounts: &str) -> Option<Drive> {
    let name = file.strip_prefix("srv-media-nas-")?.strip_suffix(".mount")?;
    let address = unit.lines().find_map(|l| l.strip_prefix("What="))?.replace("\\x20", " ");
    let place = format!(" /srv/media/nas/{name} ");
    Some(Drive { name: name.into(), address, connected: mounts.lines().any(|l| l.contains(&place)) })
}

pub fn read(root: &Path) -> Extras {
    let env = fs::read_to_string(root.join(".env")).unwrap_or_default();
    let decypharr: Value = fs::read_to_string(root.join("config/decypharr/config.json")).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or(Value::Null);
    let mounts = fs::read_to_string("/proc/mounts").unwrap_or_default();
    Extras {
        vpn_saved: settings::get(&env, "MULLVAD_PRIVATE_KEY").is_some(),
        vpn_on: settings::get(&env, "COMPOSE_PROFILES").is_some_and(|p| p.split(',').any(|x| x == "vpn")),
        usenet: decypharr["usenet"]["providers"].as_array().into_iter().flatten().filter_map(|p| p["host"].as_str().map(String::from)).collect(),
        drives: fs::read_dir("/etc/systemd/system").into_iter().flatten().flatten()
            .filter_map(|f| drive(f.file_name().to_str()?, &fs::read_to_string(f.path()).ok()?, &mounts)).collect(),
    }
}

/// Run one of the scripts and give back what it said
pub fn run(root: &Path, what: &str, action: &str, values: &Value) -> Result<String, String> {
    let script = match (what, action) {
        ("vpn", "save" | "on" | "off" | "check") => "setup-qbittorrent.py",
        ("usenet", "on" | "off") => "setup-usenet.py",
        ("nas", "add" | "remove") => "nas.py",
        ("containers", "find" | "take") => "import-containers.py",
        ("automations", "list" | "save" | "switch" | "delete") => "automation.py",
        ("holidays", "list" | "change") => "seasons.py",
        ("channel", "try") => "channel.py",
        ("attention", "list" | "hide" | "show-all") => "attention.py",
        ("savedata", "status" | "on" | "off") => "savedata.py",
        ("subtitles", "status" | "connect" | "check" | "disconnect") => "subtitles.py",
        _ => return Err(format!("Unknown action {what} {action}")),
    };
    let failed = |e: std::io::Error| format!("{script}: {e}");
    let mut child = Command::new(root.join("scripts").join(script)).arg(action).current_dir(root)
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(failed)?;
    // A script that needs no values may close its input early
    let _ = child.stdin.take().map(|mut i| i.write_all(values.to_string().as_bytes()));
    let out = child.wait_with_output().map_err(failed)?;
    let (said, wrong) = (String::from_utf8_lossy(&out.stdout).trim().to_string(), String::from_utf8_lossy(&out.stderr).trim().to_string());
    if out.status.success() { return Ok(said); }
    // Docker's progress comes first; the reason is at the end
    let last: Vec<&str> = wrong.lines().rev().take(6).collect();
    Err(if last.is_empty() { "It did not work, and gave no reason".into() } else { last.into_iter().rev().collect::<Vec<_>>().join("\n") })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn drives_are_read() {
        let d = drive("srv-media-nas-home.mount", "[Mount]\nWhat=//nas/My\\x20media\n", "//nas/x /srv/media/nas/home cifs ro 0 0").unwrap();
        assert_eq!((d.name.as_str(), d.address.as_str(), d.connected), ("home", "//nas/My media", true));
        assert!(drive("srv-media.mount", "What=x", "").is_none());
        assert!(!drive("srv-media-nas-a.mount", "What=//n/a", "//n/b /srv/media/nas/ab cifs").unwrap().connected);
    }

    #[test]
    fn values_arrive_and_reasons_come_back() {
        let root = std::env::temp_dir().join(format!("babylon-extras-{}", std::process::id()));
        fs::create_dir_all(root.join("scripts")).unwrap();
        let file = root.join("scripts/nas.py");
        // Another program makes the script: open for writing here, a program that another test starts could hold it, and then it does not run ("Text file busy")
        let draft = root.join("draft");
        fs::write(&draft, "#!/bin/sh\n[ $1 = add ] && cat && exit 0\necho progress >&2; echo reason >&2; exit 1\n").unwrap();
        assert!(Command::new("install").args(["-m", "700"]).args([&draft, &file]).status().unwrap().success());
        let v = serde_json::json!({"password": "p"});
        assert_eq!(run(&root, "nas", "add", &v).unwrap(), v.to_string());
        assert_eq!(run(&root, "nas", "remove", &v).unwrap_err(), "progress\nreason");
        assert!(run(&root, "nas", "root-add", &v).unwrap_err().contains("Unknown action"));
        fs::remove_dir_all(root).unwrap();
    }
}
