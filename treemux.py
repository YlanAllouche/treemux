#!/usr/bin/env python3

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def env_flag(name: str) -> bool:
    value = os.environ.get(name)
    if value is None:
        return False
    return value.strip().lower() not in {"", "0", "false", "no", "off"}


DEBUG = env_flag("GBS_DEBUG")


def log_debug(msg: str) -> None:
    if not DEBUG:
        return
    try:
        with open("/tmp/git-branch-switcher.log", "a", encoding="utf-8") as file:
            file.write(msg.rstrip() + "\n")
    except Exception:
        pass


def run(
    cmd: List[str], cwd: Optional[str] = None, check: bool = False, capture: bool = True
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.setdefault("GIT_PAGER", "cat")
    env.setdefault("PAGER", "cat")
    if DEBUG:
        log_debug(
            f"RUN cwd={cwd or os.getcwd()} :: {' '.join(shlex.quote(x) for x in cmd)}"
        )
    return subprocess.run(
        cmd,
        cwd=cwd,
        check=check,
        text=True,
        env=env,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def which(exe: str) -> Optional[str]:
    from shutil import which as _which

    return _which(exe)


def silent_bool(cmd: List[str], cwd: Optional[str] = None) -> bool:
    try:
        cp = run(cmd, cwd=cwd, check=False)
        return cp.returncode == 0
    except Exception:
        return False


def strip(value: str) -> str:
    return value.strip() if value else ""


def async_tmux_message(msg: str) -> None:
    if which("tmux") and "TMUX" in os.environ:
        try:
            subprocess.Popen(
                ["tmux", "display-message", msg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass


def in_tmux() -> bool:
    return "TMUX" in os.environ


def current_script() -> str:
    return os.path.abspath(__file__)


def current_python() -> str:
    return sys.executable or "python3"


def quote(value: str) -> str:
    return shlex.quote(value)


def is_git_dir(cwd: str) -> bool:
    cp = run(["git", "rev-parse", "--git-dir"], cwd=cwd)
    return cp.returncode == 0


def is_bare_repo(cwd: str) -> bool:
    cp = run(["git", "rev-parse", "--is-bare-repository"], cwd=cwd)
    return strip(cp.stdout) == "true"


def git_toplevel(cwd: str) -> Optional[str]:
    cp = run(["git", "rev-parse", "--show-toplevel"], cwd=cwd)
    if cp.returncode == 0:
        return strip(cp.stdout)
    return None


def is_linked_worktree(cwd: str) -> Tuple[bool, Optional[str]]:
    git_dir_path = Path(cwd) / ".git"
    if git_dir_path.is_file():
        try:
            content = git_dir_path.read_text(encoding="utf-8")
            match = re.search(r"gitdir:\s*(.+)", content)
            if match:
                git_dir = match.group(1).strip()
                if "/worktrees/" in git_dir:
                    bare_path = git_dir.split("/worktrees/")[0]
                    return True, bare_path
        except Exception:
            pass
    return False, None


def worktrees_root_from_bare(bare_repo_path: str) -> str:
    return os.path.join(bare_repo_path, "workspaces")


def list_branches_all(repo_path: str) -> Tuple[List[str], List[str]]:
    locals_cp = run(
        ["git", "for-each-ref", "--format=%(refname:short)", "refs/heads"],
        cwd=repo_path,
    )
    local_branches = [strip(line) for line in locals_cp.stdout.splitlines() if strip(line)]
    remotes_cp = run(
        ["git", "for-each-ref", "--format=%(refname:short)", "refs/remotes"],
        cwd=repo_path,
    )
    remote_refs = [strip(line) for line in remotes_cp.stdout.splitlines() if strip(line)]
    remote_branches = []
    for ref in remote_refs:
        if ref.endswith("/HEAD"):
            continue
        parts = ref.split("/", 1)
        if len(parts) == 2:
            remote_branches.append(parts[1])
    return local_branches, sorted(set(remote_branches))


def branch_exists_local(repo_path: str, branch: str) -> bool:
    return silent_bool(
        ["git", "show-ref", "--verify", f"refs/heads/{branch}"], cwd=repo_path
    )


def branch_exists_remote(repo_path: str, branch: str, remote: str = "origin") -> bool:
    return silent_bool(
        ["git", "show-ref", "--verify", f"refs/remotes/{remote}/{branch}"],
        cwd=repo_path,
    )


def current_branch(repo_path: str) -> Optional[str]:
    cp = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_path)
    branch = strip(cp.stdout)
    return branch if cp.returncode == 0 and branch and branch != "HEAD" else None


def get_default_branch(repo_path: str) -> Optional[str]:
    env_base = os.environ.get("GBS_BASE") or os.environ.get("GBS_BASE_BRANCH")
    if env_base:
        return strip(env_base)

    cp = run(
        ["git", "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"],
        cwd=repo_path,
    )
    if cp.returncode == 0:
        head = strip(cp.stdout)
        if head.startswith("origin/"):
            return head.split("/", 1)[1]

    cp = run(["git", "remote", "show", "origin"], cwd=repo_path)
    if cp.returncode == 0:
        for line in cp.stdout.splitlines():
            line = line.strip()
            if line.lower().startswith("head branch:"):
                name = strip(line.split(":", 1)[1])
                if name:
                    return name

    cp = run(["git", "config", "--get", "init.defaultBranch"], cwd=repo_path)
    if cp.returncode == 0:
        configured = strip(cp.stdout)
        if configured:
            return configured

    for candidate in ("main", "master"):
        if branch_exists_local(repo_path, candidate):
            return candidate

    for candidate in ("main", "master"):
        if branch_exists_remote(repo_path, candidate):
            return candidate

    return current_branch(repo_path)


def list_tmux_windows() -> List[Tuple[str, str]]:
    if not which("tmux") or not in_tmux():
        return []
    cp = run(["tmux", "list-windows", "-F", "#{window_name}:#{pane_current_path}"])
    if cp.returncode != 0:
        return []
    windows: List[Tuple[str, str]] = []
    for line in cp.stdout.splitlines():
        if ":" in line:
            name, path = line.split(":", 1)
            windows.append((strip(name), strip(path)))
    return windows


def tmux_select_window_by_name(name: str) -> bool:
    if not which("tmux") or not in_tmux():
        return False
    cp = run(["tmux", "select-window", "-t", name])
    return cp.returncode == 0


def tmux_new_window(path: str, name: str) -> bool:
    if not which("tmux") or not in_tmux():
        return False
    cp = run(["tmux", "new-window", "-c", path, "-n", name])
    if cp.returncode == 0:
        run(["tmux", "set-window-option", "-t", f":{name}", "@worktree_path", path])
        return True
    return False


def get_current_tmux_window() -> Optional[str]:
    if not which("tmux") or not in_tmux():
        return None
    cp = run(["tmux", "display-message", "-p", "#{window_name}"])
    return strip(cp.stdout) if cp.returncode == 0 else None


def tmux_window_has_worktree_property(window_name: str) -> bool:
    if not which("tmux") or not in_tmux():
        return False
    cp = run(["tmux", "show-window-options", "-t", window_name, "@worktree_path"])
    has_property = cp.returncode == 0 and strip(cp.stdout) != ""
    log_debug(
        f"tmux_window_has_worktree_property({window_name}): rc={cp.returncode} stdout={strip(cp.stdout)} => {has_property}"
    )
    return has_property


def tmux_close_window(window_name: str) -> bool:
    if not which("tmux") or not in_tmux():
        return False
    cp = run(["tmux", "kill-window", "-t", window_name])
    return cp.returncode == 0


def tmux_send_keys(window_name: str, *keys: str) -> bool:
    if not which("tmux") or not in_tmux():
        return False
    cp = run(["tmux", "send-keys", "-t", window_name, *keys], capture=False)
    return cp.returncode == 0


def open_editor_in_window(window_name: str) -> bool:
    editor = os.environ.get("EDITOR", "vim")
    if not editor:
        return False
    log_debug(f"Opening {editor} in window {window_name}")
    return tmux_send_keys(window_name, editor, "Enter")


def collect_bare_status(bare_repo: str) -> Tuple[List[str], Dict[str, Dict[str, object]]]:
    worktrees_root = worktrees_root_from_bare(bare_repo)
    os.makedirs(worktrees_root, exist_ok=True)

    local_branches, remote_branches = list_branches_all(bare_repo)
    all_branches = sorted(set(local_branches).union(set(remote_branches)))
    windows = list_tmux_windows()

    def worktree_path_for(branch: str) -> str:
        return os.path.join(worktrees_root, branch)

    status: Dict[str, Dict[str, object]] = {}
    for branch in all_branches:
        worktree_path = worktree_path_for(branch)
        has_worktree = os.path.isdir(worktree_path)
        window_names: List[str] = []
        if has_worktree:
            for window_name, window_path in windows:
                try:
                    resolved_window_path = os.path.abspath(window_path)
                    resolved_worktree_path = os.path.abspath(worktree_path)
                    if resolved_window_path == resolved_worktree_path or resolved_window_path.startswith(
                        resolved_worktree_path + os.sep
                    ):
                        window_names.append(window_name)
                except Exception:
                    pass
        status[branch] = {
            "branch": branch,
            "has_worktree": has_worktree,
            "worktree_path": worktree_path,
            "has_window": bool(window_names),
            "window_names": window_names,
            "is_local": branch in local_branches,
            "is_remote": branch in remote_branches,
        }

    with_window = sorted(
        [branch for branch in all_branches if bool(status[branch]["has_window"])]
    )
    with_worktree = sorted(
        [
            branch
            for branch in all_branches
            if bool(status[branch]["has_worktree"]) and not bool(status[branch]["has_window"])
        ]
    )
    regular = sorted(
        [branch for branch in all_branches if not bool(status[branch]["has_worktree"])]
    )

    display_lines = [f"➡️ {branch}" for branch in with_window]
    display_lines.extend(f"⭐ {branch}" for branch in with_worktree)
    display_lines.extend(f"  {branch}" for branch in regular)
    return display_lines, status


def collect_regular_status(repo_path: str) -> Tuple[List[str], Dict[str, Dict[str, object]]]:
    local_branches, remote_branches = list_branches_all(repo_path)
    all_branches = sorted(set(local_branches).union(set(remote_branches)))
    current = current_branch(repo_path)

    status: Dict[str, Dict[str, object]] = {}
    for branch in all_branches:
        status[branch] = {
            "branch": branch,
            "is_local": branch in local_branches,
            "is_remote": branch in remote_branches,
            "is_current": branch == current,
        }

    display_lines: List[str] = []
    if current and current in all_branches:
        display_lines.append(f"• {current}")
        all_branches = [branch for branch in all_branches if branch != current]
    display_lines.extend(f"  {branch}" for branch in all_branches)
    return display_lines, status


def sgr(*codes: int) -> str:
    return "\033[" + ";".join(str(code) for code in codes) + "m"


def header(title: str, bg: int) -> str:
    return f"{sgr(1, 97, bg)} {title} {sgr(0)}"


def branch_ref_for_preview(repo: str, branch: str) -> Optional[str]:
    if branch_exists_local(repo, branch):
        return branch
    if branch_exists_remote(repo, branch):
        return f"origin/{branch}"
    return None


def base_ref_for_preview(repo: str) -> Optional[str]:
    base = get_default_branch(repo)
    if not base:
        return None
    if branch_exists_local(repo, base):
        return base
    if branch_exists_remote(repo, base):
        return f"origin/{base}"
    return base


def git_output(args: List[str], repo: str) -> str:
    cp = run(["git", *args], cwd=repo)
    return cp.stdout if cp.returncode == 0 else ""


def preview_section_last_activity(repo: str, base_ref: str, branch_ref: str) -> str:
    count_output = git_output(["rev-list", "--count", f"{base_ref}..{branch_ref}"], repo)
    try:
        count = int(strip(count_output)) if count_output else 0
    except ValueError:
        count = 0
    if count <= 1:
        return ""
    lines = [header("🌟 LAST ACTIVITY", 44)]
    limit = 5 if count > 5 else max(0, count - 1)
    if limit > 0:
        log_output = git_output(
            [
                "log",
                f"-{limit}",
                "--format=• %C(bold cyan)%an%C(reset) %C(italic yellow)📅 %ad%C(reset) %C(bold green)💬 %s%C(reset)",
                "--date=short",
                f"{base_ref}..{branch_ref}",
            ],
            repo,
        )
        if strip(log_output):
            lines.append(strip(log_output))
    lines.append("")
    return "\n".join(lines)


def preview_section_creation(repo: str, base_ref: str, branch_ref: str) -> str:
    lines = [header("✨ CREATION", 45)]
    revlist = git_output(["rev-list", "--reverse", f"{base_ref}..{branch_ref}"], repo)
    first_sha = strip(revlist.splitlines()[0]) if revlist else ""
    if first_sha:
        show_output = git_output(
            [
                "show",
                "--format=• %C(bold cyan)%an%C(reset) %C(italic yellow)📅 %ad%C(reset) %C(bold green)💬 %s%C(reset)",
                "--date=short",
                "--no-patch",
                first_sha,
            ],
            repo,
        )
        if strip(show_output):
            lines.append(strip(show_output))
        else:
            lines.append("• —")
    else:
        lines.append("• No unique commits vs base")
    return "\n".join(lines)


def preview_section_last_merge(repo: str, branch_name: str) -> str:
    lines = [header("🔀 LAST MERGE", 46)]
    merge_info = strip(
        git_output(
            [
                "log",
                "--merges",
                f"--grep={branch_name}",
                "--format=• %C(bold cyan)%an%C(reset) %C(italic yellow)📅 %ad%C(reset) %C(bold green)💬 %s%C(reset)",
                "--date=short",
                "-1",
            ],
            repo,
        )
    )
    lines.append(merge_info or "• No merge found for this branch")
    return "\n".join(lines)


def preview_print(repo: str, mode: str, selected_line: str) -> None:
    try:
        os.chdir(repo)
    except Exception as exc:
        log_debug(f"chdir({repo}) failed: {exc}")

    branch = re.sub(r"^(?:➡️ |⭐ |• |  )", "", selected_line.strip())
    base_name = get_default_branch(repo)
    base_ref = base_ref_for_preview(repo)
    branch_ref = branch_ref_for_preview(repo, branch)
    log_debug(
        f"PREVIEW mode={mode} repo={repo} branch='{branch}' base_name={base_name} base_ref={base_ref} branch_ref={branch_ref}"
    )

    output = [f"{sgr(2)}Base branch detected: {base_name or '—'}{sgr(0)}", ""]
    if not branch_ref or not base_ref:
        output.append(header("ℹ️ PREVIEW", 44))
        output.append(f"• Branch: {branch}")
        if not base_ref:
            output.append(
                "• Base branch not found (no origin/HEAD, init.defaultBranch, main or master)"
            )
        if not branch_ref:
            output.append("• Branch ref not found (neither local nor remote)")
        print("\n".join(output))
        return

    last_activity = preview_section_last_activity(repo, base_ref, branch_ref)
    if last_activity:
        output.append(last_activity)
    output.append(preview_section_creation(repo, base_ref, branch_ref))
    output.append("")
    output.append(preview_section_last_merge(repo, branch))

    ahead_behind = git_output(
        ["rev-list", "--left-right", "--count", f"{base_ref}...{branch_ref}"], repo
    )
    if ahead_behind:
        parts = [part for part in strip(ahead_behind).split() if part.isdigit()]
        if len(parts) == 2:
            behind, ahead = parts[0], parts[1]
            output.append("")
            output.append(
                f"{sgr(2)}Summary: {branch_ref} is {ahead} ahead / {behind} behind {base_ref}{sgr(0)}"
            )

    print("\n".join(output))


def build_preview_cmd(mode: str, repo: str) -> str:
    python = quote(current_python())
    script = quote(current_script())
    repo_quoted = quote(repo)
    inner = (
        f'{python} {script} --preview --mode {mode} --repo {repo_quoted} --selected "$1"'
    )
    preview_cmd = f"bash -lc {quote(inner)} -- {{}}"
    log_debug(f"FZF PREVIEW CMD: {preview_cmd}")
    return preview_cmd


def fzf_select(
    lines: List[str], preview_cmd: Optional[str], prompt: str = "[Switch]: "
) -> Optional[Tuple[str, Optional[str]]]:
    if not which("fzf"):
        async_tmux_message("fzf not found")
        return None
    fzf_cmd = [
        "fzf",
        "--height=100%",
        "--border",
        f"--prompt={prompt}",
        "--bind=tab:print-query",
        "--print-query",
        "--exit-0",
    ]
    if preview_cmd:
        fzf_cmd.extend(["--preview", preview_cmd, "--preview-window=right,60%,wrap"])

    log_debug("FZF CMD: " + " ".join(shlex.quote(item) for item in fzf_cmd))
    try:
        process = subprocess.Popen(
            fzf_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if DEBUG else subprocess.DEVNULL,
            text=True,
        )
        assert process.stdin is not None and process.stdout is not None
        for line in lines:
            process.stdin.write(line + "\n")
        process.stdin.close()
        output = process.stdout.read()
        error_output = process.stderr.read() if DEBUG else ""
        return_code = process.wait()
        if DEBUG:
            log_debug(
                f"FZF rc={return_code} stdout-lines={len(output.splitlines()) if output else 0} stderr:\n{error_output}"
            )
        if return_code != 0 or not output:
            return None
        parts = output.splitlines()
        if not parts:
            return None
        query = parts[0]
        selection = parts[1] if len(parts) > 1 else None
        return query, selection
    except Exception as exc:
        log_debug(f"FZF exception: {exc}")
        return None


def line_to_branch(line: str) -> str:
    for prefix in ("➡️ ", "⭐ ", "• ", "  "):
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    return line.strip()


def delete_local_branch(repo_path: str, branch: str) -> bool:
    if not branch.strip():
        return False
    current = current_branch(repo_path)
    if branch == current:
        async_tmux_message(f"Cannot delete current branch: {branch}")
        return False
    cp = run(["git", "branch", "-D", branch], cwd=repo_path)
    if cp.returncode == 0:
        async_tmux_message(f"Deleted: {branch}")
        return True
    async_tmux_message(f"Failed to delete: {branch}")
    return False


def delete_worktree_only(bare_repo: str, branch: str) -> bool:
    if not branch.strip():
        return False
    worktrees_root = worktrees_root_from_bare(bare_repo)
    worktree_path = os.path.join(worktrees_root, branch)
    if os.path.isdir(worktree_path):
        cp = run(["git", "worktree", "remove", worktree_path], cwd=bare_repo)
        if cp.returncode != 0:
            async_tmux_message(f"Failed to remove worktree: {branch}")
            return False
    async_tmux_message(f"Removed worktree: {branch}")
    return True


def regular_checkout(repo_path: str, query: str, selection: Optional[str]) -> None:
    if selection is None:
        new_branch = query.strip()
        if not new_branch:
            return
        cp = run(["git", "checkout", "-b", new_branch], cwd=repo_path)
        if cp.returncode == 0:
            async_tmux_message(f"git: created and switched to {new_branch}")
        else:
            async_tmux_message(f"git: failed to create {new_branch}")
        return

    selected_branch = line_to_branch(selection)
    if branch_exists_local(repo_path, selected_branch):
        cp = run(["git", "checkout", selected_branch], cwd=repo_path)
        if cp.returncode == 0:
            async_tmux_message(f"git: switched to {selected_branch}")
        else:
            async_tmux_message(f"git: failed to checkout {selected_branch}")
        return

    if branch_exists_remote(repo_path, selected_branch):
        cp = run(["git", "checkout", "-t", f"origin/{selected_branch}"], cwd=repo_path)
        if cp.returncode != 0:
            cp = run(
                ["git", "checkout", "-b", selected_branch, f"origin/{selected_branch}"],
                cwd=repo_path,
            )
        if cp.returncode == 0:
            async_tmux_message(f"git: created tracking and switched to {selected_branch}")
        else:
            async_tmux_message(f"git: failed to checkout origin/{selected_branch}")
        return

    cp = run(["git", "checkout", "-b", selected_branch], cwd=repo_path)
    if cp.returncode == 0:
        async_tmux_message(f"git: created and switched to {selected_branch}")
    else:
        async_tmux_message(f"git: failed to create {selected_branch}")


def ensure_worktree_from_existing(bare_repo: str, worktree_path: str, branch: str) -> bool:
    attempts = [
        ["git", "-C", bare_repo, "worktree", "add", worktree_path, branch],
        ["git", "-C", bare_repo, "worktree", "add", worktree_path, f"origin/{branch}"],
        [
            "git",
            "-C",
            bare_repo,
            "worktree",
            "add",
            worktree_path,
            f"refs/remotes/origin/{branch}",
        ],
    ]
    for cmd in attempts:
        cp = run(cmd)
        if cp.returncode == 0:
            return True
    return False


def ensure_worktree_new_branch(bare_repo: str, worktree_path: str, branch: str) -> bool:
    cp = run(["git", "-C", bare_repo, "worktree", "add", worktree_path, "-b", branch])
    return cp.returncode == 0


def bare_checkout_or_create(
    bare_repo: str, query: str, selection: Optional[str]
) -> Tuple[bool, Optional[str]]:
    worktrees_root = worktrees_root_from_bare(bare_repo)
    os.makedirs(worktrees_root, exist_ok=True)
    windows = list_tmux_windows()

    def worktree_path_for(branch: str) -> str:
        return os.path.join(worktrees_root, branch)

    if selection is None:
        new_branch = query.strip()
        if not new_branch:
            return False, None
        worktree_path = worktree_path_for(new_branch)
        os.makedirs(os.path.dirname(worktree_path), exist_ok=True)
        if not ensure_worktree_new_branch(bare_repo, worktree_path, new_branch):
            async_tmux_message(f"git: failed to create new worktree for {new_branch}")
            return False, None
        if not tmux_new_window(worktree_path, new_branch):
            async_tmux_message(f"worktree created: {worktree_path}")
            return False, None
        tmux_select_window_by_name(new_branch)
        return True, new_branch

    selected_branch = line_to_branch(selection)
    worktree_path = worktree_path_for(selected_branch)
    if os.path.isdir(worktree_path):
        for window_name, window_path in windows:
            try:
                resolved_window_path = os.path.abspath(window_path)
                resolved_worktree_path = os.path.abspath(worktree_path)
                if resolved_window_path == resolved_worktree_path or resolved_window_path.startswith(
                    resolved_worktree_path + os.sep
                ):
                    if tmux_select_window_by_name(window_name):
                        return False, None
            except Exception:
                pass
        if not tmux_new_window(worktree_path, selected_branch):
            async_tmux_message(f"worktree exists: {worktree_path}")
            return False, None
        tmux_select_window_by_name(selected_branch)
        return True, selected_branch

    os.makedirs(os.path.dirname(worktree_path), exist_ok=True)
    if not ensure_worktree_from_existing(bare_repo, worktree_path, selected_branch):
        async_tmux_message(f"git: failed to add worktree for {selected_branch}")
        return False, None
    if not tmux_new_window(worktree_path, selected_branch):
        async_tmux_message(f"worktree created: {worktree_path}")
        return False, None
    tmux_select_window_by_name(selected_branch)
    return True, selected_branch


def run_regular_mode(repo_path: str, delete_only: bool = False) -> None:
    display_lines, _ = collect_regular_status(repo_path)
    preview_cmd = build_preview_cmd("regular", repo_path)
    prompt = "[Delete Branch]: " if delete_only else "[Branch]: "
    result = fzf_select(display_lines, preview_cmd=preview_cmd, prompt=prompt)
    if not result:
        return
    query, selection = result
    if query is None:
        return
    if delete_only:
        if selection:
            delete_local_branch(repo_path, line_to_branch(selection))
        return
    regular_checkout(repo_path, query, selection)


def run_bare_mode(bare_repo: str, delete_only: bool = False) -> None:
    initial_window = get_current_tmux_window()
    display_lines, _ = collect_bare_status(bare_repo)
    preview_cmd = build_preview_cmd("bare", bare_repo)
    prompt = "[Delete Worktree]: " if delete_only else "[Worktree]: "
    result = fzf_select(display_lines, preview_cmd=preview_cmd, prompt=prompt)
    if not result:
        return
    query, selection = result
    if query is None:
        return

    switched_window = False
    new_window_name = None
    if delete_only:
        if selection:
            delete_worktree_only(bare_repo, line_to_branch(selection))
    else:
        switched_window, new_window_name = bare_checkout_or_create(
            bare_repo, query, selection
        )

    if switched_window and new_window_name:
        log_debug(f"Opening editor in new window: {new_window_name}")
        open_editor_in_window(new_window_name)

    if (
        switched_window
        and initial_window
        and not tmux_window_has_worktree_property(initial_window)
    ):
        log_debug(f"Closing initial window: {initial_window}")
        tmux_close_window(initial_window)


def main() -> None:
    delete_only = "--delete" in sys.argv or env_flag("GBS_DELETE")

    if "--preview" in sys.argv:
        mode = None
        repo = None
        selected = None
        for index, arg in enumerate(sys.argv):
            if arg == "--mode" and index + 1 < len(sys.argv):
                mode = sys.argv[index + 1]
            elif arg == "--repo" and index + 1 < len(sys.argv):
                repo = sys.argv[index + 1]
            elif arg == "--selected" and index + 1 < len(sys.argv):
                selected = sys.argv[index + 1]
        log_debug(f"ARGS: {' '.join(map(shlex.quote, sys.argv))}")
        if not (mode and repo and selected is not None):
            print(header("ℹ️ PREVIEW", 44))
            print("• Missing preview args")
            return
        try:
            preview_print(repo, mode, selected)
        except Exception as exc:
            log_debug(f"PREVIEW EXC: {exc}")
            print(header("⚠️ PREVIEW ERROR", 41))
            print(f"• {exc}")
        return

    cwd = os.getcwd()
    if not is_git_dir(cwd):
        async_tmux_message("Not a git repository")
        return

    if is_bare_repo(cwd):
        run_bare_mode(cwd, delete_only=delete_only)
        return

    is_worktree, bare_path = is_linked_worktree(cwd)
    if is_worktree and bare_path:
        run_bare_mode(bare_path, delete_only=delete_only)
        return

    run_regular_mode(git_toplevel(cwd) or cwd, delete_only=delete_only)


if __name__ == "__main__":
    if which("git") is None:
        print("git not found in PATH", file=sys.stderr)
        sys.exit(1)
    main()
