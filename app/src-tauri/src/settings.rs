//! Where the project is, and the .env file. Secret values never go back to the window.
use std::{fs, io::Write, os::unix::fs::{OpenOptionsExt, PermissionsExt}, path::{Path, PathBuf}};

/// The project folder holds both of these.
pub fn is_project(dir: &Path) -> bool {
    dir.join("compose.yaml").is_file() && dir.join("catalog.json").is_file()
}

/// A folder as people type or paste it: spaces or quotes around it, and ~ for the home folder
pub fn typed_dir(text: &str, home: Option<&Path>) -> PathBuf {
    let t = text.trim().trim_matches(['"', '\'']).trim();
    match (t.strip_prefix('~'), home) {
        (Some(rest), Some(h)) if rest.is_empty() || rest.starts_with('/') => h.join(rest.trim_start_matches('/')),
        _ => PathBuf::from(t),
    }
}

pub fn home() -> Option<PathBuf> {
    std::env::var_os("HOME").map(PathBuf::from)
}

/// BABYLON_HOME, then the saved folder, then the folders above the program and the current folder, then ~/babylon, where the README puts it.
pub fn find_project(saved: &Path) -> Option<PathBuf> {
    let env = std::env::var_os("BABYLON_HOME").map(PathBuf::from);
    let saved = fs::read_to_string(saved).ok().map(|s| PathBuf::from(s.trim()));
    candidates(env, saved, home()).into_iter().find(|d| is_project(d)).and_then(|d| d.canonicalize().ok())
}

fn candidates(env: Option<PathBuf>, saved: Option<PathBuf>, home: Option<PathBuf>) -> Vec<PathBuf> {
    // A chosen folder may be on a disk that is not there now. An old copy in ~/babylon must not take its place.
    let usual = home.filter(|_| saved.is_none()).map(|h| h.join("babylon"));
    let mut candidates: Vec<PathBuf> = env.into_iter().chain(saved).collect();
    for start in [std::env::current_dir().ok(), std::env::current_exe().ok()].into_iter().flatten() {
        candidates.extend(start.ancestors().map(Path::to_path_buf));
    }
    candidates.extend(usual);
    candidates
}

pub const KEYS: [&str; 10] = ["TORBOX_API_KEY", "REALDEBRID_API_KEY", "ALLDEBRID_API_KEY", "PREMIUMIZE_API_KEY", "DEBRIDLINK_API_KEY", "TZ", "PUID", "PGID", "RENDER_DEVICE", "RENDER_GID"];

pub fn get(text: &str, key: &str) -> Option<String> {
    text.lines().filter_map(|l| l.split_once('=')).find(|(k, _)| k.trim() == key)
        .map(|(_, v)| v.trim().to_string()).filter(|v| !v.is_empty())
}

/// Change or add one line, and keep everything else.
pub fn set(text: &str, key: &str, value: &str) -> Result<String, String> {
    if !KEYS.contains(&key) {
        return Err(format!("{key} is not a setting"));
    }
    if value.is_empty() || value.chars().any(|c| c.is_control() || c.is_whitespace() || "'\"$#\\`".contains(c)) {
        return Err(format!("{key} has characters that cannot be used"));
    }
    let line = format!("{key}={value}");
    let mut found = false;
    let mut lines: Vec<String> = text.lines().map(|l| {
        if l.split_once('=').is_some_and(|(k, _)| k.trim() == key) { found = true; line.clone() } else { l.to_string() }
    }).collect();
    if !found {
        lines.push(line);
    }
    Ok(lines.join("\n") + "\n")
}

/// Take a line out, and keep everything else.
pub fn clear(text: &str, key: &str) -> String {
    text.lines().filter(|l| l.split_once('=').is_none_or(|(k, _)| k.trim() != key)).map(|l| format!("{l}\n")).collect()
}

/// Write a new private file, then swap it in, so a crash cannot leave half a file.
pub fn write_private(path: &Path, text: &str) -> std::io::Result<()> {
    let part = path.with_extension("part");
    let mut f = fs::OpenOptions::new().create(true).write(true).truncate(true).mode(0o600).open(&part)?;
    f.set_permissions(fs::Permissions::from_mode(0o600))?;
    f.write_all(text.as_bytes())?;
    f.sync_all()?;
    fs::rename(part, path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn folders_are_understood_as_people_type_them() {
        let d = |t: &str| typed_dir(t, Some(Path::new("/home/me"))).to_string_lossy().into_owned();
        assert_eq!([d(" /srv/tv "), d("~/babylon"), d("~"), d("'~/my tv'"), d("~other/x")], ["/srv/tv", "/home/me/babylon", "/home/me/", "/home/me/my tv", "~other/x"]);
    }

    #[test]
    fn a_missing_folder_is_not_replaced_by_the_usual_one() {
        let usual = |saved: Option<&str>| candidates(None, saved.map(PathBuf::from), Some("/home/me".into())).contains(&PathBuf::from("/home/me/babylon"));
        assert_eq!((usual(None), usual(Some("/mnt/disk/babylon"))), (true, false));
    }

    #[test]
    fn clear_keeps_other_lines() {
        assert_eq!(clear("# TZ=x\nTZ=a\nPUID=1\n", "TZ"), "# TZ=x\nPUID=1\n");
    }
    #[test]
    fn set_keeps_other_lines() {
        let t = set("# note\nTORBOX_API_KEY=old\nOTHER=1\n", "TORBOX_API_KEY", "new").unwrap();
        assert_eq!(t, "# note\nTORBOX_API_KEY=new\nOTHER=1\n");
        assert_eq!(get(&set(&t, "TZ", "Europe/Lisbon").unwrap(), "TZ").unwrap(), "Europe/Lisbon");
    }
    #[test]
    fn set_refuses_unsafe_values() {
        assert!(set("", "TZ", "a\nPATH=/x").is_err());
        assert!(set("", "PATH", "x").is_err());
        assert!(set("", "TZ", "$(x)").is_err());
    }
}
