use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Instant;
use wasmtime::*;

#[derive(Serialize, Deserialize, Debug, Clone)]
pub struct CommandReceipt {
    pub argv: Vec<String>,
    pub cwd: String,
    pub returncode: i32,
    pub stdout: String,
    pub stderr: String,
    pub started_at: String,
    pub duration_ms: u64,
    pub timed_out: bool,
}

pub struct HostState {
    pub handles: HashMap<u32, Vec<u8>>,
    pub next_handle: u32,
    pub kv_store: Arc<Mutex<HashMap<String, Vec<u8>>>>,
    pub allowlist: Vec<String>,
    pub fuel_consumed: u64,
    pub store_limits: StoreLimits,
    pub receipts: Vec<CommandReceipt>,
    pub logs: Vec<String>,
    pub cli_timeout: std::time::Duration,
}

impl HostState {
    pub fn insert_handle(&mut self, data: Vec<u8>) -> u32 {
        let handle = self.next_handle;
        self.next_handle += 1;
        self.handles.insert(handle, data);
        handle
    }
}

pub struct PluginEnv {
    pub engine: Engine,
    pub module: Module,
}

impl PluginEnv {
    pub fn new(wasm_bytes: &[u8]) -> anyhow::Result<Self> {
        let mut config = Config::new();
        config.consume_fuel(true);

        let engine = Engine::new(&config)?;
        let module = Module::new(&engine, wasm_bytes)?;

        Ok(Self { engine, module })
    }

    pub fn instantiate(&self, policy: RunPolicy) -> anyhow::Result<(Store<HostState>, Instance)> {
        let RunPolicy {
            allowlist,
            fuel_limit,
            memory_limit,
            kv_store,
            cli_timeout,
        } = policy;
        let limits = StoreLimitsBuilder::new().memory_size(memory_limit).build();
        let mut store = Store::new(
            &self.engine,
            HostState {
                handles: HashMap::new(),
                next_handle: 1,
                kv_store,
                allowlist,
                fuel_consumed: 0,
                store_limits: limits,
                receipts: Vec::new(),
                logs: Vec::new(),
                cli_timeout,
            },
        );
        store.limiter(|state| &mut state.store_limits);
        store.set_fuel(fuel_limit)?;

        let mut linker = Linker::new(&self.engine);

        linker.func_wrap(
            "gkh",
            "call_cli",
            |mut caller: Caller<'_, HostState>, ptr: u32, len: u32| -> wasmtime::Result<u32> {
                let memory = caller
                    .get_export("memory")
                    .and_then(|e| e.into_memory())
                    .ok_or_else(|| wasmtime::Error::msg("memory missing"))?;
                let mut buf = vec![0; len as usize];
                memory.read(&caller, ptr as usize, &mut buf)?;

                let argv_res: Result<Vec<String>, _> = serde_json::from_slice(&buf);
                let argv = match argv_res {
                    Ok(a) => a,
                    Err(e) => {
                        let receipt = CommandReceipt {
                            argv: vec![],
                            cwd: "".to_string(),
                            returncode: -1,
                            stdout: "".to_string(),
                            stderr: format!("Malformed JSON: {}", e),
                            started_at: chrono::Utc::now().to_rfc3339(),
                            duration_ms: 0,
                            timed_out: false,
                        };
                        caller.data_mut().receipts.push(receipt.clone());
                        let json = serde_json::to_vec(&receipt).unwrap();
                        return Ok(caller.data_mut().insert_handle(json));
                    }
                };

                if argv.is_empty() {
                    let receipt = CommandReceipt {
                        argv: vec![],
                        cwd: "".to_string(),
                        returncode: -1,
                        stdout: "".to_string(),
                        stderr: "Empty argv".to_string(),
                        started_at: chrono::Utc::now().to_rfc3339(),
                        duration_ms: 0,
                        timed_out: false,
                    };
                    caller.data_mut().receipts.push(receipt.clone());
                    let json = serde_json::to_vec(&receipt).unwrap();
                    return Ok(caller.data_mut().insert_handle(json));
                }

                if !caller.data().allowlist.contains(&argv[0]) {
                    let receipt = CommandReceipt {
                        argv: argv.clone(),
                        cwd: "".to_string(),
                        returncode: -1,
                        stdout: "".to_string(),
                        stderr: format!("Capability denied: {} is not in allowlist", argv[0]),
                        started_at: chrono::Utc::now().to_rfc3339(),
                        duration_ms: 0,
                        timed_out: false,
                    };
                    caller.data_mut().receipts.push(receipt.clone());
                    let json = serde_json::to_vec(&receipt).unwrap();
                    return Ok(caller.data_mut().insert_handle(json));
                }

                let start = Instant::now();
                let started_at = chrono::Utc::now().to_rfc3339();

                let mut cmd = Command::new(&argv[0]);
                cmd.args(&argv[1..]);
                cmd.stdout(Stdio::piped());
                cmd.stderr(Stdio::piped());
                let cwd = std::env::current_dir().unwrap_or_else(|_| std::path::PathBuf::from("/"));
                cmd.current_dir(&cwd);

                let mut timed_out = false;
                let (code, stdout, stderr) = match cmd.spawn() {
                    Ok(mut child) => {
                        loop {
                            match child.try_wait() {
                                Ok(Some(_status)) => break,
                                Ok(None) => {
                                    if start.elapsed() >= caller.data().cli_timeout {
                                        let _ = child.kill();
                                        timed_out = true;
                                        let _ = child.wait(); // reap
                                        break;
                                    }
                                    std::thread::sleep(std::time::Duration::from_millis(50));
                                }
                                Err(_) => break,
                            }
                        }
                        let out = child.wait_with_output().expect("wait_with_output failed");
                        (
                            if timed_out {
                                -1
                            } else {
                                out.status.code().unwrap_or(-1)
                            },
                            String::from_utf8_lossy(&out.stdout).into_owned(),
                            String::from_utf8_lossy(&out.stderr).into_owned(),
                        )
                    }
                    Err(e) => (-1, "".to_string(), format!("Failed to spawn: {}", e)),
                };

                let duration_ms = start.elapsed().as_millis() as u64;

                let receipt = CommandReceipt {
                    argv,
                    cwd: cwd.to_string_lossy().into_owned(),
                    returncode: code,
                    stdout,
                    stderr,
                    started_at,
                    duration_ms,
                    timed_out,
                };
                caller.data_mut().receipts.push(receipt.clone());

                let json = serde_json::to_vec(&receipt).unwrap();
                Ok(caller.data_mut().insert_handle(json))
            },
        )?;

        linker.func_wrap(
            "gkh",
            "store_get",
            |mut caller: Caller<'_, HostState>, ptr: u32, len: u32| -> wasmtime::Result<u32> {
                let memory = caller
                    .get_export("memory")
                    .and_then(|e| e.into_memory())
                    .ok_or_else(|| wasmtime::Error::msg("memory missing"))?;
                let mut buf = vec![0; len as usize];
                memory.read(&caller, ptr as usize, &mut buf)?;

                let key = String::from_utf8_lossy(&buf).to_string();
                let val = caller.data().kv_store.lock().unwrap().get(&key).cloned();
                if let Some(v) = val {
                    Ok(caller.data_mut().insert_handle(v))
                } else {
                    Ok(0)
                }
            },
        )?;

        linker.func_wrap(
            "gkh",
            "store_put",
            |mut caller: Caller<'_, HostState>,
             k_ptr: u32,
             k_len: u32,
             v_ptr: u32,
             v_len: u32|
             -> wasmtime::Result<()> {
                let memory = caller
                    .get_export("memory")
                    .and_then(|e| e.into_memory())
                    .ok_or_else(|| wasmtime::Error::msg("memory missing"))?;

                let mut k_buf = vec![0; k_len as usize];
                memory.read(&caller, k_ptr as usize, &mut k_buf)?;
                let key = String::from_utf8_lossy(&k_buf).to_string();

                let mut v_buf = vec![0; v_len as usize];
                memory.read(&caller, v_ptr as usize, &mut v_buf)?;

                caller.data().kv_store.lock().unwrap().insert(key, v_buf);
                Ok(())
            },
        )?;

        linker.func_wrap(
            "gkh",
            "log_event",
            |mut caller: Caller<'_, HostState>, ptr: u32, len: u32| -> wasmtime::Result<()> {
                let memory = caller
                    .get_export("memory")
                    .and_then(|e| e.into_memory())
                    .ok_or_else(|| wasmtime::Error::msg("memory missing"))?;
                let mut buf = vec![0; len as usize];
                memory.read(&caller, ptr as usize, &mut buf)?;
                let msg = String::from_utf8_lossy(&buf).into_owned();
                caller.data_mut().logs.push(msg.clone());
                println!("[guest log] {}", msg);
                Ok(())
            },
        )?;

        linker.func_wrap(
            "gkh",
            "handle_len",
            |caller: Caller<'_, HostState>, handle: u32| -> u32 {
                if let Some(data) = caller.data().handles.get(&handle) {
                    data.len() as u32
                } else {
                    0
                }
            },
        )?;

        linker.func_wrap(
            "gkh",
            "handle_read",
            |mut caller: Caller<'_, HostState>, handle: u32, ptr: u32| -> wasmtime::Result<()> {
                let memory = caller
                    .get_export("memory")
                    .and_then(|e| e.into_memory())
                    .ok_or_else(|| wasmtime::Error::msg("memory missing"))?;
                if let Some(data) = caller.data().handles.get(&handle).cloned() {
                    memory.write(&mut caller, ptr as usize, &data)?;
                }
                Ok(())
            },
        )?;

        linker.func_wrap(
            "gkh",
            "handle_drop",
            |mut caller: Caller<'_, HostState>, handle: u32| {
                caller.data_mut().handles.remove(&handle);
            },
        )?;

        let instance = linker.instantiate(&mut store, &self.module)?;
        Ok((store, instance))
    }
}

#[derive(Debug)]
pub struct PluginRunResult {
    pub output: Result<String, String>,
    pub receipts: Vec<CommandReceipt>,
    pub logs: Vec<String>,
}

/// Per-invocation execution policy for one plugin verb call: the capability
/// allowlist for `call_cli` (argv[0] exact match), resource caps (fuel +
/// linear memory), the plugin-scoped KV map, and the wall-clock timeout for
/// spawned CLI processes. KV scoping is caller-controlled by construction:
/// share one map across invocations of the same plugin for persistence,
/// give each plugin its own map for isolation.
pub struct RunPolicy {
    pub allowlist: Vec<String>,
    pub fuel_limit: u64,
    pub memory_limit: usize,
    pub kv_store: Arc<Mutex<HashMap<String, Vec<u8>>>>,
    pub cli_timeout: std::time::Duration,
}

pub fn run_plugin_verb(
    env: &PluginEnv,
    policy: RunPolicy,
    verb: &str,
    payload: &str,
) -> anyhow::Result<PluginRunResult> {
    let (mut store, instance) = env.instantiate(policy)?;

    let alloc = instance.get_typed_func::<u32, u32>(&mut store, "alloc")?;
    let dealloc = instance.get_typed_func::<(u32, u32), ()>(&mut store, "dealloc")?;
    let run_verb = instance.get_typed_func::<(u32, u32, u32, u32), u64>(&mut store, "run_verb")?;
    let memory = instance
        .get_memory(&mut store, "memory")
        .ok_or_else(|| anyhow::anyhow!("memory missing"))?;

    let verb_len = verb.len() as u32;
    let verb_ptr = alloc.call(&mut store, verb_len)?;
    memory.write(&mut store, verb_ptr as usize, verb.as_bytes())?;

    let payload_len = payload.len() as u32;
    let payload_ptr = alloc.call(&mut store, payload_len)?;
    memory.write(&mut store, payload_ptr as usize, payload.as_bytes())?;

    let res = run_verb.call(&mut store, (verb_ptr, verb_len, payload_ptr, payload_len));

    let output = match res {
        Ok(combined) => {
            let out_len = (combined >> 32) as u32;
            let out_ptr = (combined & 0xFFFFFFFF) as u32;

            let mut out_buf = vec![0; out_len as usize];
            if let Err(e) = memory.read(&mut store, out_ptr as usize, &mut out_buf) {
                Err(format!("Trap during output read: {}", e))
            } else {
                let _ = dealloc.call(&mut store, (out_ptr, out_len));
                Ok(String::from_utf8_lossy(&out_buf).to_string())
            }
        }
        Err(e) => Err(format!("Trap: {}", e)),
    };

    let _ = dealloc.call(&mut store, (verb_ptr, verb_len));
    let _ = dealloc.call(&mut store, (payload_ptr, payload_len));

    let state = store.into_data();
    let mut final_logs = state.logs;
    if let Err(ref e) = output {
        final_logs.push(e.clone());
    }

    Ok(PluginRunResult {
        output,
        receipts: state.receipts,
        logs: final_logs,
    })
}
