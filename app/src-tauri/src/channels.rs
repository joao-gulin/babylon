//! The channel settings files: channels/NAME.json. scripts/channel.py checks what is in them.
use serde::Serialize;
use serde_json::Value;
use std::{fs, path::Path};

#[derive(Serialize)]
pub struct Channel {
    /// File name without .json
    pub id: String,
    /// null when the file is not valid JSON
    pub settings: Option<Value>,
}

pub fn valid_id(id: &str) -> bool {
    !id.is_empty() && !id.starts_with('-') && id.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
}

pub fn list(root: &Path) -> Vec<Channel> {
    let mut all: Vec<Channel> = fs::read_dir(root.join("channels")).into_iter().flatten().flatten().filter_map(|f| {
        let id = f.file_name().to_str()?.strip_suffix(".json")?.to_string();
        let settings = fs::read_to_string(f.path()).ok().and_then(|t| serde_json::from_str(&t).ok());
        valid_id(&id).then_some(Channel { id, settings })
    }).collect();
    all.sort_by_key(|c| c.settings.as_ref().and_then(|s| s["number"].as_u64()).unwrap_or(u64::MAX));
    all
}

/// Change an existing file. New ones are made by channel.py, which also makes the clip folders.
pub fn save(root: &Path, id: &str, settings: &Value) -> Result<(), String> {
    let path = root.join("channels").join(format!("{id}.json"));
    if !valid_id(id) || !path.is_file() {
        return Err(format!("There is no channel {id}"));
    }
    if !settings.is_object() {
        return Err("The settings must be an object".into());
    }
    let text = serde_json::to_string_pretty(settings).map_err(|e| e.to_string())? + "\n";
    let part = path.with_extension("part");
    fs::write(&part, text).and_then(|_| fs::rename(&part, &path)).map_err(|e| format!("{}: {e}", path.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ids_cannot_leave_the_folder() {
        for bad in ["", "../x", "a/b", "A", "-x", "x.json"] {
            assert!(!valid_id(bad), "{bad}");
        }
        assert!(valid_id("saturday-cartoons-2"));
    }

    #[test]
    fn save_changes_only_existing_channels() {
        let root = std::env::temp_dir().join(format!("babylon-test-{}", std::process::id()));
        fs::create_dir_all(root.join("channels")).unwrap();
        let new = serde_json::json!({"number": 4, "name": "New"});
        assert!(save(&root, "a", &new).is_err());
        fs::write(root.join("channels/a.json"), "{}").unwrap();
        fs::write(root.join("channels/b.json"), "broken").unwrap();
        save(&root, "a", &new).unwrap();
        let all = list(&root);
        assert_eq!((all.len(), all[0].id.as_str(), &all[0].settings), (2, "a", &Some(new)));
        assert!(all[1].settings.is_none());
        fs::remove_dir_all(root).unwrap();
    }
}
