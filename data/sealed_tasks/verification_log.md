## Candidate b0fc3cb882b85e8c05a1ace0f00fddc52ec3278e (llama-rs)
EXCLUDED: Diff too large: 499 lines

## Candidate 0823c0153a0034ab44296765a6f1869210b91908 (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_from_loader_llada_populates_fields
Before tail (FAIL):
x, Gpt2, Falcon, Bloom, Mpt, Phi2, Stablelm, Gemma2, Cohere2, Qwen3, Qwen3moe, Lfm2moe, Qwen35, Qwen35moe, Step35, Ernie45, Ernie45moe, Olmo2, Glm4, Exaone, Gemma3, Gemma4, Phi3, Gemma, Smollm3, Arcee, Openelm, Granite, SeedOss, Rnd1, Maincoder)" }
note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace


failures:
    model::tests::test_from_loader_llada_populates_fields

test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 1007 filtered out; finished in 0.00s


   Compiling llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/0823c015)
    Finished `release` profile [optimized] target(s) in 11.86s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)
error: test failed, to rerun pass `--lib`

After tail (PASS):

running 1 test
test model::tests::test_from_loader_llada_populates_fields ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1007 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/0823c015)
    Finished `release` profile [optimized] target(s) in 11.90s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate 9b536639d6d613082211c4d8772b45f25a09f6b2 (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_from_loader_maincoder_populates_fields
Before tail (FAIL):

ld_maincoder_graph_kv(&mut ctx, &model, n_tokens, n_...
      |               ^^^^^^^^^^^^^^^^^^^^^^^^
      |
help: a function with a similar name exists
      |
11500 -             build_maincoder_graph_kv(&mut ctx, &model, n_tokens, n_kv, n_ctx, N_VOCAB);
11500 +             build_maincoder_graph(&mut ctx, &model, n_tokens, n_kv, n_ctx, N_VOCAB);
      |

For more information about this error, try `rustc --explain E0425`.
error: could not compile `llama-rs` (lib test) due to 1 previous error

After tail (PASS):

running 1 test
test model::tests::test_from_loader_maincoder_populates_fields ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1003 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/9b536639)
    Finished `release` profile [optimized] target(s) in 11.68s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate ebc4a5dffdf67bb955760c4c9df432e21e6e59e7 (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_from_loader_rnd1_populates_fields
Before tail (FAIL):
wen, Qwen2, Gptneox, Gpt2, Falcon, Bloom, Mpt, Phi2, Stablelm, Gemma2, Cohere2, Qwen3, Qwen3moe, Lfm2moe, Qwen35, Qwen35moe, Step35, Ernie45, Ernie45moe, Olmo2, Glm4, Exaone, Gemma3, Gemma4, Phi3, Gemma, Smollm3, Arcee, Openelm, Granite, SeedOss)" }
note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace


failures:
    model::tests::test_from_loader_rnd1_populates_fields

test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 1000 filtered out; finished in 0.00s


   Compiling llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/ebc4a5df)
    Finished `release` profile [optimized] target(s) in 11.74s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)
error: test failed, to rerun pass `--lib`

After tail (PASS):

running 1 test
test model::tests::test_from_loader_rnd1_populates_fields ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1000 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/ebc4a5df)
    Finished `release` profile [optimized] target(s) in 10.80s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate f4bac2a3e8913b74e40fa9795ba32885ee8ec38e (llama-rs)
EXCLUDED: Diff too large: 406 lines

## Candidate 56c0c0d9d17785b56b9888b218408302a8831cce (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_from_loader_ernie45_populates_fields
Before tail (FAIL):

   build_ernie45_graph_kv(&mut ctx, &model, n_tokens, n_kv...
      |               ^^^^^^^^^^^^^^^^^^^^^^
      |
help: a function with a similar name exists
      |
10192 -             build_ernie45_graph_kv(&mut ctx, &model, n_tokens, n_kv, n_ctx, N_VOCAB);
10192 +             build_ernie45_graph(&mut ctx, &model, n_tokens, n_kv, n_ctx, N_VOCAB);
      |

For more information about this error, try `rustc --explain E0425`.
error: could not compile `llama-rs` (lib test) due to 1 previous error

After tail (PASS):

running 1 test
test model::tests::test_from_loader_ernie45_populates_fields ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 993 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/56c0c0d9)
    Finished `release` profile [optimized] target(s) in 11.38s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate 55d7a25c895781e6199f29287f39398d93d7ea78 (llama-rs)
EXCLUDED: Diff too large: 576 lines

## Candidate 1e1641eb8d224ea40260cfff88bbcf1a35e0e50d (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 37194f068ee5f5861e2a1b1e603e2eeff577e3a5 (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_from_loader_qwen35_populates_fields
Before tail (FAIL):
ecture 'qwen35' not yet supported (implemented: LLAMA, Qwen, Qwen2, Gptneox, Gpt2, Falcon, Bloom, Mpt, Phi2, Stablelm, Gemma2, Cohere2, Qwen3, Qwen3moe, Lfm2moe, Olmo2, Glm4, Exaone, Gemma3, Gemma4, Phi3, Gemma, Smollm3, Arcee, Openelm, Granite)" }
note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace


failures:
    model::tests::test_from_loader_qwen35_populates_fields

test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 974 filtered out; finished in 0.00s


   Compiling llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/37194f06)
    Finished `release` profile [optimized] target(s) in 9.02s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)
error: test failed, to rerun pass `--lib`

After tail (PASS):

running 1 test
test model::tests::test_from_loader_qwen35_populates_fields ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 974 filtered out; finished in 0.00s


el/staging/gkh_evolve_1_5/wt/37194f06)
    Finished `release` profile [optimized] target(s) in 9.36s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate 113db8d22e575efadaa890a55c7c6b288bbe2c7e (llama-rs)
EXCLUDED: Diff too large: 517 lines

## Candidate 0d531ec550bcf27829fed6965a80c98615154de0 (llama-rs)
EXCLUDED: Diff too large: 1235 lines

## Candidate 1ab4eaf252aa12af1dce37fa585dc15866d5235e (llama-rs)
VERIFIED.
Command: cargo test --release --lib mul_mat_unsupported_type_pair_aborts
Before tail (FAIL):

running 1 test
test compute::tests::mul_mat_unsupported_type_pair_aborts - should panic ... FAILED

failures:

---- compute::tests::mul_mat_unsupported_type_pair_aborts stdout ----
note: test did not panic as expected at src/compute.rs:3012:8

failures:
    compute::tests::mul_mat_unsupported_type_pair_aborts

test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 941 filtered out; finished in 0.00s


   Compiling llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/1ab4eaf2)
    Finished `release` profile [optimized] target(s) in 9.13s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)
error: test failed, to rerun pass `--lib`

After tail (PASS):

running 1 test
test compute::tests::mul_mat_unsupported_type_pair_aborts - should panic ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 941 filtered out; finished in 0.00s


el/staging/gkh_evolve_1_5/wt/1ab4eaf2)
    Finished `release` profile [optimized] target(s) in 9.11s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate 8b3ac302c48d2e1b7b78d775942bae88a98efddd (llama-rs)
EXCLUDED: Diff too large: 485 lines

## Candidate a47401cd30c356cf302f57cd1bc140ce6aacea32 (llama-rs)
EXCLUDED: Diff too large: 8386 lines

## Candidate 504dc2f5f6ea5733dce8d577f9076faac8ea21a0 (llama-rs)
EXCLUDED: Diff too large: 721 lines

## Candidate 8ef136edfd6df1a7290bf5c269f127884d2ebed0 (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_from_loader_paddleocr_populates_fields
Before tail (FAIL):

ld_paddleocr_graph_kv(&mut ctx, &model, n_tokens, n_...
      |               ^^^^^^^^^^^^^^^^^^^^^^^^
      |
help: a function with a similar name exists
      |
16033 -             build_paddleocr_graph_kv(&mut ctx, &model, n_tokens, n_kv, n_ctx, N_VOCAB);
16033 +             build_paddleocr_graph(&mut ctx, &model, n_tokens, n_kv, n_ctx, N_VOCAB);
      |

For more information about this error, try `rustc --explain E0425`.
error: could not compile `llama-rs` (lib test) due to 1 previous error

After tail (PASS):

running 1 test
test model::tests::test_from_loader_paddleocr_populates_fields ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1049 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/8ef136ed)
    Finished `release` profile [optimized] target(s) in 12.16s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate de9126187c037a7122a0c1aa40b038d1f706a5c4 (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_from_loader_eurobert_populates_fields
Before tail (FAIL):

      |
   22 | pub enum LlmType {
      | ---------------- variant, associated function, or constant `Small` not found for this enum
...
13068 |         assert_eq!(model.model_type, crate::model::LlmType::Small);
      |                                                             ^^^^^ variant, associated function, or constant not found in `model::LlmType`

For more information about this error, try `rustc --explain E0599`.
error: could not compile `llama-rs` (lib test) due to 1 previous error

After tail (PASS):

running 1 test
test model::tests::test_from_loader_eurobert_populates_fields ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1046 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/de912618)
    Finished `release` profile [optimized] target(s) in 12.43s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate 076801e0d6d49b82345fd748c465ecbfee516b87 (llama-rs)
EXCLUDED: Diff too large: 659 lines

## Candidate e9b6eebdf588c52e2af30ba86030f900b4d7fb91 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 9412603d8f7a5f1310d1876cbbe63aad3c9e7bd4 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 295c2ea94e584b43d79794a5329a1f51e1ae6371 (llama-rs)
VERIFIED.
Command: cargo test --release --lib test_tensor_by_name_finds_named_leaf
Before tail (FAIL):

ruct `ggml_graph::GgmlContextState` in the current scope
    --> src/ggml_graph.rs:2626:17
     |
 359 | pub struct GgmlContextState {
     | --------------------------- method `layer_output` not found for this struct
...
2626 |             ctx.layer_output(1).is_none(),
     |                 ^^^^^^^^^^^^ method not found in `ggml_graph::GgmlContextState`

For more information about this error, try `rustc --explain E0599`.
error: could not compile `llama-rs` (lib test) due to 6 previous errors

After tail (PASS):

running 1 test
test ggml_graph::tests::test_tensor_by_name_finds_named_leaf ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1483 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/295c2ea9)
    Finished `release` profile [optimized] target(s) in 31.89s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-1d7446b6b5db074e)


## Candidate c10461f8392da87f8ff40e3b23b6ab1b582ea6de (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate f20631ea3dc1e3d02c534557f6db7874cfe809e2 (llama-rs)
EXCLUDED: Diff too large: 42913 lines

## Candidate df699f1041ed21b087ef3b809c21a3eaf8bce81b (llama-rs)
EXCLUDED: Diff too large: 918 lines

## Candidate 9dba3f9ec8532208b13b3c03c6db690f86ceeeec (llama-rs)
EXCLUDED: Diff too large: 1452 lines

## Candidate 313469da13392b330f9bc4c95312db0b2c264d39 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate fcc9b8fc6b81c63a21d13c9f7b78feaae0575edd (llama-rs)
EXCLUDED: Diff too large: 519 lines

## Candidate d34a99c99365a5ae7e77034b56c5195b5af0eb70 (llama-rs)
EXCLUDED: Diff too large: 448 lines

## Candidate a4373783953bc534167cfdc8adc3c7bee8dd5ef3 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_backend_get_rows_f32_matches_cpu_oracle
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/a4373783)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate dfc8963d71e8a2d0463c19fdc78b9a5524c12cc7 (llama-rs)
EXCLUDED: Diff too large: 535 lines

## Candidate f71c97440f566154b462b4804a07aefe806e6bdb (llama-rs)
EXCLUDED: Diff too large: 11089 lines

## Candidate 4feb745e920ca9fdcf9fac3636e0479b9db6848f (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 1cc7d12f1176739c38489266457b170473ec3e0b (llama-rs)
EXCLUDED: Diff too large: 717 lines

## Candidate e24f37b606038fc84e4f46b960e56e1ecbb5632e (llama-rs)
EXCLUDED: Diff too large: 541 lines

## Candidate 49c27d1cc7de8cc5e1ffe4911273a5aa2faf3ae3 (llama-rs)
EXCLUDED: Diff too large: 1232 lines

## Candidate 7473ce2c502a12d162c81fd5de6c0965b2440184 (llama-rs)
EXCLUDED: Diff too large: 5931 lines

## Candidate 9f6f9d0b8655bbc0d4bb89ae17b3d1b11d0e3023 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 912abd606bb118fcafa8978620c10cc8b23d2131 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 5fde31cb5ede97cfab001e266c39012bcc864d0d (llama-rs)
EXCLUDED: Diff too large: 584 lines

## Candidate 37d65b7cfa60e763ce9c6b74e041f29e225f08d0 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate b3ed74e0ed292da65d6a12073675a8950b462c66 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate d7e1090ac4983ea1aa232b4a5343b7d5973b430d (llama-rs)
EXCLUDED: Diff too large: 1479 lines

## Candidate ba3300fdb24043bf8723a573c55f9bedba906668 (llama-rs)
EXCLUDED: Diff too large: 927 lines

## Candidate a8f22d06d32a38d03676c8c9d35ddfd9013d78ce (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/a8f22d06)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 21674977bc4ce1f64677f84f3cb9118f5e3f60cd (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_q6_k_q8_k_act_opt_matches_non_opt_output_head
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/21674977)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 8f24ec58af1f2412e98d09d9d3c153b8ad98aa4a (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 96ede89b7c23f8a8b96b27c4d4a95ab0058d2e68 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib hip_graph_replay_arch_allowed_allows_verified_archs
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/96ede89b)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 91ca5f2b377d76dae712ae70145432bccfb1d06f (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_backend_glu_fusion_requires_swiglu
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/91ca5f2b)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 3de623bd43a85b847075df6dee2639df7d310f1e (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 59eb4933798f51b7bf1064b1971d49e3439c68ad (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 569488b4ae57e7eb5ec7115d91a93cf2e67ee39f (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 9a472081824484f475a233deb2a9fd1dd859d236 (llama-rs)
EXCLUDED: Diff too large: 539 lines

## Candidate cc12466274bbc5ca4c57be88682f83dd1dd94f3d (llama-rs)
EXCLUDED: Diff too large: 1102 lines

## Candidate cca6d9b402ed1f0c32a429c4a02fb953bd8bad54 (llama-rs)
EXCLUDED: Diff too large: 403 lines

## Candidate b1a94503cee23ee4d559b743806139fa6d5efe72 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 366dcacd78f471dcef972048ab2416fe66f1f183 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_persistent_context_reuse_refills_logits_hip
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/366dcacd)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate d5a0e7f595fcf6837b773a752fcaba7ee162712c (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate a105c5c886c369fb840e580525cbdf487518f97f (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 4445698a4754781e1f3827f57b539e1560a56ec3 (llama-rs)
EXCLUDED: Diff too large: 732 lines

## Candidate 7fd998921284416fbd564f7aa9c61d077fcb2a49 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate f4ef2cafaf34023c729b0f2e1b17c9e5dd238a27 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/f4ef2caf)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 056d919778de6901da90a5f66aa538adb8a70403 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/056d9197)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 7a07d9305356831745cec0bda52e5081ccbe93fa (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_q5_0_f32act_opt_matches_f32act
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/7a07d930)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 919784f1ff8398077fce296542b6bd7d69fa57c1 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate e25c5c1273660993b32a1a5485f28dfa1c21acd5 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 91e2600b699fbcf56a5488d8ef07ea2bbb04a97f (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/91e2600b)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate b209dca81a2ae35f55e0130da21c197bc23216c5 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_q8_1_activation_roundtrip_matches_ref
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/b209dca8)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate df96924fe344bda0ea9d11728f97a6dec30c2dd5 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate f3492dcc8f1d1b6231da85eb53fc41886f86d301 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate b1fcd6a45c99e54fb28309573f0e258253a1c07b (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib only_full_blocks_are_cached
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/b1fcd6a4)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate eecb36cfdb4eeea8cc7447a952da87e5ade3ff1b (llama-rs)
EXCLUDED: No production files/hunks modified

## Candidate ca1d5c6b94d3f351e2b368a8fe2c079ba33a16a2 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 7c3a73f1634d1c25a8922000811cb7e27b35ed0a (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate d69f1a86709a820a6546af495aff80e2af3e17b8 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib block_table_phys_row_matches_modular_reference
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/d69f1a86)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate f2dd8c568726cdb58dc6a3a7c1a3c4824f7ad1a4 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_backend_get_rows_f32_expert_gather_batch_slices
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/f2dd8c56)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 893db2322a8e2b55ddcd1f8e6d59dbf135581a11 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib kv_pool_layout_is_packed_and_ordered
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/893db232)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 654881cab297042e30499bca54ff05f7c395e968 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 627ad596e8f81b48bd516e44a81db4de58e787a8 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib paged_blocks_per_seq_is_ceil_div_bs
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/627ad596)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate fe44b3b0e25daea1781cfca522585a15600c6ee2 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate bed4259fc26061cb31285c298f283c6791db2883 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib phys_row_is_identity_in_s1
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/bed4259f)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate e5888899f1c46827fd8376607b282801ecf12ce9 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_strided_view_refresh_no_oob_no_truncation
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/e5888899)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 09f88753d97698d5dd15a5f496c16dcfa401d63b (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 78e65637baa4c30c2a1ea9cd9383172e5bbc9b5c (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib kv_quant_mode_vonly4_forces_f16_k_turbo4_v
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/78e65637)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 46b7b14b2063acce006d754db161c30711cc605b (llama-rs)
EXCLUDED: Diff too large: 217945 lines

## Candidate 273c83017e5864e6cca6ac87660215fa0cc32f58 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib turbo_set_rows_gpu_matches_cpu
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/273c8301)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 179c5f29b975c7c946909659b821c85e0f722ae3 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_qwen35_kv_leaves_honor_cache_types
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/179c5f29)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 05c88a6e54f670e424cc5b1c2391c6e91cc2cef5 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_mul_mat_f16_src0_computes_on_gpu
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/05c88a6e)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 21a9ce6c399c09b73f75ade7f5d601edd3869cf9 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_f16_kv_set_rows_flash_readback_matches_written
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/21a9ce6c)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 901baf0b2cd522b82cbfdb4040a17d4639faadb2 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate c586ef96619525f25e48e1d6396a22cd837236d8 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib registered_expert_exposes_host_len_and_ptr
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/c586ef96)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 5c5c41dfd18516e592f7703c3f467ddb8b279318 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_a3b_len3_rope_dimension_sections_present
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/5c5c41df)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 759d62021c11c6fc529b70daed78b69512cf316c (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib registered_expert_exposes_host_len_and_ptr
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/759d6202)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 80fd20a56fda793ea7a403f0856f85e08e2aa4ce (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib repeated_token_trajectory_replays_byte_exact
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/80fd20a5)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 5117a16f201a308d690d20210bfa8ab547c1287b (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_mulmatid_q4_k_expert_granular_bitexact
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/5117a16f)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate b73b25da71db5971ab1d2a20299743bc80bd8632 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate d0be67f451ceb5697bb4f38f55bb95bf18ec44e0 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_build_ngl0_routes_cpu_reference_executor
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/d0be67f4)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate a773bbe0bf1385b7e10f848fb556b25c450001ff (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_persistent_context_reuse_cpu_forward_coherent
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/a773bbe0)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 6aaccd45d6f5588cbadf224904713a507d291e9d (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate cb4c91aca5f145f3cf7b92d5077159427c2c0b76 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_graph_allocator_router_intermediate_not_reused_before_last_consumer
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/cb4c91ac)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 451888937d2d83ec980db5bd7bec684df6d42564 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 32e83c8c37a5b2acfd95e74e42b023113d5a8359 (llama-rs)
EXCLUDED: No production files/hunks modified

## Candidate 577c962ac39780c720a86e45a53a5738b67ccddd (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 8a45f697bf4b1ae71e7d4ce9fe0ad6a44e9989ad (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 6768b858673bf3c31d72405164b2d7a735eca107 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_backend_flash_attn_ext_decode_f16_d256_gqa
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/6768b858)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 0da888ec8bd0b99125c08e9a46a5a2f253964cb6 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib kscore_payload_mse_bytes_match_shipped_codec
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/0da888ec)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 716648294573d37deeae5266b81253536948f73a (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib json_all_null_is_valid_schema_v1
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/71664829)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 8db3a7bed094dc2ab5c7600cbe9381e0339ed6d8 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 0bf0b7807577732bc1cfeeab8afc3cc6a1e89eab (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 93af38e9fce126342f9a442646e4297a1475aa64 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/93af38e9)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate e4632a7067ffae704d235242875eb2ce81bc1fc8 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 9dbb109d363701828a5ee9585dc46de2eb91fd26 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate af5c8ce3f5589e53b786486e1f8b29f603bb3097 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 4cb9a493c8c7219e9f32ed5bd90d3b42cd2f3cc5 (llama-rs)
EXCLUDED: Diff too large: 747 lines

## Candidate bf5e2e1cf9caeb9afe2ebc887d39fa24bbcf3385 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate e721cfd70d560571dd789c39eddbf1fd52f090ac (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 1d317a7de174a5ee8361ea678b321c963b53c545 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate c900cef467209d514ff074618e8bd6196a1183ff (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate b28fc30eafa8377a65750ae9579e3039457d62da (llama-rs)
EXCLUDED: Diff too large: 469 lines

## Candidate e360871a7b15cc3f49cccb1122b4cdf85256835e (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/e360871a)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate e866b1866fd181ca2bc19f3588d333bc735b92c2 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 36331fca08c4ae5fa8eb10b1b0977905e42a3aa5 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 0361dd1e1c57ab4d0deeee8f67f0f1930fe07970 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/0361dd1e)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 6e70e0927237b631b81d6dc817fd7c1041f14286 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib h2d_copy_plan_capture_never_uses_pinned_pool
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/6e70e092)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate e7bb5ac9dfa3ae4049e446ffba9b0a2428f61848 (llama-rs)
EXCLUDED: Diff too large: 21129 lines

## Candidate 51cd4926b35fef6c051d06f24829aabe83e78307 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate d3ada694d6a5a0c05f521de0aa1f2f58a0b72100 (llama-rs)
EXCLUDED: No production files/hunks modified

## Candidate de9bc26e74f827afbacb2e1f1a3d51b4f57c813c (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 93fb2e369fd3a4b7fac4fa1541c810e73a3ee179 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib hip_graph_mode_denied_verdict_refuses_explicit_opt_in
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/93fb2e36)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 8201cb09ecc926408a2f99a712a5a8d3358caaca (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 3f446f2ec2dd1760f2d8683fe195d8d30396a82f (llama-rs)
EXCLUDED: No production files/hunks modified

## Candidate 01bb56ac7610ef9237cb87cd92550063b30efaf3 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 16f7e367cfc619b62374aecfbabfd4caa0a94a97 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_mmvq_q6_k_large_n_bit_identical_dense_shapes
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/16f7e367)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 019e48eb8e433285374b68bc3a8e60c3aa7e3cd0 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_soft_max_tuned_byte_identical_router_shape
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/019e48eb)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 17bd929ffe187d4addd537dd08291679df087ad6 (llama-rs)
EXCLUDED: Diff too large: 472 lines

## Candidate 806e12032d664a5dc51a3faac0df287d45f4c643 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate aa9ad7cafa3cf7336ae5784a69bea7133ef3f921 (llama-rs)
EXCLUDED: Diff too large: 700 lines

## Candidate 681cc8eeee3990690c09c7fcca5529f8c2a934b3 (llama-rs)
EXCLUDED: Diff too large: 443 lines

## Candidate 7604c8ce97122f8c1a2c0f9608f31137de904461 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib round_trip_preserves_fields_and_bytes
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/7604c8ce)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 1c48a99d7029ece3ac3f618c5748a68278084ae2 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/1c48a99d)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 192cf60fce0efd643ebf5861ff85aed20768c5d1 (llama-rs)
EXCLUDED: Diff too large: 2436 lines

## Candidate 9067f07ec707f5f1bffe3d9bcdfaa291bb743e07 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib reset_thread_local_capture_state
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/9067f07e)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate a34a4577bc88105ae418bb77a0ef134020e33f91 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/a34a4577)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate aa96388a4565bbe24039835d6c7b30219660b315 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/aa96388a)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 33a21108d1883d186cb1360da0d9ea7c1c42ce5b (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate f833cfec39161fe20468fdf9029bd013d564f1d0 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_gate_live_h_sourcing_step_0
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/f833cfec)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate e1c1121a7d92c58c13496d6053ffd73928bb3381 (llama-rs)
EXCLUDED: No production files/hunks modified

## Candidate 88cc75813df824694eaec1cbc078da9b2e1c9a86 (llama-rs)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --features hip,opt-gemv --lib test_key_determinism
Tail:

error: failed to get `tinyptrmap` as a dependency of package `llama-rs v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/88cc7581)`

Caused by:
  failed to load source for dependency `tinyptrmap`

Caused by:
  unable to update /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers

Caused by:
  failed to read `/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/tinypointers/Cargo.toml`

Caused by:
  No such file or directory (os error 2)


## Candidate 7862c5a2daadac4b149cfe278dea43e701c4af12 (llama-rs)
VERIFIED.
Command: cargo test --release --features hip,opt-gemv --lib test_mmq_wmma_prefill_ok_predicate
Before tail (FAIL):

  assert!(!mmq_wmma_prefill_ok(
      |                  ^^^^^^^^^^^^^^^^^^^ not found in this scope

error[E0425]: cannot find function `mmq_wmma_prefill_ok` in this scope
     --> src/backend_hip.rs:23242:12
      |
23242 | ...   if mmq_wmma_prefill_ok(a_type, m, GgmlType::F32, GgmlType::F32) {
      |          ^^^^^^^^^^^^^^^^^^^ not found in this scope

For more information about this error, try `rustc --explain E0425`.
error: could not compile `llama-rs` (lib test) due to 9 previous errors

After tail (PASS):

running 1 test
test backend_hip::tests::test_mmq_wmma_prefill_ok_predicate ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1852 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/7862c5a2)
    Finished `release` profile [optimized] target(s) in 51.69s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-b0c39fd47ae0e72f)


## Candidate 16a139199d99204243340fbcb51c7af7ca565c66 (llama-rs)
EXCLUDED: Diff too large: 445 lines

## Candidate 7a38c706a25746f79159f853c922fd2c8c012868 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate f9e3a58b86e2018aa399308c1c3f02bcc2743d76 (llama-rs)
EXCLUDED: Before-state check passed (expected FAIL).
Verify command: cargo test --release --features hip,opt-gemv --lib
Tail:
okenizer_basic ... ok
test vocab::tokenizer_session_tests::test_wpm_wraps_bos_sep ... ok
test turboquant::tests::qjl_score_rmse_regression_measures_reference_behavior ... ok
test turboquant::tests::kscore_real_rows_qjl_bias_and_variance_tradeoff ... ok
test turboquant::tests::kscore_real_rows_renorm_reduces_bias ... ok
test turboquant::tests::qjl_estimator_unbiased_over_projection_resample ... ok

test result: ok. 1849 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 13.38s



## Candidate 1617825fd23ef3a5bd5bdf0217030f91c67f7f2a (llama-rs)
EXCLUDED: Before-state check passed (expected FAIL).
Verify command: cargo test --release --features hip,opt-gemv --lib test_hip_backend_flash_attn_ext_prefill_correctness
Tail:

running 1 test
test backend_hip::tests::test_hip_backend_flash_attn_ext_prefill_correctness ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1850 filtered out; finished in 0.07s



## Candidate 7c3502185054df9fdcc0845d9ea30bc537fd0a2c (llama-rs)
VERIFIED.
Command: cargo test --release --features hip,opt-gemv --lib test_prompt_gate_aborts_soft_prompt_position
Before tail (FAIL):

d `abort_threshold` on type `walker::Walker<'_>`
   --> src/walker/mod.rs:919:20
    |
919 |             walker.abort_threshold,
    |                    ^^^^^^^^^^^^^^^ unknown field
    |
    = note: available fields are: `graph`, `gate_input`, `threshold`, `current_traj`, `current_pos` ... and 4 others

Some errors have detailed explanations: E0425, E0609.
For more information about an error, try `rustc --explain E0425`.
error: could not compile `llama-rs` (lib test) due to 6 previous errors

After tail (PASS):

running 1 test
test walker::tests::test_prompt_gate_aborts_soft_prompt_position ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1878 filtered out; finished in 0.00s


l/staging/gkh_evolve_1_5/wt/7c350218)
    Finished `release` profile [optimized] target(s) in 39.62s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-b0c39fd47ae0e72f)


## Candidate f51e75995cd541d084dfaefd5be26a88e0416ea7 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 10011d58c92f008b0e17366cb79fadbf9df50117 (llama-rs)
VERIFIED.
Command: cargo test --release --features hip,opt-gemv --lib test_hip_mmq_q6_k_wmma_bit_parity
Before tail (FAIL):

d function `llama_rs_hip_mmq_mul_mat_q4_k_wmma` defined here
...
19886 |               llama_rs_hip_mmq_mul_mat_q6_k_wmma(
      |               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
      |
help: a function with a similar name exists
      |
19886 -             llama_rs_hip_mmq_mul_mat_q6_k_wmma(
19886 +             llama_rs_hip_mmq_mul_mat_q4_k_wmma(
      |

For more information about this error, try `rustc --explain E0425`.
error: could not compile `llama-rs` (lib test) due to 1 previous error

After tail (PASS):

running 1 test
test backend_hip::tests::test_hip_mmq_q6_k_wmma_bit_parity ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1857 filtered out; finished in 0.39s


l/staging/gkh_evolve_1_5/wt/10011d58)
    Finished `release` profile [optimized] target(s) in 56.69s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/llama_rs-b0c39fd47ae0e72f)


## Candidate 3e04fa0e0467f9bd4720a748cb2ac9d2b3060fbb (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib
Tail:

d import: `storage::*`
  --> src/lib.rs:22:9
   |
22 | pub use storage::*;
   |         ^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:24:9
   |
24 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

Some errors have detailed explanations: E0432, E0583.
For more information about an error, try `rustc --explain E0432`.
warning: `memoria` (lib test) generated 5 warnings
error: could not compile `memoria` (lib test) due to 6 previous errors; 5 warnings emitted


## Candidate 1729f8741ebf41fd508684e6ffb7a2d752f5a55d (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib test_semantic_routing_resolves_gap
Tail:

d import: `storage::*`
  --> src/lib.rs:22:9
   |
22 | pub use storage::*;
   |         ^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:24:9
   |
24 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

Some errors have detailed explanations: E0432, E0583.
For more information about an error, try `rustc --explain E0432`.
warning: `memoria` (lib test) generated 5 warnings
error: could not compile `memoria` (lib test) due to 6 previous errors; 5 warnings emitted


## Candidate 8883f29aea3b0d9481c4f130891ed53d62fa28a7 (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib edges_by_origin_counts_harvested_and_grafted_separately
Tail:

d import: `storage::*`
  --> src/lib.rs:22:9
   |
22 | pub use storage::*;
   |         ^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:24:9
   |
24 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

Some errors have detailed explanations: E0432, E0583.
For more information about an error, try `rustc --explain E0432`.
warning: `memoria` (lib test) generated 5 warnings
error: could not compile `memoria` (lib test) due to 6 previous errors; 5 warnings emitted


## Candidate 702bd85150bb690bf633ed33a83b254d5427ce6d (memoria)
EXCLUDED: No test files/hunks modified

## Candidate 7adafb3dc845b64025210949e4805002844ec8fe (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib test_tokenize_simple_prompt
Tail:

/lib.rs:21:9
   |
21 | pub use storage_data_structures::*;
   |         ^^^^^^^^^^^^^^^^^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:22:9
   |
22 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

Some errors have detailed explanations: E0432, E0583.
For more information about an error, try `rustc --explain E0432`.
warning: `memoria` (lib test) generated 6 warnings
error: could not compile `memoria` (lib test) due to 8 previous errors; 6 warnings emitted


## Candidate 955c6c1b1c21484b7deb02da284ea6171debaa71 (memoria)
EXCLUDED: No test files/hunks modified

## Candidate 9264f583e735e0d6afd4911a5fcdadcab083e0f5 (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib test_local_als_update
Tail:

*;
   |         ^^^^^^^^^^^^^^^^^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:22:9
   |
22 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

warning: unused import: `trace::*`
  --> src/lib.rs:23:9
   |
23 | pub use trace::*;
   |         ^^^^^^^^

For more information about this error, try `rustc --explain E0583`.
warning: `memoria` (lib test) generated 7 warnings
error: could not compile `memoria` (lib test) due to 9 previous errors; 7 warnings emitted


## Candidate a92bddcb52fb106b3f3130f073afea27f56d92e6 (memoria)
EXCLUDED: No test files/hunks modified

## Candidate 2541bd9d356858c652dc787f26dd2661c38482ac (memoria)
EXCLUDED: Failed to create worktree. err: fatal: invalid reference: 2541bd9d356858c652dc787f26dd2661c38482ac^1


## Candidate f9ee3a682e30cbdbea40144dc3792a141a7220c6 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate c87245a56af714f240535194493563180379603e (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate 190692342eb136b519c909801584e856b3b673fe (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate f407f874c09ceef52c19b8b945890a09fe09693f (llama-rs)
EXCLUDED: Before-state check passed (expected FAIL).
Verify command: cargo test --release --features hip,opt-gemv --lib test_node_evaluation
Tail:

running 0 tests

test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 1882 filtered out; finished in 0.00s



## Candidate 3c6dff7dc503425a2d19ec0d8918402e79f1ff6f (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib test_adaptive_threshold_admits_sub_threshold_successors
Tail:

d import: `storage::*`
  --> src/lib.rs:24:9
   |
24 | pub use storage::*;
   |         ^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:26:9
   |
26 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

Some errors have detailed explanations: E0432, E0583.
For more information about an error, try `rustc --explain E0432`.
warning: `memoria` (lib test) generated 5 warnings
error: could not compile `memoria` (lib test) due to 6 previous errors; 5 warnings emitted


## Candidate 82858ab2efcc541290af6b93467080bad95c8fb0 (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib new
Tail:

d import: `storage::*`
  --> src/lib.rs:24:9
   |
24 | pub use storage::*;
   |         ^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:26:9
   |
26 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

Some errors have detailed explanations: E0432, E0583.
For more information about an error, try `rustc --explain E0432`.
warning: `memoria` (lib test) generated 5 warnings
error: could not compile `memoria` (lib test) due to 6 previous errors; 5 warnings emitted


## Candidate 5ec765d9ad2ce48751d25c1f33f13e78e979febe (memoria)
EXCLUDED: No test files/hunks modified

## Candidate 6922d2c960545decafc5a983c9daef52b2b7bde7 (memoria)
EXCLUDED: No test files/hunks modified

## Candidate d4921b938510f2297e013543a13d51ddfe555de0 (memoria)
EXCLUDED: After-state check failed (expected PASS).
Verify command: cargo test --release --lib read_back_reaches_next_paragraph_walker
Tail:

d import: `storage::*`
  --> src/lib.rs:25:9
   |
25 | pub use storage::*;
   |         ^^^^^^^^^^

warning: unused import: `storage_manager::*`
  --> src/lib.rs:27:9
   |
27 | pub use storage_manager::*;
   |         ^^^^^^^^^^^^^^^^^^

Some errors have detailed explanations: E0432, E0583.
For more information about an error, try `rustc --explain E0432`.
warning: `memoria` (lib test) generated 5 warnings
error: could not compile `memoria` (lib test) due to 6 previous errors; 5 warnings emitted


## Candidate e8bc6f640d1d677c5628434def7d5845f15d6f03 (memoria)
EXCLUDED: Diff too large: 2482 lines

## Candidate fca4a2a23a4c910f2f63d6d46736959180de6634 (llama-rs)
EXCLUDED: No test files/hunks modified

## Candidate c86cfe189aea2a28da63eb2d6d13f8933734889a (memoria)
VERIFIED.
Command: cargo test --release --lib update_rejects_nonfinite
Before tail (FAIL):

gument #7
     |
note: function defined here
    --> src/training.rs:327:4
     |
 327 | fn apply_candidate_update(
     |    ^^^^^^^^^^^^^^^^^^^^^^
help: remove the extra argument
     |
1520 -             },
1521 -             &mut hygiene,
1520 +             },
     |

Some errors have detailed explanations: E0061, E0308, E0425, E0433, E0599, E0600, E0609.
For more information about an error, try `rustc --explain E0061`.
error: could not compile `memoria` (lib test) due to 37 previous errors

After tail (PASS):

running 2 tests
test tensor_network::tests::test_local_als_update_rejects_nonfinite ... ok
test projections::tests::update_rejects_nonfinite ... ok

test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 142 filtered out; finished in 0.00s


nel/staging/gkh_evolve_1_5/wt/c86cfe18)
    Finished `release` profile [optimized] target(s) in 3.33s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)


## Candidate 955c952a33444593c3374af586501abba79fc3da (memoria)
EXCLUDED: Diff too large: 791 lines

## Candidate 40dbc6f29f47bb2a181f3b5a251e83d4f4ed0bf2 (grounded-kernel)
EXCLUDED: Before-state check passed (expected FAIL).
Verify command: cargo test --release --lib
Tail:

running 1 test
test tests::it_works ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s



## Candidate ef2c74d8b0739a4610fbd51216e5504d584fa8bf (memoria)
EXCLUDED: Diff too large: 548 lines

## Candidate 8f284c812411606cd354d5790d4b11e554b3a6bd (memoria)
VERIFIED.
Command: cargo test --release --lib polarity_log_populated_and_deterministic
Before tail (FAIL):

y` on type `training::TrainOutcome`
    --> src/training.rs:2006:23
     |
2006 |         assert!(quiet.polarity.is_none());
     |                       ^^^^^^^^ unknown field
     |
     = note: available fields are: `projections`, `graph`, `shadow`, `dynamic_edges`, `dynamic_edge_count` ... and 6 others

Some errors have detailed explanations: E0560, E0609.
For more information about an error, try `rustc --explain E0560`.
error: could not compile `memoria` (lib test) due to 9 previous errors

After tail (PASS):

running 1 test
test training::tests::polarity_log_populated_and_deterministic ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 150 filtered out; finished in 0.00s


nel/staging/gkh_evolve_1_5/wt/8f284c81)
    Finished `release` profile [optimized] target(s) in 3.49s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)


## Candidate 98b31327484c771c080200c1173ce0c1150b92de (memoria)
VERIFIED.
Command: cargo test --release --lib placebo_reassign_destroys_pairing
Before tail (FAIL):

Compiling memoria v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/98b31327)
error[E0425]: cannot find function `placebo_reassign_candidates` in this scope
    --> src/training.rs:1909:13
     |
1909 |             placebo_reassign_candidates(&mut rewards, &mut rng);
     |             ^^^^^^^^^^^^^^^^^^^^^^^^^^^ not found in this scope

For more information about this error, try `rustc --explain E0425`.
error: could not compile `memoria` (lib test) due to 1 previous error

After tail (PASS):

running 1 test
test training::tests::placebo_reassign_destroys_pairing ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 149 filtered out; finished in 0.00s


nel/staging/gkh_evolve_1_5/wt/98b31327)
    Finished `release` profile [optimized] target(s) in 3.44s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)


## Candidate 76cc7436c6f0bfcf62ef7c5050302f890167c097 (memoria)
EXCLUDED: No test files/hunks modified

## Candidate 01a70e7fed996ee6be2bd552c0373d8c01f115b9 (memoria)
EXCLUDED: Diff too large: 1827 lines

## Candidate 83c5720c4eafa166d771a4c14757cecdfa734f4a (grounded-kernel)
EXCLUDED: After-state check failed (expected PASS).
Verify command: uv run --with pytest pytest tests/test_skills.py::test_learn_skill_nonexistent_verb -x
Tail:
============================= test session starts ==============================
platform linux -- Python 3.13.13, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/83c5720c
configfile: pyproject.toml
collected 0 items

============================ no tests ran in 0.02s =============================

ERROR: not found: /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/83c5720c/tests/test_skills.py::test_learn_skill_nonexistent_verb
(no match in any of [<Module test_skills.py>])



## Candidate ef6800ed5d354e5fc313ec7183bce90d0e3b533b (grounded-kernel)
EXCLUDED: After-state check failed (expected PASS).
Verify command: uv run --with pytest pytest tests/test_ledger.py::test_receipt_hashing_is_deterministic -x
Tail:
============================= test session starts ==============================
platform linux -- Python 3.13.13, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/ef6800ed
configfile: pyproject.toml
collected 0 items

============================ no tests ran in 0.02s =============================

ERROR: not found: /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/ef6800ed/tests/test_ledger.py::test_receipt_hashing_is_deterministic
(no match in any of [<Module test_ledger.py>])



## Candidate 8a9e37030627c22505af743d713ef33e6c2e09b4 (memoria)
VERIFIED.
Command: cargo test --release --lib graft_dedup_arm_ignores_vacuous_quiescence
Before tail (FAIL):
ut ----

thread 'training::tests::graft_dedup_arm_ignores_vacuous_quiescence' (344735) panicked at src/training.rs:2123:9:
assertion `left == right` failed: graft_dedup arm must not early-stop on a vacuous quiescence signal
  left: 1
 right: 2
note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace


failures:
    training::tests::graft_dedup_arm_ignores_vacuous_quiescence

test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 159 filtered out; finished in 0.02s


   Compiling memoria v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/8a9e3703)
    Finished `release` profile [optimized] target(s) in 3.69s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)
error: test failed, to rerun pass `--lib`

After tail (PASS):

running 1 test
test training::tests::graft_dedup_arm_ignores_vacuous_quiescence ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 159 filtered out; finished in 0.05s


nel/staging/gkh_evolve_1_5/wt/8a9e3703)
    Finished `release` profile [optimized] target(s) in 3.58s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)


## Candidate 76cec84fa0d06c59d4de3fcc68993f51a55876a6 (memoria)
VERIFIED.
Command: cargo test --release --lib
Before tail (FAIL):
no_grafts' (345066) panicked at src/training.rs:1756:9:
assertion `left == right` failed: grafting=false arms must run the full epoch cap: quiescence is vacuous without graft dynamics and must not early-stop (M2_9_SPEC.md §2)
  left: 1
 right: 2
note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace


failures:
    training::tests::grafting_disabled_arm_produces_no_grafts

test result: FAILED. 153 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.05s


   Compiling memoria v0.1.0 (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/76cec84f)
    Finished `release` profile [optimized] target(s) in 3.63s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)
error: test failed, to rerun pass `--lib`

After tail (PASS):
 ok
test walker::tests::test_seeded_rng_reproduces_trajectory ... ok
test walker::tests::test_semantic_routing_resolves_gap ... ok
test projections::tests::update_holds_frobenius_norm_under_aligned_updates ... ok
test walker::tests::test_build_node_tensors_hub_graph_bounded ... ok
test spatial::octree::tests::bench_save_open_roundtrip ... ok
test walker::tests::test_seq_cap_limits_candidates ... ok

test result: ok. 154 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.05s


nel/staging/gkh_evolve_1_5/wt/76cec84f)
    Finished `release` profile [optimized] target(s) in 3.60s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)


## Candidate e5cf69d7685d7b2e65aef68ba896ca0b58eee827 (memoria)
VERIFIED.
Command: cargo test --release --lib m2p9_arms_registry
Before tail (FAIL):

3
     |
3183 |             enable_step_grafting: false,
     |             ^^^^^^^^^^^^^^^^^^^^ `walker::RoutingPolicy` does not have this field
     |
     = note: available fields are: `dynamic_edge_budget`, `adaptive_ternary_threshold`, `deterministic`, `tensor_path_cap`, `projections` ... and 3 others

Some errors have detailed explanations: E0560, E0609.
For more information about an error, try `rustc --explain E0560`.
error: could not compile `memoria` (lib test) due to 4 previous errors

After tail (PASS):

running 1 test
test training::tests::m2p9_arms_registry ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 153 filtered out; finished in 0.00s


nel/staging/gkh_evolve_1_5/wt/e5cf69d7)
    Finished `release` profile [optimized] target(s) in 3.63s
     Running unittests src/lib.rs (/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/cargo_target/release/deps/memoria-3f0eb5136e9da40c)


## Candidate 0ea513a9847f872711c8d1921a53a69cd599f67f (grounded-kernel)
EXCLUDED: After-state check failed (expected PASS).
Verify command: uv run --with pytest pytest tests/test_auditor_pair.py::test_reviewer_callable_is_invoked_and_downgrades -x
Tail:
============================= test session starts ==============================
platform linux -- Python 3.13.13, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/0ea513a9
configfile: pyproject.toml
collected 0 items

============================ no tests ran in 0.02s =============================

ERROR: not found: /home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5/wt/0ea513a9/tests/test_auditor_pair.py::test_reviewer_callable_is_invoked_and_downgrades
(no match in any of [<Module test_auditor_pair.py>])



## Candidate e435b30594055c101039c449a2dad8e354be93cc (grounded-kernel)
EXCLUDED: Diff too large: 2642 lines

## Candidate 39e4d6ea18b7c1fe4b11854fc908c76df1f666c6 (grounded-kernel)
EXCLUDED: Diff too large: 408 lines
