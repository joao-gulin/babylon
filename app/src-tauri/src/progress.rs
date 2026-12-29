//! How far the first-time setup is. The page opens its parts one by one with this.
use crate::system;
use serde::Serialize;
use std::path::Path;

/// None means that a server did not answer: then nothing is said about it, and nothing is locked.
#[derive(Serialize)]
pub struct Progress {
    pub computer: bool,
    pub debrid: bool,
    pub servers: bool,
    pub indexers: Option<usize>,
    /// Films and shows that were added
    pub titles: Option<usize>,
    /// Those with something to watch
    pub ready: Option<usize>,
    pub channels: Option<usize>,
}

pub fn computer(root: &Path) -> bool {
    ["shows", "movies", "decypharr"].iter().all(|d| Path::new("/srv/media").join(d).is_dir()) && system::run(root, 10, &["docker", "info", "--format", "."]).is_ok()
}

/// setup-all.sh keeps config/.installing until it reached its end. Older installations never had it.
pub fn installed(root: &Path) -> bool {
    let config = root.join("config");
    config.join("logins.json").is_file() && config.join("decypharr/config.json").is_file() && !config.join(".installing").exists()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn half_a_setup_does_not_count() {
        let root = std::env::temp_dir().join(format!("babylon-progress-{}", std::process::id()));
        fs::create_dir_all(root.join("config/decypharr")).unwrap();
        // A transfer writes this first
        fs::write(root.join("config/logins.json"), "{}").unwrap();
        assert!(!installed(&root));
        fs::write(root.join("config/decypharr/config.json"), "{}").unwrap();
        assert!(installed(&root));
        fs::write(root.join("config/.installing"), "").unwrap();
        assert!(!installed(&root));
        fs::remove_dir_all(root).unwrap();
    }
}
