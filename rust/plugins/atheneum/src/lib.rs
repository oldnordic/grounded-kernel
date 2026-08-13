use serde::Deserialize;
use serde_json::Value;

#[link(wasm_import_module = "gkh")]
unsafe extern "C" {
    fn call_cli(ptr: u32, len: u32) -> u32;
    fn store_get(key_ptr: u32, key_len: u32) -> u32;
    fn handle_len(handle: u32) -> u32;
    fn handle_read(handle: u32, ptr: u32);
    fn handle_drop(handle: u32);
}

#[unsafe(no_mangle)]
pub extern "C" fn alloc(size: u32) -> *mut u8 {
    let mut buf = Vec::with_capacity(size as usize);
    let ptr = buf.as_mut_ptr();
    std::mem::forget(buf);
    ptr
}

/// Frees a buffer previously returned by `alloc`.
///
/// # Safety
/// `ptr` must have come from this module's `alloc` with the same `size`;
/// called by the host after it has copied the bytes out of linear memory.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn dealloc(ptr: *mut u8, size: u32) {
    let _ = Vec::from_raw_parts(ptr, 0, size as usize);
}

fn read_handle(handle: u32) -> Option<Vec<u8>> {
    if handle == 0 {
        return None;
    }
    unsafe {
        let len = handle_len(handle);
        if len == 0 {
            handle_drop(handle);
            return None;
        }
        let mut buf = vec![0u8; len as usize];
        handle_read(handle, buf.as_mut_ptr() as u32);
        handle_drop(handle);
        Some(buf)
    }
}

fn get_db_path() -> String {
    let key = "atheneum_db";
    let handle = unsafe { store_get(key.as_ptr() as u32, key.len() as u32) };
    if let Some(buf) = read_handle(handle) {
        String::from_utf8_lossy(&buf).into_owned()
    } else {
        "/home/feanor/.atheneum/atheneum.db".to_string()
    }
}

fn run_cli(args: Vec<String>) -> Result<Value, String> {
    let argv = serde_json::to_string(&args).unwrap();
    let handle = unsafe { call_cli(argv.as_ptr() as u32, argv.len() as u32) };
    let buf = read_handle(handle).ok_or("call_cli returned 0 handle")?;

    #[derive(Deserialize)]
    struct CommandReceipt {
        returncode: i32,
        stdout: String,
        stderr: String,
    }

    let receipt: CommandReceipt = serde_json::from_slice(&buf).map_err(|e| e.to_string())?;

    if receipt.returncode != 0 {
        return Err(format!("CLI failed: {}", receipt.stderr));
    }

    // Parse output
    // The python code expects the tool to output JSON.
    let json: Value = serde_json::from_str(&receipt.stdout)
        .map_err(|e| format!("Failed to parse JSON: {}", e))?;
    Ok(json)
}

#[derive(Deserialize)]
struct ThreadArgs {
    query: String,
    #[serde(default = "default_depth")]
    depth: i32,
    #[serde(default = "default_budget")]
    budget: i32,
}

#[derive(Deserialize)]
struct TasksArgs {
    status: Option<String>,
}

#[derive(Deserialize)]
struct TaskDoneArgs {
    task_id: String,
}

#[derive(Deserialize)]
struct DigestArgs {
    #[serde(default = "default_digest_tokens")]
    tokens: i32,
}

fn default_depth() -> i32 {
    3
}
fn default_budget() -> i32 {
    400
}
fn default_digest_tokens() -> i32 {
    500
}

#[unsafe(no_mangle)]
pub extern "C" fn run_verb(
    verb_ptr: u32,
    verb_len: u32,
    payload_ptr: u32,
    payload_len: u32,
) -> u64 {
    let verb = unsafe {
        let slice = std::slice::from_raw_parts(verb_ptr as *const u8, verb_len as usize);
        std::str::from_utf8(slice).unwrap_or("")
    };
    let payload_str = unsafe {
        let slice = std::slice::from_raw_parts(payload_ptr as *const u8, payload_len as usize);
        std::str::from_utf8(slice).unwrap_or("")
    };

    let result = match verb {
        "manifest" => {
            serde_json::json!({
                "name": "atheneum",
                "purpose": "atheneum memory graph: decision threads, task kanban, session digests",
            })
        }
        "thread" => {
            if let Ok(args) = serde_json::from_str::<ThreadArgs>(payload_str) {
                let db = get_db_path();
                match run_cli(vec![
                    "atheneum".to_string(),
                    "thread".to_string(),
                    db,
                    args.query.clone(),
                    "--tokens".to_string(),
                    args.budget.to_string(),
                    "--depth".to_string(),
                    args.depth.to_string(),
                    "--json".to_string(),
                ]) {
                    Ok(parsed) => {
                        let mut subgraphs = Vec::new();
                        if let Some(sgs) = parsed.get("subgraphs").and_then(|v| v.as_array()) {
                            for sg in sgs {
                                let entry = sg.get("entry").unwrap_or(&serde_json::Value::Null);
                                let entities = sg
                                    .get("entities")
                                    .and_then(|v| v.as_array())
                                    .cloned()
                                    .unwrap_or_default();
                                let edges = sg
                                    .get("edges")
                                    .and_then(|v| v.as_array())
                                    .cloned()
                                    .unwrap_or_default();
                                subgraphs.push(serde_json::json!({
                                    "entry": {
                                        "id": entry.get("id"),
                                        "name": entry.get("name"),
                                        "kind": entry.get("kind"),
                                    },
                                    "entity_count": entities.len(),
                                    "edge_count": edges.len(),
                                    "entities": entities,
                                    "edges": edges,
                                }));
                            }
                        }
                        serde_json::json!({
                            "available": true,
                            "query": args.query,
                            "depth": parsed.get("depth").and_then(|v| v.as_i64()).unwrap_or(args.depth as i64),
                            "subgraphs": subgraphs,
                            "subgraph_count": subgraphs.len(),
                            "note": "empty entities/edges means the chain walk found no linked neighbors — an observation about the graph, not a skipped step.",
                        })
                    }
                    Err(e) => {
                        serde_json::json!({
                            "available": true,
                            "error": format!("atheneum CLI failed or returned no JSON: {}", e),
                            "query": args.query
                        })
                    }
                }
            } else {
                serde_json::json!({"error": "invalid payload for thread"})
            }
        }
        "tasks" => {
            if let Ok(args) = serde_json::from_str::<TasksArgs>(payload_str) {
                let db = get_db_path();
                let mut cmd = vec!["atheneum".to_string(), "task-list".to_string(), db];
                if let Some(status) = &args.status {
                    cmd.push("--status".to_string());
                    cmd.push(status.clone());
                }
                match run_cli(cmd) {
                    Ok(parsed) => {
                        let mut typed = Vec::new();
                        if let Some(ts) = parsed.get("tasks").and_then(|v| v.as_array()) {
                            for t in ts {
                                let data = t.get("data").unwrap_or(&serde_json::Value::Null);
                                typed.push(serde_json::json!({
                                    "id": t.get("id"),
                                    "title": data.get("title").or(t.get("name")),
                                    "status": data.get("status"),
                                    "project": data.get("project_id"),
                                    "created_at": data.get("created_at"),
                                }));
                            }
                        }
                        serde_json::json!({
                            "available": true,
                            "status_filter": args.status,
                            "count": parsed.get("count").and_then(|v| v.as_i64()).unwrap_or(typed.len() as i64),
                            "tasks": typed,
                        })
                    }
                    Err(e) => {
                        serde_json::json!({
                            "available": true,
                            "error": format!("atheneum CLI failed or returned no JSON: {}", e),
                        })
                    }
                }
            } else {
                serde_json::json!({"error": "invalid payload for tasks"})
            }
        }
        "task_done" => {
            if let Ok(args) = serde_json::from_str::<TaskDoneArgs>(payload_str) {
                let db = get_db_path();
                match run_cli(vec![
                    "atheneum".to_string(),
                    "task-done".to_string(),
                    db,
                    args.task_id.clone(),
                ]) {
                    Ok(parsed) => {
                        let status = parsed.get("status").and_then(|v| v.as_str());
                        serde_json::json!({
                            "available": true,
                            "task_id": parsed.get("task_id").and_then(|v| v.as_str()).unwrap_or(&args.task_id),
                            "status": status,
                            "done": status == Some("DONE"),
                        })
                    }
                    Err(e) => {
                        serde_json::json!({
                            "available": true,
                            "error": format!("atheneum CLI failed or returned no JSON: {}", e),
                            "task_id": args.task_id
                        })
                    }
                }
            } else {
                serde_json::json!({"error": "invalid payload for task_done"})
            }
        }
        "digest" => {
            if let Ok(args) = serde_json::from_str::<DigestArgs>(payload_str) {
                let db = get_db_path();
                match run_cli(vec![
                    "atheneum".to_string(),
                    "session-digest".to_string(),
                    db,
                    "--tokens".to_string(),
                    args.tokens.to_string(),
                    "--json".to_string(),
                ]) {
                    Ok(parsed) => {
                        let mut open_tasks = Vec::new();
                        if let Some(ts) = parsed.get("open_tasks").and_then(|v| v.as_array()) {
                            for t in ts {
                                open_tasks.push(serde_json::json!({
                                    "title": t.get("title"),
                                    "status": t.get("status"),
                                }));
                            }
                        }

                        let mut sessions = Vec::new();
                        if let Some(ss) = parsed.get("sessions").and_then(|v| v.as_array()) {
                            for s in ss {
                                sessions.push(serde_json::json!({
                                    "short_id": s.get("short_id"),
                                    "tool": s.get("tool"),
                                    "project": s.get("project"),
                                    "started_at": s.get("started_at"),
                                    "git_branch": s.get("git_branch"),
                                    "decisions": s.get("decisions"),
                                    "discoveries": s.get("discoveries"),
                                }));
                            }
                        }

                        let mut project_memory_keys = Vec::new();
                        if let Some(ms) = parsed.get("project_memory").and_then(|v| v.as_array()) {
                            for m in ms {
                                project_memory_keys.push(serde_json::json!({
                                    "key": m.get("key"),
                                    "confidence": m.get("confidence"),
                                }));
                            }
                        }

                        serde_json::json!({
                            "available": true,
                            "project": parsed.get("project"),
                            "fell_back_to_all_projects": parsed.get("fell_back_to_all_projects"),
                            "open_tasks": open_tasks,
                            "sessions": sessions,
                            "project_memory_keys": project_memory_keys,
                            "thread_anchors": parsed.get("thread_anchors").cloned().unwrap_or(serde_json::json!([])),
                        })
                    }
                    Err(e) => {
                        serde_json::json!({
                            "available": true,
                            "error": format!("atheneum CLI failed or returned no JSON: {}", e),
                        })
                    }
                }
            } else {
                serde_json::json!({"error": "invalid payload for digest"})
            }
        }
        _ => serde_json::json!({"error": "unknown verb"}),
    };

    let result_string = serde_json::to_string(&result).unwrap_or_else(|_| "{}".to_string());

    let mut out_buf = result_string.into_bytes();
    let out_len = out_buf.len() as u64;
    let out_ptr = out_buf.as_mut_ptr() as u64;
    std::mem::forget(out_buf);

    (out_len << 32) | out_ptr
}
