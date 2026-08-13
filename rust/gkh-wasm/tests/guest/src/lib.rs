

#[link(wasm_import_module = "gkh")]
unsafe extern "C" {
    fn call_cli(ptr: u32, len: u32) -> u32;
    fn store_get(key_ptr: u32, key_len: u32) -> u32;
    fn store_put(key_ptr: u32, key_len: u32, val_ptr: u32, val_len: u32);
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

#[unsafe(no_mangle)]
pub extern "C" fn dealloc(ptr: *mut u8, size: u32) {
    unsafe {
        let _ = Vec::from_raw_parts(ptr, 0, size as usize);
    }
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

#[unsafe(no_mangle)]
pub extern "C" fn run_verb(verb_ptr: u32, verb_len: u32, payload_ptr: u32, payload_len: u32) -> u64 {
    let verb = unsafe {
        let slice = std::slice::from_raw_parts(verb_ptr as *const u8, verb_len as usize);
        std::str::from_utf8(slice).unwrap_or("")
    };
    let _payload = unsafe {
        std::slice::from_raw_parts(payload_ptr as *const u8, payload_len as usize)
    };

    let result_string = match verb {
        "test_cli" => {
            // e.g. ["echo", "hello"]
            let argv = serde_json::to_string(&vec!["echo", "hello"]).unwrap();
            let handle = unsafe { call_cli(argv.as_ptr() as u32, argv.len() as u32) };
            if let Some(buf) = read_handle(handle) {
                String::from_utf8_lossy(&buf).into_owned()
            } else {
                "error".to_string()
            }
        },
        "test_denial" => {
            let argv = serde_json::to_string(&vec!["forbidden", "cmd"]).unwrap();
            let handle = unsafe { call_cli(argv.as_ptr() as u32, argv.len() as u32) };
            if let Some(buf) = read_handle(handle) {
                String::from_utf8_lossy(&buf).into_owned()
            } else {
                "error".to_string()
            }
        },
        "test_kv" => {
            let key = "my_key";
            let val = "my_value";
            unsafe { store_put(key.as_ptr() as u32, key.len() as u32, val.as_ptr() as u32, val.len() as u32) };
            
            let handle = unsafe { store_get(key.as_ptr() as u32, key.len() as u32) };
            if let Some(buf) = read_handle(handle) {
                String::from_utf8_lossy(&buf).into_owned()
            } else {
                "error".to_string()
            }
        },
        "test_exhaustion" => {
            // Infinite loop to exhaust fuel
            let mut _x = 0;
            loop {
                _x += 1;
            }
        },
        "test_oob" => {
            unsafe { call_cli(0x7FFF_FFF0, 64) };
            "unreachable".to_string()
        },
        "test_mem_trap" => {
            let mut vecs = Vec::new();
            loop {
                vecs.push(vec![0u8; 1024 * 1024]);
            }
        },
        "test_timeout" => {
            let argv = serde_json::to_string(&vec!["sleep", "5"]).unwrap();
            let handle = unsafe { call_cli(argv.as_ptr() as u32, argv.len() as u32) };
            if let Some(buf) = read_handle(handle) {
                String::from_utf8_lossy(&buf).into_owned()
            } else {
                "error".to_string()
            }
        },
        "test_receipt_retention" => {
            let argv = serde_json::to_string(&vec!["echo", "keep_receipt"]).unwrap();
            let handle = unsafe { call_cli(argv.as_ptr() as u32, argv.len() as u32) };
            unsafe { handle_drop(handle) };
            "receipt_dropped".to_string()
        },
        "test_malformed_argv" => {
            let bad_json = b"[{not_valid_json}]";
            let handle = unsafe { call_cli(bad_json.as_ptr() as u32, bad_json.len() as u32) };
            if let Some(buf) = read_handle(handle) {
                String::from_utf8_lossy(&buf).into_owned()
            } else {
                "error".to_string()
            }
        },
        "test_kv_write" => {
            let key = "shared_key";
            let val = "shared_val";
            unsafe { store_put(key.as_ptr() as u32, key.len() as u32, val.as_ptr() as u32, val.len() as u32) };
            "written".to_string()
        },
        "test_kv_read" => {
            let key = "shared_key";
            let handle = unsafe { store_get(key.as_ptr() as u32, key.len() as u32) };
            if let Some(buf) = read_handle(handle) {
                String::from_utf8_lossy(&buf).into_owned()
            } else {
                "none".to_string()
            }
        },
        _ => "unknown verb".to_string(),
    };

    let mut out_buf = result_string.into_bytes();
    let out_len = out_buf.len() as u64;
    let out_ptr = out_buf.as_mut_ptr() as u64;
    std::mem::forget(out_buf);
    
    (out_len << 32) | out_ptr
}
