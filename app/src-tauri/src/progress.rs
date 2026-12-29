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

/// What is left to do, and how, in words for a person. The page has its own texts for the same steps.
pub const STEPS: [(&str, &str, &str); 6] = [
    ("computer", "Prepare this computer", "In the app, under \"Start here\", press Prepare. It installs Docker and the tools the scripts need, makes /srv/media, and asks for the password of this computer. If Babylon was installed before, Docker is probably not running: start it with \"sudo systemctl start docker\"."),
    ("debrid", "Connect a debrid service", "In the app, paste the API key of the service. Never ask for the key in a chat: it belongs only in the app."),
    ("servers", "Install the servers", "In the app, press Install. The download is several GB. If it stopped halfway, press Install again: it keeps what is done."),
    ("indexer", "Add an indexer", "In the app, open Indexers and add a site to search. Public ones need no account."),
    ("title", "Add your first film or show", "discover finds it and request_title asks for it, or use Library in the app. The step is finished when the first file has arrived; title_progress says how it goes."),
    ("channel", "Make a TV channel (optional)", "channel_options shows what the library has. Then try_channel, save_channel and run_task channel-build, or Channels in the app."),
];

impl Progress {
    /// In the order of STEPS. A server that does not answer counts as done, as on the page.
    pub fn done(&self) -> [bool; 6] {
        let some = |n: Option<usize>| n != Some(0);
        [self.computer, self.debrid, self.servers, some(self.indexers), some(self.ready), some(self.channels)]
    }
}

pub fn has(program: &str) -> bool {
    std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default()).any(|d| d.join(program).is_file())
}

/// Programs that the scripts call and that are not here
pub fn missing_tools() -> Vec<&'static str> {
    [("python3", "python3"), ("curl", "curl"), ("jq", "jq"), ("ffmpeg", "ffmpeg"), ("fc-match", "fontconfig")].into_iter()
        .filter(|(program, _)| !has(program)).map(|x| x.1).collect()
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
    fn the_next_step_is_the_first_unfinished_one() {
        let p = Progress { computer: true, debrid: true, servers: true, indexers: Some(0), titles: Some(0), ready: Some(0), channels: Some(0) };
        assert_eq!(STEPS[p.done().iter().position(|d| !d).unwrap()].0, "indexer");
        // A server that does not answer is no unfinished step
        assert_eq!(Progress { indexers: None, ..p }.done(), [true, true, true, true, false, false]);
    }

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
