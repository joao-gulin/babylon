//! catalog.json in the project folder: which services exist and which scripts the app may run.
use serde::{Deserialize, Serialize};
use std::{collections::HashMap, fs, path::Path};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Service {
    /// Name in compose.yaml
    pub id: String,
    pub name: String,
    pub about: String,
    /// Web page, when the service has one
    pub url: Option<String>,
    /// Path that answers 2xx or 3xx when the service is healthy
    pub health: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Field {
    pub id: String,
    pub label: String,
    #[serde(default)]
    pub default: String,
    #[serde(default)]
    pub optional: bool,
    /// Split the text on spaces into several arguments
    #[serde(default)]
    pub words: bool,
    /// Fixed choices; empty means free text
    #[serde(default)]
    pub choices: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Task {
    pub id: String,
    pub group: String,
    pub name: String,
    pub about: String,
    /// Program and arguments. "{field}" is replaced by what the user typed.
    pub command: Vec<String>,
    #[serde(default)]
    pub fields: Vec<Field>,
    /// Question to ask first, for tasks that interrupt or replace something
    pub confirm: Option<String>,
    /// Used by another page of the app, so not listed under "Run something once"
    #[serde(default)]
    pub hidden: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Catalog {
    #[serde(default)]
    pub services: Vec<Service>,
    #[serde(default)]
    pub tasks: Vec<Task>,
    #[serde(default)]
    pub timers: Vec<Timer>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Timer {
    /// systemd user unit, without .timer
    pub id: String,
    pub name: String,
    pub about: String,
}

/// catalog.json, plus your own additions in catalog.local.json, which git ignores
pub fn load(root: &Path) -> Result<Catalog, String> {
    let mut all = read(&root.join("catalog.json"))?;
    let local = root.join("catalog.local.json");
    if local.exists() {
        let mine = read(&local)?;
        // The same id replaces the public entry
        all.services.retain(|a| !mine.services.iter().any(|b| a.id == b.id));
        all.tasks.retain(|a| !mine.tasks.iter().any(|b| a.id == b.id));
        all.timers.retain(|a| !mine.timers.iter().any(|b| a.id == b.id));
        all.services.extend(mine.services);
        all.tasks.extend(mine.tasks);
        all.timers.extend(mine.timers);
    }
    Ok(all)
}

fn read(path: &Path) -> Result<Catalog, String> {
    let text = fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
    serde_json::from_str(&text).map_err(|e| format!("{}: {e}", path.display()))
}

/// Build the argument list. There is no shell, so typed text can never become a command.
pub fn arguments(task: &Task, values: &HashMap<String, String>) -> Result<Vec<String>, String> {
    let mut out = Vec::new();
    for part in &task.command {
        let field = part
            .strip_prefix('{')
            .and_then(|p| p.strip_suffix('}'))
            .and_then(|id| task.fields.iter().find(|f| f.id == id));
        let Some(field) = field else {
            out.push(part.clone());
            continue;
        };
        let value = values.get(&field.id).map(|v| v.trim()).unwrap_or("");
        if value.is_empty() {
            if field.optional {
                continue;
            }
            return Err(format!("Fill in \"{}\"", field.label));
        }
        if !field.choices.is_empty() && !field.choices.iter().any(|c| c == value) {
            return Err(format!("\"{value}\" is not a choice for \"{}\"", field.label));
        }
        let words: Vec<&str> = if field.words { value.split_whitespace().collect() } else { vec![value] };
        if words.iter().any(|w| w.starts_with('-')) {
            return Err(format!("\"{}\" cannot start with a dash", field.label));
        }
        out.extend(words.into_iter().map(String::from));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn task(words: bool, optional: bool, choices: &[&str]) -> Task {
        Task {
            id: "t".into(), group: "g".into(), name: "n".into(), about: String::new(),
            command: vec!["run".into(), "{x}".into()], confirm: None, hidden: false,
            fields: vec![Field {
                id: "x".into(), label: "X".into(), default: String::new(), optional, words,
                choices: choices.iter().map(|c| c.to_string()).collect(),
            }],
        }
    }
    fn values(v: &str) -> HashMap<String, String> {
        HashMap::from([("x".to_string(), v.to_string())])
    }

    #[test]
    fn typed_text_stays_one_argument() {
        let a = arguments(&task(false, false, &[]), &values("a b; rm -rf $(x)")).unwrap();
        assert_eq!(a, ["run", "a b; rm -rf $(x)"]);
    }
    #[test]
    fn words_are_split_and_optional_is_dropped() {
        assert_eq!(arguments(&task(true, false, &[]), &values("3:dark 9:dup")).unwrap(), ["run", "3:dark", "9:dup"]);
        assert_eq!(arguments(&task(true, true, &[]), &values(" ")).unwrap(), ["run"]);
    }
    #[test]
    fn bad_values_are_refused() {
        assert!(arguments(&task(false, false, &[]), &values("")).is_err());
        assert!(arguments(&task(false, false, &[]), &values("--apply")).is_err());
        assert!(arguments(&task(false, false, &["a"]), &values("b")).is_err());
    }
    #[test]
    fn shipped_catalog_is_valid() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let c = load(&root).unwrap();
        for t in &c.tasks {
            for part in t.command.iter().filter(|p| p.starts_with('{') && p.ends_with('}')) {
                assert!(t.fields.iter().any(|f| format!("{{{}}}", f.id) == *part), "{}: {part}", t.id);
            }
            for part in t.command.iter().map(|p| p.trim_start_matches("{root}/")).filter(|p| p.starts_with("scripts/")) {
                assert!(root.join(part).is_file(), "{}: {part} is missing", t.id);
            }
        }
    }
}
