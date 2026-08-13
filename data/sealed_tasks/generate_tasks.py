import os
import subprocess
import json
import re
import datetime
import hashlib

STAGING_DIR = "/home/feanor/Projects/grounded-kernel/staging/gkh_evolve_1_5"
MEMORIA_DIR = "/home/feanor/Projects/memoria"
GK_DIR = "/home/feanor/Projects/grounded-kernel"

def run_cmd(cmd, cwd=None, env=None):
    res = subprocess.run(cmd, shell=True, cwd=cwd, env=env, text=True, capture_output=True)
    return res.stdout, res.stderr, res.returncode

def get_candidates():
    q_memoria = "git -C /home/feanor/Projects/memoria log --format='%H%x09%ad%x09%s' --date=short --no-merges --grep='fix' --grep='bug' --grep='feat' -E -- src/ tests/"
    q_gk = "git -C /home/feanor/Projects/grounded-kernel log --format='%H%x09%ad%x09%s' --date=short --no-merges --grep='fix' --grep='bug' --grep='feat' -E -- src/ tests/ rust/"

    out_m, _, _ = run_cmd(q_memoria)
    out_gk, _, _ = run_cmd(q_gk)

    candidates = []
    for line in out_m.strip().split('\n'):
        if line:
            parts = line.split('\t')
            candidates.append({'repo': 'memoria', 'hash': parts[0], 'date': parts[1], 'subject': parts[2], 'dir': MEMORIA_DIR})
    for line in out_gk.strip().split('\n'):
        if line:
            parts = line.split('\t')
            candidates.append({'repo': 'grounded-kernel', 'hash': parts[0], 'date': parts[1], 'subject': parts[2], 'dir': GK_DIR})

    candidates.sort(key=lambda x: x['date'])
    return candidates, q_memoria, q_gk

def split_commit_patch(repo_dir, commit_hash):
    out, _, _ = run_cmd(f"git show {commit_hash}", cwd=repo_dir)
    
    test_patch = ""
    prod_patch = ""
    
    file_blocks = []
    matches = list(re.finditer(r'^diff --git .*?\n', out, flags=re.M))
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i+1].start() if i+1 < len(matches) else len(out)
        file_blocks.append(out[start:end])
        
    for block in file_blocks:
        header_match = re.search(r'\+\+\+ b/(.*)', block)
        if not header_match:
            header_match = re.search(r'--- a/(.*)', block)
        if not header_match:
            continue
        
        path = header_match.group(1)
        if 'tests/' in path or 'test_' in os.path.basename(path):
            test_patch += block
            continue
            
        hunk_matches = list(re.finditer(r'^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@', block, flags=re.M))
        if not hunk_matches:
            prod_patch += block
            continue
            
        header = block[:hunk_matches[0].start()]
        
        t_hunks = ""
        p_hunks = ""
        
        for i, m in enumerate(hunk_matches):
            start = m.start()
            end = hunk_matches[i+1].start() if i+1 < len(hunk_matches) else len(block)
            hunk = block[start:end]
            
            is_test = False
            added_removed = '\n'.join(line for line in hunk.split('\n') if line.startswith('+') or line.startswith('-'))
            first_line = hunk.split('\n')[0]
            if 'mod tests' in first_line or 'fn test_' in first_line or 'def test_' in first_line or '#[test]' in first_line:
                is_test = True
            elif 'fn test_' in added_removed or 'def test_' in added_removed or '#[test]' in added_removed or '#[cfg(test)]' in added_removed:
                is_test = True
                
            if is_test:
                t_hunks += hunk
            else:
                p_hunks += hunk
                
        if t_hunks:
            test_patch += header + t_hunks
        if p_hunks:
            prod_patch += header + p_hunks
            
    return test_patch, prod_patch

def check_candidate(c):
    repo_dir = c['dir']
    h = c['hash']
    
    out, _, _ = run_cmd(f"git rev-parse {h}^1", cwd=repo_dir)
    parent = out.strip()
    if not parent:
        return False, "No parent commit"
    c['base_commit'] = parent
    
    t_patch_out, p_patch_out = split_commit_patch(repo_dir, h)
    
    if not t_patch_out:
        return False, "No test files/hunks modified"
    if not p_patch_out:
        return False, "No production files/hunks modified"

    prod_added = len(re.findall(r'^\+[^+]', p_patch_out, re.M))
    prod_deleted = len(re.findall(r'^-[^-]', p_patch_out, re.M))
    lines_changed = prod_added + prod_deleted
    
    if lines_changed > 400:
        return False, f"Diff too large: {lines_changed} lines"

    c['lines_changed'] = lines_changed

    # Determine verify command
    if c['repo'] == 'memoria' or (c['repo'] == 'grounded-kernel' and '.rs' in t_patch_out):
        m = re.search(r'fn (test_[a-zA-Z0-9_]+)', t_patch_out)
        if m:
            c['verify_command'] = f"cargo test --release --lib {m.group(1)}"
        else:
            c['verify_command'] = f"cargo test --release --lib"
    else:
        m = re.search(r'\+\+\+ b/(.*\.py)', t_patch_out)
        if m:
            py_test_file = m.group(1)
            fn_m = re.search(r'\+ *def (test_[a-zA-Z0-9_]+)', t_patch_out)
            if fn_m:
                c['verify_command'] = f"uv run --with pytest pytest {py_test_file}::{fn_m.group(1)} -x"
            else:
                c['verify_command'] = f"uv run --with pytest pytest {py_test_file} -x"
        else:
            c['verify_command'] = "uv run --with pytest pytest -x"

    c['test_patch_content'] = t_patch_out
    c['prod_patch_content'] = p_patch_out
    return True, "Eligible"

def main():
    os.makedirs(f"{STAGING_DIR}/test_patches", exist_ok=True)
    os.makedirs(f"{STAGING_DIR}/prod_patches", exist_ok=True)
    os.makedirs(f"{STAGING_DIR}/wt", exist_ok=True)
    candidates, q_memoria, q_gk = get_candidates()
    
    with open(f"{STAGING_DIR}/candidates.jsonl", "w") as f:
        for c in candidates:
            f.write(json.dumps(c) + "\n")
            
    verified_tasks = []
    log_lines = []
    
    run_env = os.environ.copy()
    run_env['CARGO_TARGET_DIR'] = f"{STAGING_DIR}/cargo_target"

    for i, c in enumerate(candidates):
        if len(verified_tasks) >= 20:
            break
            
        print(f"Checking candidate {i}/{len(candidates)}: {c['hash']} ({c['repo']})", flush=True)
        eligible, reason = check_candidate(c)
        if not eligible:
            print(f"  -> EXCLUDED: {reason}", flush=True)
            log_lines.append(f"## Candidate {c['hash']} ({c['repo']})\nEXCLUDED: {reason}\n")
            continue
            
        wt_dir = f"{STAGING_DIR}/wt/{c['hash'][:8]}"
        # Make sure it's removed first
        run_cmd(f"git worktree remove --force {wt_dir}", cwd=c['dir'])
        add_out, add_err, add_ret = run_cmd(f"git worktree add --detach {wt_dir} {c['base_commit']}", cwd=c['dir'])
        if add_ret != 0:
            log_lines.append(f"## Candidate {c['hash']} ({c['repo']})\nEXCLUDED: Failed to create worktree. err: {add_err}\n")
            continue
        
        patch_path = f"{STAGING_DIR}/test_patches/{c['hash'][:8]}.patch"
        with open(patch_path, "w") as f:
            f.write(c['test_patch_content'])
            
        apply_out, apply_err, ret = run_cmd(f"git apply {patch_path}", cwd=wt_dir)
        if ret != 0:
            log_lines.append(f"## Candidate {c['hash']} ({c['repo']})\nEXCLUDED: Failed to apply test patch. err: {apply_err}\n")
            run_cmd(f"git worktree remove --force {wt_dir}", cwd=c['dir'])
            continue
            
        print(f"  -> Testing BEFORE patch...", flush=True)
        b_out, b_err, b_ret = run_cmd(c['verify_command'], cwd=wt_dir, env=run_env)
        if b_ret == 0:
            print(f"  -> EXCLUDED: Before-state check passed (expected FAIL)", flush=True)
            log_lines.append(f"## Candidate {c['hash']} ({c['repo']})\nEXCLUDED: Before-state check passed (expected FAIL).\nVerify command: {c['verify_command']}\nTail:\n{b_out[-500:]}\n")
            run_cmd(f"git worktree remove --force {wt_dir}", cwd=c['dir'])
            continue
            
        p_patch_path = f"{STAGING_DIR}/prod_patches/{c['hash'][:8]}.patch"
        with open(p_patch_path, "w") as f:
            f.write(c['prod_patch_content'])
            
        apply_out, apply_err, ret = run_cmd(f"git apply {p_patch_path}", cwd=wt_dir)
        if ret != 0:
            print(f"  -> EXCLUDED: Failed to apply prod patch", flush=True)
            log_lines.append(f"## Candidate {c['hash']} ({c['repo']})\nEXCLUDED: Failed to apply prod patch. err: {apply_err}\n")
            run_cmd(f"git worktree remove --force {wt_dir}", cwd=c['dir'])
            continue
            
        print(f"  -> Testing AFTER patch...", flush=True)
        a_out, a_err, a_ret = run_cmd(c['verify_command'], cwd=wt_dir, env=run_env)
        if a_ret != 0:
            print(f"  -> EXCLUDED: After-state check failed (expected PASS)", flush=True)
            log_lines.append(f"## Candidate {c['hash']} ({c['repo']})\nEXCLUDED: After-state check failed (expected PASS).\nVerify command: {c['verify_command']}\nTail:\n{a_out[-500:]}\n{a_err[-500:]}\n")
            run_cmd(f"git worktree remove --force {wt_dir}", cwd=c['dir'])
            continue
            
        print(f"  -> VERIFIED!", flush=True)
        log_lines.append(f"## Candidate {c['hash']} ({c['repo']})\nVERIFIED.\nCommand: {c['verify_command']}\nBefore tail (FAIL):\n{b_out[-500:]}\n{b_err[-500:]}\nAfter tail (PASS):\n{a_out[-500:]}\n{a_err[-250:]}\n")
        
        msg_out, _, _ = run_cmd(f"git log -1 --format=%B {c['hash']}", cwd=c['dir'])
        
        verified_tasks.append({
            'repo': c['repo'],
            'base_commit': c['base_commit'],
            'fix_commit': c['hash'],
            'task_statement': msg_out.strip(),
            'verify_command': c['verify_command'],
            'test_patch': f"test_patches/{c['hash'][:8]}.patch",
            'date': c['date']
        })
        
        run_cmd(f"git worktree remove --force {wt_dir}", cwd=c['dir'])

    with open(f"{STAGING_DIR}/verification_log.md", "w") as f:
        f.write("\n".join(log_lines))

    verified_tasks.sort(key=lambda x: (x['repo'], x['date'], x['fix_commit']))
    for i, t in enumerate(verified_tasks):
        t['task_id'] = f"task_{i:02d}_{t['fix_commit'][:8]}"
        if i % 5 < 2:
            t['split'] = 'held_out'
        else:
            t['split'] = 'evolution'
            
    tasks_json = {
        'selection_queries': {
            'memoria': q_memoria,
            'grounded_kernel': q_gk
        },
        'split_rule': 'assign to held_out every task whose 0-based index i satisfies i % 5 < 2',
        'task_statement_rule': 'commit subject + body verbatim',
        'tasks': verified_tasks
    }
    
    with open(f"{STAGING_DIR}/tasks.json", "w") as f:
        json.dump(tasks_json, f, indent=2)
        
    tasks_content = json.dumps(tasks_json, indent=2).encode('utf-8')
    seal_hash = hashlib.sha256(tasks_content).hexdigest()
    with open(f"{STAGING_DIR}/SEAL.txt", "w") as f:
        f.write(seal_hash + "  tasks.json\n")
        
if __name__ == "__main__":
    main()
