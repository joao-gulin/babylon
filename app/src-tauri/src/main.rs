#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
mod activity;
mod catalog;
mod debrid;
mod extras;
mod mcp;
mod channels;
mod arr;
mod prowlarr;
mod seerr;
mod progress;
mod settings;
mod system;
mod timing;
mod tunarr;

use serde::Serialize;
use std::{
    collections::HashMap,
    fs,
    io::{BufRead, BufReader},
    os::unix::process::CommandExt,
    path::PathBuf,
    process::{Command, Stdio},
    sync::Mutex,
    thread,
};
use tauri::{ipc::Channel, AppHandle, Manager, State, WebviewUrl, WebviewWindowBuilder};

#[derive(Default)]
struct App {
    root: Mutex<Option<PathBuf>>,
    cpu: Mutex<Option<(u64, u64)>>,
    /// Running tasks: id -> process group; 0 while starting
    tasks: Mutex<HashMap<String, u32>>,
}

impl App {
    fn root(&self) -> Result<PathBuf, String> {
        self.root.lock().unwrap().clone().ok_or_else(|| "Choose the project folder in Setup first".into())
    }
    fn service(&self, id: &str) -> Result<catalog::Service, String> {
        catalog::load(&self.root()?)?.services.into_iter().find(|s| s.id == id).ok_or_else(|| format!("Unknown service {id}"))
    }
}

type Answer<T> = Result<T, String>;

fn saved_dir(app: &AppHandle) -> Answer<PathBuf> {
    Ok(app.path().app_config_dir().map_err(|e| e.to_string())?.join("project-dir"))
}

#[tauri::command(async)]
fn project_info(app: State<App>) -> Option<PathBuf> {
    app.root.lock().unwrap().clone()
}

#[tauri::command(async)]
fn set_project_dir(handle: AppHandle, app: State<App>, dir: String) -> Answer<()> {
    let dir = settings::typed_dir(&dir, settings::home().as_deref());
    let dir = dir.canonicalize().map_err(|e| if e.kind() == std::io::ErrorKind::NotFound { format!("There is no folder {}", dir.display()) } else { format!("{}: {e}", dir.display()) })?;
    if !settings::is_project(&dir) {
        return Err(format!("{} is not Babylon's folder: compose.yaml and catalog.json are not in it", dir.display()));
    }
    let file = saved_dir(&handle)?;
    fs::create_dir_all(file.parent().unwrap()).map_err(|e| e.to_string())?;
    fs::write(file, dir.to_string_lossy().as_bytes()).map_err(|e| e.to_string())?;
    *app.root.lock().unwrap() = Some(dir);
    Ok(())
}

#[tauri::command(async)]
fn catalog(app: State<App>) -> Answer<catalog::Catalog> {
    catalog::load(&app.root()?)
}

#[tauri::command(async)]
fn containers(app: State<App>) -> Answer<Vec<system::Container>> {
    system::containers(&app.root()?)
}

#[tauri::command(async)]
fn stats(app: State<App>) -> Answer<Vec<system::Stat>> {
    system::stats(&app.root()?)
}

/// Which web pages answer: service -> HTTP status, or null when there is no answer
#[tauri::command(async)]
fn health(app: State<App>) -> Answer<HashMap<String, Option<u16>>> {
    let services = catalog::load(&app.root()?)?.services;
    let checks: Vec<_> = services.into_iter().filter_map(|s| {
        let url = format!("{}{}", s.url?.trim_end_matches('/'), s.health?);
        Some(thread::spawn(move || (s.id, system::get(&url).map(|r| r.0))))
    }).collect();
    Ok(checks.into_iter().filter_map(|c| c.join().ok()).collect())
}

#[tauri::command(async)]
fn host(app: State<App>) -> Answer<system::Host> {
    let mut host = system::host(&app.root()?);
    if let Some(now) = system::cpu_times() {
        if let Some(before) = app.cpu.lock().unwrap().replace(now) {
            let total = now.1.saturating_sub(before.1);
            if total > 0 {
                host.cpu = Some(100.0 * now.0.saturating_sub(before.0) as f64 / total as f64);
            }
        }
    }
    Ok(host)
}

impl App {
    fn container_action(&self, service: &str, action: &str) -> Answer<()> {
        let id = self.service(service)?.id;
        let args: &[&str] = match action {
            "start" => &["docker", "compose", "up", "-d", "--no-recreate"],
            "stop" => &["docker", "compose", "stop"],
            "restart" => &["docker", "compose", "restart"],
            _ => return Err(format!("Unknown action {action}")),
        };
        system::run(&self.root()?, 120, &[args, &[&id]].concat()).map(|_| ())
    }
}

#[tauri::command(async)]
fn container_action(app: State<App>, service: String, action: String) -> Answer<()> {
    app.container_action(&service, &action)
}

/// Open a service's page in its own window. Its label is in no capability, so it cannot call this app.
#[tauri::command]
async fn open_service(handle: AppHandle, service: String) -> Answer<()> {
    let s = handle.state::<App>().service(&service)?;
    let label = format!("svc-{}", s.id);
    if let Some(window) = handle.get_webview_window(&label) {
        return window.set_focus().map_err(|e| e.to_string());
    }
    let url: tauri::Url = s.url.ok_or("This service has no page")?.parse().map_err(|_| "Bad address in catalog.json")?;
    if !matches!(url.scheme(), "http" | "https") {
        return Err("Only http and https pages can be opened".into());
    }
    WebviewWindowBuilder::new(&handle, label, WebviewUrl::External(url))
        .title(format!("{} - Babylon", s.name))
        .inner_size(1280.0, 860.0)
        .build().map(|_| ()).map_err(|e| e.to_string())
}

impl App {
    fn seerr(&self) -> Result<seerr::Seerr, String> {
        let address = self.service("seerr")?.url.ok_or("Seerr has no address in catalog.json")?;
        seerr::Seerr::new(&self.root()?, &address)
    }
}

/// list: trending, movies, shows or soon. With a query it searches everything instead.
#[tauri::command(async)]
fn discover(app: State<App>, list: String, query: String, page: u64) -> Answer<seerr::Page> {
    app.seerr()?.discover(&list, &query, page)
}

#[tauri::command(async)]
fn media_details(app: State<App>, kind: String, id: u64) -> Answer<seerr::Details> {
    app.seerr()?.details(&kind, id)
}

#[tauri::command(async)]
fn qualities(app: State<App>, kind: String, id: u64) -> Answer<seerr::Qualities> {
    let mut q = app.seerr()?.qualities(&kind)?;
    q.current = app.arr(service_for(&kind))?.find(id)?.and_then(|t| t["qualityProfileId"].as_u64());
    Ok(q)
}

fn service_for(kind: &str) -> &'static str {
    if kind == "tv" { "sonarr" } else { "radarr" }
}

impl App {
    fn request_media(&self, kind: &str, id: u64, seasons: &[u64], quality: Option<u64>) -> Answer<()> {
        let seerr = self.seerr()?;
        let Some(profile) = quality else { return seerr.request(kind, id, seasons, None) };
        let q = seerr.qualities(kind)?;
        if !q.list.iter().any(|(id, _)| *id == profile) {
            return Err("This quality no longer exists".into());
        }
        let arr = self.arr(service_for(kind))?;
        let old = arr.set_quality(id, profile)?;
        seerr.request(kind, id, seasons, Some((q.server, profile))).inspect_err(|_| {
            if let Some(old) = old { let _ = arr.set_quality(id, old); }
        })
    }
}

/// quality: a number from qualities, or null for the standard one
#[tauri::command(async)]
fn request_media(app: State<App>, kind: String, id: u64, seasons: Vec<u64>, quality: Option<u64>) -> Answer<()> {
    app.request_media(&kind, id, &seasons, quality)
}

/// What Sonarr or Radarr are doing for one title. since: a time like 2027-01-31T20:00:00.000Z. null: they do not have it yet.
#[tauri::command(async)]
fn activity(app: State<App>, service: String, id: Option<u64>, tmdb: Option<u64>, since: String) -> Answer<Option<activity::Activity>> {
    app.arr(&service)?.activity(id, tmdb, &since)
}

/// Every title that Sonarr and Radarr are searching for or downloading now
#[tauri::command(async)]
fn working(app: State<App>) -> arr::Both<activity::Work> {
    arr::both(app.arrs(), arr::Arr::working)
}

#[tauri::command(async)]
fn requests(app: State<App>, filter: String, skip: u64) -> Answer<seerr::Requests> {
    app.seerr()?.requests(&filter, skip)
}

#[tauri::command(async)]
fn request_action(app: State<App>, id: u64, action: String) -> Answer<()> {
    app.seerr()?.request_action(id, &action)
}

impl App {
    fn arr(&self, app: &str) -> Result<arr::Arr, String> {
        let address = self.service(arr::app_name(app)?)?.url.ok_or(format!("{app} has no address in catalog.json"))?;
        arr::Arr::new(&self.root()?, app, &address)
    }
    fn arrs(&self) -> Vec<Result<arr::Arr, String>> {
        vec![self.arr("sonarr"), self.arr("radarr")]
    }
}

#[tauri::command(async)]
fn downloads(app: State<App>) -> arr::Both<arr::Download> {
    arr::both(app.arrs(), arr::Arr::downloads)
}

/// action: remove, or replace to look for another release
#[tauri::command(async)]
fn download_action(app: State<App>, service: String, id: u64, action: String) -> Answer<bool> {
    app.arr(&service)?.download_action(id, &action)
}

/// Every film and show Sonarr and Radarr know
#[tauri::command(async)]
fn titles(app: State<App>) -> arr::Both<arr::Title> {
    arr::both(app.arrs(), arr::Arr::titles)
}

#[tauri::command(async)]
fn search_missing(app: State<App>, service: String, id: u64) -> Answer<()> {
    app.arr(&service)?.search(id)
}

#[tauri::command(async)]
fn coming(app: State<App>, from: String, to: String) -> arr::Both<arr::Coming> {
    arr::both(app.arrs(), |a| a.coming(&from, &to))
}

impl App {
    fn tunarr(&self) -> Result<tunarr::Tunarr, String> {
        Ok(tunarr::Tunarr::new(&self.service("tunarr")?.url.ok_or("Tunarr has no address in catalog.json")?))
    }

    /// /radarr/12 and /sonarr/12 are posters, /tunarr/images/x.png a channel's logo
    fn picture(&self, path: &str) -> Option<Vec<u8>> {
        match path.strip_prefix("/tunarr/") {
            Some(logo) => self.tunarr().ok()?.logo(logo),
            None => std::fs::read(arr::poster(&self.root().ok()?, path)?).ok(),
        }
    }
}

/// Pictures for the main window only. A logo comes over the network, so this must not hold up the page.
fn cover(ctx: tauri::UriSchemeContext<'_, tauri::Wry>, request: tauri::http::Request<Vec<u8>>, answer: tauri::UriSchemeResponder) {
    let (app, allowed) = (ctx.app_handle().clone(), ctx.webview_label() == "main");
    std::thread::spawn(move || {
        let picture = allowed.then(|| app.state::<App>().picture(request.uri().path())).flatten();
        let reply = tauri::http::Response::builder();
        answer.respond(match picture {
            Some(bytes) => reply.header("Content-Type", tunarr::picture_type(&bytes)).body(bytes),
            None => reply.status(404).body(vec![]),
        }.expect("a fixed answer is valid"));
    });
}

impl App {
    fn prowlarr(&self) -> Result<prowlarr::Prowlarr, String> {
        let address = self.service("prowlarr")?.url.ok_or("Prowlarr has no address in catalog.json")?;
        prowlarr::Prowlarr::new(&self.root()?, &address)
    }
}

#[tauri::command(async)]
fn indexers(app: State<App>) -> Answer<Vec<prowlarr::Indexer>> {
    app.prowlarr()?.indexers()
}

/// Every site Prowlarr can search
#[tauri::command(async)]
fn known_indexers(app: State<App>) -> Answer<Vec<prowlarr::Known>> {
    app.prowlarr()?.known()
}

/// With an id a saved indexer, otherwise a new one by its key from known_indexers
#[tauri::command(async)]
fn indexer_form(app: State<App>, id: Option<u64>, key: String) -> Answer<prowlarr::Form> {
    app.prowlarr()?.form(id, &key)
}

#[tauri::command(async)]
fn save_indexer(app: State<App>, id: Option<u64>, key: String, filled: prowlarr::Filled, force: bool) -> Answer<()> {
    app.prowlarr()?.save(id, &key, &filled, force)
}

/// action: test, on, off or delete
#[tauri::command(async)]
fn indexer_action(app: State<App>, id: u64, action: String) -> Answer<()> {
    app.prowlarr()?.action(id, &action)
}

/// from and to: times like 2027-01-31T20:00:00.000Z
#[tauri::command(async)]
fn tv_guide(app: State<App>, from: String, to: String) -> Answer<Vec<tunarr::Channel>> {
    app.tunarr()?.guide(&from, &to)
}

#[tauri::command(async)]
fn stop_channel(app: State<App>, id: String) -> Answer<()> {
    app.tunarr()?.stop(&id)
}

/// Open a channel in mpv or another video player
#[tauri::command(async)]
fn watch_channel(app: State<App>, id: String, name: String) -> Answer<()> {
    app.tunarr()?.watch(&id, &name)
}

#[derive(Clone, Serialize)]
#[serde(tag = "kind", content = "value", rename_all = "lowercase")]
enum Output {
    Line(String),
    /// Exit code; null when stopped
    End(Option<i32>),
}

#[tauri::command(async)]
fn run_task(app: State<App>, id: String, values: HashMap<String, String>, output: Channel<Output>) -> Answer<()> {
    let root = app.root()?;
    let task = catalog::load(&root)?.tasks.into_iter().find(|t| t.id == id).ok_or("Unknown task")?;
    let mut args = catalog::arguments(&task, &values)?;
    // For programs that change folder, like pkexec
    for arg in args.iter_mut().filter(|a| a.starts_with("{root}/")) {
        *arg = arg.replacen("{root}", &root.to_string_lossy(), 1);
    }
    run_once(&app, &root, &id, &args, &output)
}

/// Follow a container's log until stop_task("log:" + pane), or until the container stops.
/// "since" is a Unix time: after a restart it skips what was already shown.
#[tauri::command(async)]
fn follow_logs(app: State<App>, service: String, pane: String, since: Option<u64>, output: Channel<Output>) -> Answer<()> {
    let id = app.service(&service)?.id;
    let mut args: Vec<String> = ["docker", "compose", "logs", "--follow", "--no-color", "--no-log-prefix", "--tail", "300"].map(String::from).into();
    if let Some(time) = since {
        args.extend(["--since".into(), time.to_string()]);
    }
    args.push(id);
    run_once(&app, &app.root()?, &format!("log:{pane}"), &args, &output)
}

/// Run to the end and stream the output. One run per id at a time.
fn run_once(app: &App, root: &PathBuf, id: &str, args: &[String], output: &Channel<Output>) -> Answer<()> {
    {
        let mut tasks = app.tasks.lock().unwrap();
        if tasks.contains_key(id) {
            return Err("This is already running".into());
        }
        tasks.insert(id.into(), 0);
    }
    let result = stream(app, root, id, args, output);
    app.tasks.lock().unwrap().remove(id);
    let _ = output.send(Output::End(result?));
    Ok(())
}

#[tauri::command(async)]
fn channels(app: State<App>) -> Answer<Vec<channels::Channel>> {
    Ok(channels::list(&app.root()?))
}

#[tauri::command(async)]
fn save_channel(app: State<App>, id: String, settings: serde_json::Value) -> Answer<()> {
    channels::save(&app.root()?, &id, &settings)
}

/// Shows, genres and encoding profiles that a channel can use, from Tunarr
#[tauri::command(async)]
fn library(app: State<App>) -> Answer<serde_json::Value> {
    let text = system::run(&app.root()?, 60, &["python3", "scripts/channel.py", "library", "--json"])?;
    serde_json::from_str(&text).map_err(|e| e.to_string())
}

fn stream(app: &App, root: &PathBuf, id: &str, args: &[String], output: &Channel<Output>) -> Answer<Option<i32>> {
    let (reader, writer) = std::io::pipe().map_err(|e| e.to_string())?;
    let mut command = Command::new(&args[0]);
    command.args(&args[1..]).current_dir(root).env("PYTHONUNBUFFERED", "1").stdin(Stdio::null())
        .stdout(writer.try_clone().map_err(|e| e.to_string())?).stderr(writer)
        .process_group(0); // so that Stop also ends what the script started
    let mut child = command.spawn().map_err(|e| format!("{}: {e}", args[0]))?;
    drop(command); // closes our copy of the pipe, or reading would never end
    // CANCELLED: Stop was pressed before the program had started
    if app.tasks.lock().unwrap().insert(id.into(), child.id()) == Some(CANCELLED) {
        stop_group(child.id());
    }
    let mut reader = BufReader::new(reader);
    let mut line = Vec::new();
    while reader.read_until(b'\n', &mut line).is_ok_and(|n| n > 0) {
        let text = String::from_utf8_lossy(&line);
        // Progress bars redraw one line with \r: keep the last state
        let text = text.trim_end().rsplit('\r').next().unwrap_or("").to_string();
        let _ = output.send(Output::Line(text));
        line.clear();
    }
    child.wait().map(|s| s.code()).map_err(|e| e.to_string())
}

const CANCELLED: u32 = 1; // never the number of a program we start

fn stop_group(pid: u32) {
    if pid > 1 {
        let _ = Command::new("kill").args(["-TERM", "--", &format!("-{pid}")]).status();
    }
}

#[tauri::command(async)]
fn stop_task(app: State<App>, id: String) {
    let mut tasks = app.tasks.lock().unwrap();
    if let Some(pid) = tasks.get_mut(&id) {
        if *pid == 0 {
            *pid = CANCELLED;
        }
        stop_group(*pid);
    }
}

#[derive(Serialize)]
struct TimerState {
    id: String,
    installed: bool,
    enabled: bool,
    running: bool,
    failed: bool,
    next: String,
    last: String,
}

#[tauri::command(async)]
fn timers(app: State<App>) -> Answer<Vec<TimerState>> {
    timer_states(&app.root()?)
}

/// In the order of the catalog
fn timer_states(root: &std::path::Path) -> Answer<Vec<TimerState>> {
    let known = catalog::load(root)?.timers;
    let units: Vec<String> = known.iter().flat_map(|t| [format!("{}.timer", t.id), format!("{}.service", t.id)]).collect();
    // All in one call, because the page asks every five seconds
    let mut args = vec!["systemctl", "--user", "show", "-p", "Id,LoadState,ActiveState,Result,NextElapseUSecRealtime,LastTriggerUSec,TimersMonotonic"];
    args.extend(units.iter().map(String::as_str));
    let shown = system::run(root, 10, &args).unwrap_or_default();
    // For jobs that repeat by interval, "show" counts from the start of the computer. This list has the clock time of all
    let list: serde_json::Value = system::run(root, 5, &["systemctl", "--user", "list-timers", "--output=json"]).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs());
    let clock = |unit: &str| {
        let at = list.as_array()?.iter().find(|x| x["unit"] == unit)?["next"].as_u64()? / 1_000_000;
        // Written as systemd writes the others
        system::run(root, 5, &["env", "LC_ALL=C", "date", "-d", &format!("@{at}"), "+%a %F %T %Z"]).ok().filter(|_| at >= now).map(|t| t.trim().to_string())
    };
    Ok(known.into_iter().map(|t| {
        let unit = format!("{}.timer", t.id);
        let (timer, service) = (about(&shown, &unit), about(&shown, &format!("{}.service", t.id)));
        let get = |text: &str, k: &str| text.lines().find_map(|l| l.strip_prefix(k)?.strip_prefix('=')).unwrap_or_default().to_string();
        let (enabled, running) = (get(timer, "ActiveState") == "active", get(service, "ActiveState") == "activating");
        let next = get(timer, "NextElapseUSecRealtime");
        TimerState {
            installed: get(timer, "LoadState") == "loaded",
            enabled,
            running,
            failed: !matches!(get(service, "Result").as_str(), "success" | ""),
            next: if enabled && next.is_empty() { clock(&unit).unwrap_or_else(|| interval(timer, running)) } else { next },
            last: get(timer, "LastTriggerUSec"),
            id: t.id,
        }
    }).collect())
}

/// The part about one unit, from what systemctl shows of several
fn about<'a>(shown: &'a str, unit: &str) -> &'a str {
    shown.split("\n\n").find(|part| part.lines().any(|l| l.strip_prefix("Id=") == Some(unit))).unwrap_or_default()
}

/// How often a timer repeats, from what systemctl shows of it. For when there is no next time yet, such as while the job runs
fn interval(shown: &str, running: bool) -> String {
    let find = |k: &str| shown.lines().find_map(|l| l.strip_prefix("TimersMonotonic={ ")?.strip_prefix(k)?.split(" ;").next());
    if let Some(t) = find("OnUnitInactiveUSec=") { return format!("{t} after {} ends", if running { "this run" } else { "a run" }); }
    find("OnUnitActiveUSec=").map_or(String::new(), |t| format!("every {t}"))
}

#[tauri::command(async)]
fn timer_action(app: State<App>, id: String, action: String) -> Answer<()> {
    let root = app.root()?;
    if !catalog::load(&root)?.timers.iter().any(|t| t.id == id) {
        return Err(format!("Unknown timer {id}"));
    }
    let (timer, service) = (format!("{id}.timer"), format!("{id}.service"));
    let args: &[&str] = match action.as_str() {
        "enable" => &["enable", "--now", &timer],
        "disable" => &["disable", "--now", &timer],
        "run" => &["start", "--no-block", &service],
        _ => return Err(format!("Unknown action {action}")),
    };
    system::run(&root, 20, &[&["systemctl", "--user"], args].concat()).map(|_| ())
}

#[tauri::command(async)]
fn debrids(app: State<App>) -> Answer<Vec<debrid::State>> {
    debrid::list(&app.root()?)
}

#[tauri::command(async)]
fn connect_debrid(app: State<App>, id: String, key: String) -> Answer<debrid::Account> {
    debrid::connect(&app.root()?, &app.service("decypharr")?.url.unwrap_or_default(), &id, &key)
}

#[tauri::command(async)]
fn disconnect_debrid(app: State<App>, id: String) -> Answer<()> {
    debrid::disconnect(&app.root()?, &app.service("decypharr")?.url.unwrap_or_default(), &id)
}

#[tauri::command(async)]
fn extras(app: State<App>) -> Answer<extras::Extras> {
    Ok(extras::read(&app.root()?))
}

/// what and action: vpn save/on/off/check, usenet on/off, nas add/remove, automations list/save/switch/delete, channel try, holidays list/change, attention list/hide/show-all, subtitles status/connect/check/disconnect
#[tauri::command(async)]
fn extra_action(app: State<App>, what: String, action: String, values: serde_json::Value) -> Answer<String> {
    extras::run(&app.root()?, &what, &action, &values)
}

/// How far the first-time setup is
#[tauri::command(async)]
fn progress(app: State<App>) -> Answer<progress::Progress> {
    how_far(&app)
}

/// For the page and for the assistant
fn how_far(app: &App) -> Answer<progress::Progress> {
    let root = app.root()?;
    let servers = progress::installed(&root);
    // Nothing answers before the servers are there, so do not ask them
    let ask = |f: &dyn Fn() -> Result<usize, String>| if servers { f().ok() } else { Some(0) };
    let titles = if servers { arr::both(app.arrs(), arr::Arr::titles) } else { arr::Both { items: vec![], problems: vec![] } };
    let known = titles.problems.is_empty();
    Ok(progress::Progress {
        computer: progress::computer(&root), debrid: debrid::any(&root), servers,
        indexers: ask(&|| Ok(app.prowlarr()?.indexers()?.iter().filter(|i| i.enable).count())),
        titles: (known || !titles.items.is_empty()).then_some(titles.items.len()),
        ready: { let n = titles.items.iter().filter(|t| t.have > 0).count(); (known || n > 0).then_some(n) },
        channels: ask(&|| app.tunarr()?.count()),
    })
}

#[derive(Serialize)]
struct Check {
    name: String,
    ok: bool,
    help: String,
}

#[derive(Serialize)]
struct Setup {
    checks: Vec<Check>,
    /// Current .env values, without the debrid keys
    values: HashMap<String, String>,
    render_devices: Vec<String>,
    /// From setup-nvidia.py: card, ready, missing
    nvidia: serde_json::Value,
}

#[tauri::command(async)]
fn setup_checks(app: State<App>) -> Answer<Setup> {
    let root = app.root()?;
    let env = fs::read_to_string(root.join(".env")).unwrap_or_default();
    let check = |name: &str, ok: bool, help: &str| Check { name: name.into(), ok, help: help.into() };
    let docker = system::run(&root, 10, &["docker", "info", "--format", "{{.ServerVersion}}"]);
    let mut render_devices: Vec<String> = fs::read_dir("/dev/dri").into_iter().flatten().flatten()
        .map(|d| d.path().to_string_lossy().into_owned()).filter(|p| p.contains("renderD")).collect();
    render_devices.sort();
    let device = settings::get(&env, "RENDER_DEVICE").unwrap_or_else(|| "/dev/dri/renderD129".into());
    let media = ["shows", "movies", "decypharr"].iter().all(|d| PathBuf::from("/srv/media").join(d).is_dir());
    let missing = progress::missing_tools();
    let checks = vec![
        check("Docker works without sudo", docker.is_ok(), "Install Docker, run \"System setup\", then log out and in"),
        check("Docker Compose", system::run(&root, 10, &["docker", "compose", "version"]).is_ok(), "Install the Docker Compose plugin"),
        check("Debrid service", debrid::any(&root), "Connect one below"),
        check("Graphics device", render_devices.contains(&device), &format!("{device} does not exist: choose another below")),
        check("Media folders in /srv/media", media, "Run \"System setup\""),
        check("Services are configured", progress::installed(&root), "Run \"Configure the services\""),
        check("Programs the scripts use", missing.is_empty(), &format!("Install {}, or press Run at \"System setup\" below", missing.join(", "))),
    ];
    let mut values: HashMap<String, String> = settings::KEYS.iter()
        .filter_map(|k| Some((k.to_string(), settings::get(&env, k)?))).collect();
    values.retain(|k, _| !k.ends_with("_API_KEY"));
    // Nothing to say when there is no card, or when the check itself fails
    let nvidia = system::run(&root, 15, &["scripts/setup-nvidia.py", "status"]).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
    Ok(Setup { checks, values, render_devices, nvidia })
}

#[tauri::command(async)]
fn save_settings(app: State<App>, values: HashMap<String, String>) -> Answer<()> {
    use std::os::unix::fs::MetadataExt;
    let root = app.root()?;
    let path = root.join(".env");
    let mut text = match fs::read_to_string(&path) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(format!(".env: {e}")), // never replace a file we could not read
    };
    for (key, value) in values.iter().filter(|(_, v)| !v.trim().is_empty()) {
        text = settings::set(&text, key, value.trim())?;
    }
    // The apps must own their files, and Jellyfin needs the group that owns the graphics device
    if let Ok(me) = fs::metadata(&root) {
        if settings::get(&text, "PUID").is_none() { text = settings::set(&text, "PUID", &me.uid().to_string())?; }
        if settings::get(&text, "PGID").is_none() { text = settings::set(&text, "PGID", &me.gid().to_string())?; }
    }
    if let Some(device) = settings::get(&text, "RENDER_DEVICE").and_then(|d| fs::metadata(d).ok()) {
        text = settings::set(&text, "RENDER_GID", &device.gid().to_string())?;
    }
    settings::write_private(&path, &text).map_err(|e| format!(".env: {e}"))
}

/// The passwords the setup scripts made, for signing in. Read only when the user asks.
#[tauri::command(async)]
fn logins(app: State<App>) -> Answer<HashMap<String, String>> {
    let text = fs::read_to_string(app.root()?.join("config/logins.json")).map_err(|e| format!("logins.json: {e}"))?;
    let all: HashMap<String, serde_json::Value> = serde_json::from_str(&text).map_err(|e| e.to_string())?;
    Ok(all.into_iter().filter(|(k, _)| k.ends_with("_user") || k.ends_with("_password") || k == "decypharr_token")
        .filter_map(|(k, v)| Some((k, v.as_str()?.to_string()))).collect())
}

/// `babylon --timing`: {text, tracks, part} comes in, [text, what was done] or null goes out. For scripts/timing.py.
fn in_time() {
    let answer = serde_json::from_reader::<_, serde_json::Value>(std::io::stdin()).ok().and_then(|v| {
        let tracks: Vec<Vec<timing::Line>> = serde_json::from_value(v["tracks"].clone()).ok()?;
        Some(timing::in_time(v["text"].as_str()?, &tracks, v["part"].as_f64()?))
    });
    match answer {
        Some(a) => println!("{}", serde_json::json!(a)),
        None => std::process::exit(2),
    }
}

/// Tells the scripts where this program is. With its size, so that they do not start an older one, which would open a window.
fn say_where(root: &std::path::Path) -> Option<()> {
    let me = std::env::current_exe().ok()?;
    fs::write(root.join("config/.program"), format!("{} {}", me.metadata().ok()?.len(), me.display())).ok()
}

fn main() {
    if std::env::args().nth(1).as_deref() == Some("--mcp") {
        return mcp::serve();
    }
    if std::env::args().nth(1).as_deref() == Some("--timing") {
        return in_time();
    }
    tauri::Builder::default()
        .register_asynchronous_uri_scheme_protocol("cover", cover)
        .manage(App::default())
        .setup(|app| {
            let saved = saved_dir(app.handle())?;
            *app.state::<App>().root.lock().unwrap() = settings::find_project(&saved);
            app.state::<App>().root().ok().and_then(|r| say_where(&r));
            system::cpu_times().map(|t| app.state::<App>().cpu.lock().unwrap().replace(t));
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the control panel closes the service windows too
            if window.label() == "main" && matches!(event, tauri::WindowEvent::Destroyed) {
                window.app_handle().exit(0);
            }
        })
        .invoke_handler(tauri::generate_handler![
            project_info, set_project_dir, catalog, containers, stats, health, host, container_action,
            open_service, run_task, stop_task, timers, timer_action, setup_checks,
            save_settings, logins, follow_logs, channels, save_channel, library, discover, media_details, qualities, request_media, activity, working, requests, request_action,
            downloads, download_action, titles, search_missing, coming, tv_guide, stop_channel, watch_channel,
            indexers, known_indexers, indexer_form, save_indexer, indexer_action,
            debrids, connect_debrid, disconnect_debrid, extras, extra_action, progress
        ])
        .build(tauri::generate_context!())
        .expect("the app could not start")
        .run(|handle, event| {
            if let tauri::RunEvent::Exit = event {
                for pid in handle.state::<App>().tasks.lock().unwrap().values() {
                    stop_group(*pid);
                }
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    /// On a throwaway Seerr, Sonarr and Radarr (BABYLON_TEST_ROOT has their settings, ports 15055, 18989 and 17878):
    /// the chosen quality must arrive, also for a show that is there already.
    #[test]
    #[ignore]
    fn throwaway_quality_arrives() {
        let root = PathBuf::from(std::env::var("BABYLON_TEST_ROOT").unwrap());
        let seerr = seerr::Seerr::new(&root, "http://localhost:15055").unwrap();
        for (kind, id, seasons, address) in [("tv", 10283, [vec![1], vec![2]], "http://localhost:18989"), ("movie", 1091, [vec![], vec![]], "http://localhost:17878")] {
            let arr = arr::Arr::new(&root, service_for(kind), address).unwrap();
            let has = || arr.find(id).unwrap().map(|t| (t["qualityProfileId"].clone(), t["seasons"].as_array().map(|s| s.iter().filter(|s| s["monitored"] == true).map(|s| s["seasonNumber"].clone()).collect::<Vec<_>>())));
            for (profile, seasons) in [5, 3].into_iter().zip(seasons) {
                if kind == "movie" && profile == 3 { continue; }
                let q = seerr.qualities(kind).unwrap();
                assert!(q.list.iter().any(|p| p.0 == profile), "{q:?}");
                println!("{kind}: before {:?}, old quality {:?}", has(), arr.set_quality(id, profile).unwrap());
                seerr.request(kind, id, &seasons, Some((q.server, profile))).unwrap();
                for _ in 0..30 { if has().is_some_and(|h| h.0 == profile && h.1.is_none_or(|s| seasons.iter().all(|x| s.iter().any(|y| y == x)))) { break; } thread::sleep(std::time::Duration::from_secs(1)); }
                println!("{kind}: asked for {profile}, now {:?}", has());
                assert_eq!(has().unwrap().0, profile);
            }
        }
    }
}
