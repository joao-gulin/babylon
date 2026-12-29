fn main() {
    // Listing the commands here makes each one need a permission. Only the main window has
    // them (capabilities/main.json), so pages like Sonarr can never control Docker or run scripts.
    let commands = &[
        "project_info", "set_project_dir", "catalog", "containers", "stats", "health", "host",
        "container_action", "open_service", "run_task", "stop_task", "timers",
        "timer_action", "setup_checks", "save_settings", "logins", "follow_logs", "channels", "save_channel", "library", "discover", "media_details", "qualities", "request_media", "activity", "working",
        "requests", "request_action", "downloads", "download_action", "titles", "search_missing", "coming", "tv_guide", "stop_channel", "watch_channel",
        "indexers", "known_indexers", "indexer_form", "save_indexer", "indexer_action", "debrids", "connect_debrid", "disconnect_debrid", "extras", "extra_action", "progress",
    ];
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(commands)),
    )
    .expect("tauri build failed");
}
