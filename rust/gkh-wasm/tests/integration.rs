use gkh_wasm::{CommandReceipt, PluginEnv, RunPolicy, run_plugin_verb};
use std::path::PathBuf;
use std::process::Command;

fn build_guest() -> Vec<u8> {
    let manifest_dir = std::env::var("CARGO_MANIFEST_DIR").unwrap();
    let guest_dir = PathBuf::from(&manifest_dir).join("tests").join("guest");

    let status = Command::new("cargo")
        .current_dir(&guest_dir)
        .arg("build")
        .arg("--target")
        .arg("wasm32-unknown-unknown")
        .status()
        .expect("Failed to build guest crate");

    assert!(status.success(), "Guest build failed");

    let wasm_path = guest_dir
        .join("target")
        .join("wasm32-unknown-unknown")
        .join("debug")
        .join("guest.wasm");

    std::fs::read(&wasm_path).unwrap()
}

#[test]
fn test_happy_path_call_cli() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();

    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec!["echo".to_string()],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_cli",
        "",
    )
    .unwrap();
    let receipt: CommandReceipt = serde_json::from_str(&res.output.unwrap()).unwrap();

    assert_eq!(receipt.returncode, 0);
    assert!(receipt.stdout.contains("hello"));
}

#[test]
fn test_capability_denial() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();

    // allowlist is empty, so "forbidden" command should be denied
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_denial",
        "",
    )
    .unwrap();
    let receipt: CommandReceipt = serde_json::from_str(&res.output.unwrap()).unwrap();

    assert_eq!(receipt.returncode, -1);
    assert!(receipt.stderr.contains("Capability denied"));
}

#[test]
fn test_fuel_exhaustion() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();

    // Very small fuel limit
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let err = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 1_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_exhaustion",
        "",
    );
    assert!(err.is_err());
    assert!(format!("{:?}", err.unwrap_err()).contains("fuel"));
}

#[test]
fn test_kv_store() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();

    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_kv",
        "",
    )
    .unwrap();
    assert_eq!(res.output.unwrap(), "my_value");
}

#[test]
fn test_oob_survival() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_oob",
        "",
    );
    assert!(res.is_ok());
    let plugin_res = res.unwrap();
    assert!(plugin_res.output.is_err());
    assert!(plugin_res.output.unwrap_err().contains("Trap"));
}

#[test]
fn test_mem_trap() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 2 * 1024 * 1024,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_mem_trap",
        "",
    )
    .unwrap();
    assert!(res.output.is_err());
    let err_msg = res.output.unwrap_err();
    assert!(err_msg.contains("Trap") || err_msg.contains("memory"));
}

#[test]
fn test_call_cli_timeout() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec!["sleep".to_string()],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(1),
        },
        "test_timeout",
        "",
    )
    .unwrap();
    let receipt: CommandReceipt = serde_json::from_str(&res.output.unwrap()).unwrap();
    assert_eq!(receipt.returncode, -1);
    assert!(receipt.timed_out);
    assert!(receipt.duration_ms < 5000);
}

#[test]
fn test_receipt_retention() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec!["echo".to_string()],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_receipt_retention",
        "",
    )
    .unwrap();
    assert_eq!(res.output.unwrap(), "receipt_dropped");
    assert_eq!(res.receipts.len(), 1);
    assert_eq!(res.receipts[0].argv, vec!["echo", "keep_receipt"]);
}

#[test]
fn test_cross_plugin_kv_isolation() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();

    let kv1 = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let kv2 = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));

    let res1 = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store: kv1.clone(),
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_kv_write",
        "",
    )
    .unwrap();
    assert_eq!(res1.output.unwrap(), "written");

    let res2 = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store: kv2,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_kv_read",
        "",
    )
    .unwrap();
    assert_eq!(res2.output.unwrap(), "none");

    let res3 = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store: kv1,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_kv_read",
        "",
    )
    .unwrap();
    assert_eq!(res3.output.unwrap(), "shared_val");
}

#[test]
fn test_malformed_argv() {
    let wasm = build_guest();
    let env = PluginEnv::new(&wasm).unwrap();
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec![],
            fuel_limit: 10_000_000,
            memory_limit: 10_485_760,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "test_malformed_argv",
        "",
    )
    .unwrap();
    let receipt: CommandReceipt = serde_json::from_str(&res.output.unwrap()).unwrap();
    assert_eq!(receipt.returncode, -1);
    assert!(receipt.stderr.contains("Malformed JSON"));
}

fn build_atheneum_guest() -> Vec<u8> {
    let manifest_dir = std::env::var("CARGO_MANIFEST_DIR").unwrap();
    let guest_dir = PathBuf::from(&manifest_dir)
        .parent()
        .unwrap()
        .join("plugins")
        .join("atheneum");

    let status = Command::new("cargo")
        .current_dir(&guest_dir)
        .arg("build")
        .arg("--target")
        .arg("wasm32-unknown-unknown")
        .status()
        .expect("Failed to build atheneum guest");

    assert!(status.success(), "Atheneum guest build failed");

    let wasm_path = guest_dir
        .join("target")
        .join("wasm32-unknown-unknown")
        .join("debug")
        .join("atheneum_guest.wasm");

    std::fs::read(&wasm_path).unwrap()
}

#[test]
fn test_atheneum_guest_e2e() {
    let wasm = build_atheneum_guest();
    let env = PluginEnv::new(&wasm).unwrap();
    let kv_store = std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));

    let res = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec!["atheneum".to_string()],
            fuel_limit: 1_000_000_000,
            memory_limit: 50_000_000,
            kv_store: kv_store.clone(),
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "digest",
        "{}",
    )
    .unwrap();
    let out = res.output.unwrap();
    assert!(out.contains("\"available\": true") || out.contains("\"available\":true"));

    let res2 = run_plugin_verb(
        &env,
        RunPolicy {
            allowlist: vec!["echo".to_string()],
            fuel_limit: 1_000_000_000,
            memory_limit: 50_000_000,
            kv_store,
            cli_timeout: std::time::Duration::from_secs(60),
        },
        "digest",
        "{}",
    )
    .unwrap();

    assert!(!res2.receipts.is_empty());
    assert!(res2.receipts[0].stderr.contains("Capability denied"));
}
