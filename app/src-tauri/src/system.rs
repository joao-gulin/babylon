//! Reads from Docker, the machine and the services' web ports.
use serde::Serialize;
use serde_json::Value;
use std::{
    fs,
    io::{Read, Write},
    net::{TcpStream, ToSocketAddrs},
    path::Path,
    process::{Command, Output},
    thread,
    time::{Duration, Instant},
};

/// Run a program to its end, with a time limit. Err holds what it printed.
pub fn run(root: &Path, seconds: u32, args: &[&str]) -> Result<String, String> {
    output(root, seconds, args).map(|out| String::from_utf8_lossy(&out.stdout).into_owned())
}

/// The same with the error output, for programs that write there when all is well
pub fn output(root: &Path, seconds: u32, args: &[&str]) -> Result<Output, String> {
    let out = Command::new("timeout")
        .arg(seconds.to_string())
        .args(args)
        .current_dir(root)
        .output()
        .map_err(|e| format!("{}: {e}", args[0]))?;
    if out.status.success() {
        return Ok(out);
    }
    let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
    // How "timeout" says that the time was up
    if out.status.code() == Some(124) { return Err(format!("{} did not answer within {seconds} seconds. {err}", args[0]).trim_end().into()); }
    Err(if err.is_empty() { format!("{} failed ({})", args[0], out.status) } else { err })
}

#[derive(Serialize)]
pub struct Container {
    pub service: String,
    pub name: String,
    pub image: String,
    pub state: String,
    pub status: String,
    #[serde(skip)]
    pub id: String,
}

pub fn containers(root: &Path) -> Result<Vec<Container>, String> {
    let filter = format!("label=com.docker.compose.project.working_dir={}", root.display());
    let text = run(root, 15, &["docker", "ps", "-a", "--no-trunc", "--filter", &filter, "--format", "json"])?;
    Ok(text.lines().filter_map(|l| serde_json::from_str::<Value>(l).ok()).map(|v| {
        let get = |k: &str| v[k].as_str().unwrap_or("").to_string();
        let service = get("Labels").split(',')
            .find_map(|l| l.strip_prefix("com.docker.compose.service=").map(String::from))
            .unwrap_or_default();
        Container { service, name: get("Names"), image: get("Image"), state: get("State"), status: get("Status"), id: get("ID") }
    }).collect())
}

#[derive(Serialize)]
pub struct Stat {
    pub name: String,
    /// Percent of one processor core, as Docker counts it
    pub cpu: f64,
    /// Bytes
    pub memory: f64,
}

/// "207.2MiB" -> bytes
pub fn bytes(text: &str) -> f64 {
    let text = text.trim();
    let split = text.find(|c: char| c.is_ascii_alphabetic()).unwrap_or(text.len());
    let number: f64 = text[..split].trim().parse().unwrap_or(0.0);
    number * match &text[split..] {
        "KiB" => 1024.0, "MiB" => 1048576.0, "GiB" => 1073741824.0, "TiB" => 1099511627776.0,
        "kB" => 1e3, "MB" => 1e6, "GB" => 1e9, "TB" => 1e12, _ => 1.0,
    }
}

/// Processor time in microseconds and memory in bytes of a container, as Linux counts them
fn used(folder: &Path) -> Option<(f64, f64)> {
    let find = |file: &str, key: &str| fs::read_to_string(folder.join(file)).ok()?.lines().find_map(|l| l.strip_prefix(key)?.trim().parse::<f64>().ok());
    // Without the files Linux keeps at hand and can drop, like Docker does
    Some((find("cpu.stat", "usage_usec ")?, (find("memory.current", "")? - find("memory.stat", "inactive_file ")?).max(0.0)))
}

/// Each container over one second. Reads Linux's own numbers; "docker stats" does the same with much more work.
pub fn stats(root: &Path, all: &[Container]) -> Result<Vec<Stat>, String> {
    let running: Vec<&Container> = all.iter().filter(|c| c.state == "running").collect();
    if running.is_empty() {
        return Ok(vec![]);
    }
    let folder = |c: &&Container| [format!("system.slice/docker-{}.scope", c.id), format!("docker/{}", c.id)].iter().map(|f| Path::new("/sys/fs/cgroup").join(f)).find(|f| f.is_dir());
    let Some(folders) = running.iter().map(folder).collect::<Option<Vec<_>>>() else { return docker_stats(root, &running) };
    let (start, before): (_, Vec<_>) = (Instant::now(), folders.iter().map(|f| used(f)).collect());
    if before.contains(&None) { return docker_stats(root, &running); }
    thread::sleep(Duration::from_secs(1));
    let after: Vec<_> = folders.iter().map(|f| used(f)).collect();
    let micros = start.elapsed().as_micros() as f64;
    Ok(running.into_iter().zip(before).zip(after).filter_map(|((c, a), b)| {
        let ((a, _), (b, memory)) = (a?, b?);  // one that stopped just now is left out
        Some(Stat { name: c.name.clone(), cpu: ((b - a) / micros * 100.0).max(0.0), memory })
    }).collect())
}

/// For a Docker that keeps its containers elsewhere, such as one without root
fn docker_stats(root: &Path, running: &[&Container]) -> Result<Vec<Stat>, String> {
    let mut args = vec!["docker", "stats", "--no-stream", "--format", "json"];
    args.extend(running.iter().map(|c| c.name.as_str()));
    let text = run(root, 20, &args)?;
    Ok(text.lines().filter_map(|l| serde_json::from_str::<Value>(l).ok()).map(|v| {
        let get = |k: &str| v[k].as_str().unwrap_or("").to_string();
        Stat {
            name: get("Name"),
            cpu: get("CPUPerc").trim_end_matches('%').parse().unwrap_or(0.0),
            memory: bytes(get("MemUsage").split('/').next().unwrap_or("")),
        }
    }).collect())
}

pub struct Reply {
    pub code: u16,
    pub body: String,
}

/// Small HTTP call for the services on this machine; None when there is no answer.
/// HTTP/1.0, so the answer simply ends when the connection does.
pub fn http(method: &str, url: &str, headers: &[(&str, &str)], body: Option<&str>, seconds: u64) -> Option<Reply> {
    let (code, body) = http_bytes(method, url, headers, body, seconds)?;
    Some(Reply { code, body: String::from_utf8_lossy(&body).into_owned() })
}

/// The same for answers that are not text, like pictures
pub fn http_bytes(method: &str, url: &str, headers: &[(&str, &str)], body: Option<&str>, seconds: u64) -> Option<(u16, Vec<u8>)> {
    let rest = url.strip_prefix("http://")?;
    let (host, path) = rest.split_once('/').map(|(h, p)| (h, format!("/{p}"))).unwrap_or((rest, "/".into()));
    let address = if host.contains(':') { host.to_string() } else { format!("{host}:80") };
    // "localhost" can mean ::1 first, where Docker may not listen: try each address
    let mut stream = address.to_socket_addrs().ok()?.find_map(|a| TcpStream::connect_timeout(&a, Duration::from_secs(5)).ok())?;
    stream.set_read_timeout(Some(Duration::from_secs(seconds))).ok()?;
    stream.set_write_timeout(Some(Duration::from_secs(5))).ok()?;
    let mut message = format!("{method} {path} HTTP/1.0\r\nHost: {host}\r\nAccept: */*\r\nConnection: close\r\n");
    for (name, value) in headers {
        message += &format!("{name}: {value}\r\n");
    }
    if let Some(body) = body {
        message += &format!("Content-Type: application/json\r\nContent-Length: {}\r\n", body.len());
    }
    stream.write_all(format!("{message}\r\n{}", body.unwrap_or("")).as_bytes()).ok()?;
    let mut raw = Vec::new();
    // A timeout after the headers still tells us the service answers
    let _ = stream.take(16 << 20).read_to_end(&mut raw);
    let end = raw.windows(4).position(|w| w == b"\r\n\r\n").unwrap_or(raw.len());
    let code = String::from_utf8_lossy(&raw[..end]).split_whitespace().nth(1)?.parse().ok()?;
    Some((code, raw.split_off((end + 4).min(raw.len()))))
}

/// Call to a service that answers in JSON. An empty answer becomes null.
pub fn api(name: &str, method: &str, url: &str, key: &str, body: Option<Value>, seconds: u64) -> Result<(u16, Value), String> {
    let body = body.map(|b| b.to_string());
    let headers = [("X-Api-Key", key)];
    let Reply { code, body } = http(method, url, if key.is_empty() { &[] } else { &headers }, body.as_deref(), seconds).ok_or(format!("{name} does not answer"))?;
    match serde_json::from_str(&body) {
        Ok(value) => Ok((code, value)),
        // Without this, an answer cut off by the time limit would look like an empty list
        Err(_) if (200..300).contains(&code) && !body.trim().is_empty() => Err(format!("{name}'s answer was not complete. Try again.")),
        Err(_) => Ok((code, Value::Null)),
    }
}

/// A pretend service for tests: gives one answer and hands back what it was sent
#[cfg(test)]
pub fn pretend(code: u16, answer: &str) -> (String, std::sync::mpsc::Receiver<String>) {
    let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", server.local_addr().unwrap());
    let (tell, heard) = std::sync::mpsc::channel();
    let answer = format!("HTTP/1.1 {code} X\r\nContent-Length: {}\r\n\r\n{answer}", answer.len());
    std::thread::spawn(move || {
        let (mut c, _) = server.accept().unwrap();
        let mut got = Vec::new();
        let mut part = [0; 4096];
        loop {
            let n = c.read(&mut part).unwrap();
            got.extend(&part[..n]);
            let t = String::from_utf8_lossy(&got).to_string();
            if let Some((head, body)) = t.split_once("\r\n\r\n") {
                let want = head.lines().find_map(|l| l.strip_prefix("Content-Length: ")).map_or(0, |l| l.parse().unwrap());
                if n == 0 || body.len() >= want {
                    break;
                }
            }
        }
        c.write_all(answer.as_bytes()).unwrap();
        // The test may not care what was sent
        let _ = tell.send(String::from_utf8(got).unwrap());
    });
    (base, heard)
}

pub fn get(url: &str) -> Option<(u16, String)> {
    http("GET", url, &[], None, 5).map(|r| (r.code, r.body))
}

#[derive(Serialize, Default)]
pub struct Host {
    pub cpu: Option<f64>,
    pub cores: usize,
    pub temperature: Option<f64>,
    pub memory_used: f64,
    pub memory_total: f64,
    pub disk_free: f64,
    pub disk_total: f64,
    pub battery: Option<f64>,
    pub charger: Option<bool>,
    pub gpu: Option<Gpu>,
    /// People watching a Tunarr channel now; None when Tunarr does not answer
    pub watching: Option<u64>,
}

#[derive(Serialize)]
pub struct Gpu {
    pub load: f64,
    pub temperature: f64,
    pub memory_used: f64,
    pub memory_total: f64,
}

fn read(path: impl AsRef<Path>) -> Option<String> {
    fs::read_to_string(path).ok().map(|s| s.trim().to_string())
}

/// (busy, total) processor time since boot
pub fn cpu_times() -> Option<(u64, u64)> {
    let stat = read("/proc/stat")?;
    let n: Vec<u64> = stat.lines().next()?.split_whitespace().skip(1).take(8).filter_map(|x| x.parse().ok()).collect();
    let total: u64 = n.iter().sum();
    Some((total - n.get(3)? - n.get(4)?, total))
}

fn temperature() -> Option<f64> {
    fs::read_dir("/sys/class/hwmon").ok()?.flatten().map(|d| d.path())
        .find(|p| matches!(read(p.join("name")).as_deref(), Some("k10temp" | "coretemp" | "zenpower" | "cpu_thermal")))
        .and_then(|p| read(p.join("temp1_input"))?.parse::<f64>().ok())
        .map(|t| t / 1000.0)
}

pub fn watching() -> Option<u64> {
    let (code, body) = get("http://localhost:8000/api/sessions")?;
    if code != 200 {
        return None;
    }
    let sessions: Value = serde_json::from_str(&body).ok()?;
    Some(sessions.as_object()?.values().filter_map(Value::as_array).flatten()
        .filter_map(|s| s["numConnections"].as_u64()).sum())
}

pub fn host(root: &Path) -> Host {
    let mut h = Host { temperature: temperature(), watching: watching(), ..Default::default() };
    h.cores = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1);
    let info = read("/proc/meminfo").unwrap_or_default();
    let kb = |key: &str| info.lines().find(|l| l.starts_with(key))
        .and_then(|l| l.split_whitespace().nth(1)?.parse::<f64>().ok()).unwrap_or(0.0) * 1024.0;
    h.memory_total = kb("MemTotal:");
    h.memory_used = h.memory_total - kb("MemAvailable:");
    if let Ok(df) = run(root, 5, &["df", "-B1", "--output=size,avail", "."]) {
        let n: Vec<f64> = df.split_whitespace().filter_map(|x| x.parse().ok()).collect();
        if let [total, free] = n[..] {
            (h.disk_total, h.disk_free) = (total, free);
        }
    }
    for p in fs::read_dir("/sys/class/power_supply").into_iter().flatten().flatten().map(|d| d.path()) {
        match read(p.join("type")).as_deref() {
            // "scope" exists only on batteries of mice, keyboards and the like
            Some("Battery") if !p.join("scope").exists() => h.battery = read(p.join("capacity")).and_then(|c| c.parse().ok()),
            Some("Mains") => h.charger = read(p.join("online")).map(|o| o == "1"),
            _ => {}
        }
    }
    let query = ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"];
    if let Ok(text) = run(root, 5, &query) {
        let n: Vec<f64> = text.lines().next().unwrap_or("").split(',').filter_map(|x| x.trim().parse().ok()).collect();
        if let [load, temperature, used, total] = n[..] {
            h.gpu = Some(Gpu { load, temperature, memory_used: used * 1048576.0, memory_total: total * 1048576.0 });
        }
    }
    h
}

#[cfg(test)]
mod tests {
    #[test]
    fn numbers_of_a_container() {
        let d = std::env::temp_dir().join(format!("babylon-used-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        for (file, text) in [("cpu.stat", "usage_usec 1500000\nuser_usec 9\n"), ("memory.current", "3000\n"), ("memory.stat", "anon 5\ninactive_file 1000\n")] { std::fs::write(d.join(file), text).unwrap(); }
        assert_eq!(super::used(&d), Some((1500000.0, 2000.0)));
        std::fs::remove_file(d.join("memory.stat")).unwrap();
        assert_eq!(super::used(&d), None);
        std::fs::remove_dir_all(&d).unwrap();
    }

    /// Beside "docker stats", on the station that runs here (BABYLON_TEST_ROOT)
    #[test]
    #[ignore]
    fn the_same_as_docker() {
        let root = std::path::PathBuf::from(std::env::var("BABYLON_TEST_ROOT").unwrap());
        let all = super::containers(&root).unwrap();
        let docker = super::docker_stats(&root, &all.iter().filter(|c| c.state == "running").collect::<Vec<_>>()).unwrap();
        for s in super::stats(&root, &all).unwrap() {
            let d = docker.iter().find(|d| d.name == s.name).unwrap();
            println!("  {:18} {:6.1} % {:6.0} MB   docker {:6.1} % {:6.0} MB", s.name, s.cpu, s.memory / 1048576.0, d.cpu, d.memory / 1048576.0);
            assert!((s.cpu - d.cpu).abs() < 25.0 && (s.memory - d.memory).abs() < 0.1 * d.memory + 3e7, "{}", s.name);
        }
    }

    #[test]
    fn docker_sizes() {
        assert_eq!(super::bytes("1.5GiB "), 1610612736.0);
        assert_eq!(super::bytes("10kB"), 10000.0);
        assert_eq!(super::bytes("0B"), 0.0);
    }
}
