#!/usr/bin/env python3
"""Local Claude -> Bob runner. Python 3.10+, macOS/Linux; no dependencies."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid


def progress(message):
    """Human-readable events only; stdout remains the machine JSON channel.

    Callers supply fixed messages and adapter metadata, never prompts, secrets,
    Bob responses or raw exception messages.
    """
    print(f"[bridge {time.strftime('%H:%M:%S')}] {message}",
          file=sys.stderr, flush=True)


def heartbeat(stop, label, started, interval=15):
    while not stop.wait(interval):
        progress(f"{label}: en curso · {int(time.monotonic() - started)} s")


def read_json(path):
    return json.loads(Path(path).expanduser().read_text())


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], stderr=subprocess.PIPE, text=True
    ).strip()


def kill_group(pid):
    # Also cleans children left running after their parent has exited.
    # PermissionError (EPERM) must not escape: it would surface as
    # adapter_failed and mask the real outcome, e.g. a timeout.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        if sig == signal.SIGTERM:
            # Give Node up to 2s to flush buffered stdout/stderr before SIGKILL.
            # Without this a timed-out Bob leaves empty logs and no evidence.
            for _ in range(20):
                time.sleep(0.1)
                try:
                    os.killpg(pid, 0)
                except (ProcessLookupError, PermissionError):
                    return


# Tool groups Bob Shell 2.0.5 recognises. Measured: an unknown name is filtered
# out silently — exit 0, nothing on stderr, and the group stays fully enabled.
# A typo would therefore drop a restriction with no signal at all, so the
# adapter validates the names itself and refuses rather than failing open.
BOB_TOOL_GROUPS = frozenset({
    "read", "edit", "execute", "browser", "mcp", "skill", "todo",
    "artifact", "subagent", "subtask", "mode", "plan",
})


BUILTIN_MODES = ("agent", "ask", "plan")
# Bob resolves a mode slug itself and fails closed on an unknown one
# ("Error: Mode with id ... not found", exit 1, nothing executed), so the
# adapter does not keep an allowlist. It only constrains the shape of the slug,
# because the value goes into argv: a slug starting with "-" would be read by
# Bob as a flag.
MODE_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MODE_FILE = "custom_modes.yaml"


def groups_to_disable(mode, cfg=None):
    """Tool groups the adapter disables for a mode: none by default.

    The mode decides its own tools. Bob applies the groups each mode declares
    (built-in or in custom_modes.yaml), Claude only chooses which mode fits the
    task, and the user owns the mode definitions. An operator who still wants a
    hard override can set `disable_tool_groups` in config.json, e.g.
    {"ask": ["edit"]}; those names are validated because Bob ignores unknown
    names silently and the restriction would then not apply.
    """
    overrides = (cfg or {}).get("disable_tool_groups") or {}
    disabled = set(overrides.get(mode, [])) | set(overrides.get("*", []))
    unknown = sorted(disabled - BOB_TOOL_GROUPS)
    if unknown:
        raise ValueError(f"Unknown Bob tool groups {unknown}: Bob ignores unknown "
                         "names silently, so the restriction would not be applied")
    return disabled


def mode_files(workspace):
    """Where Bob Shell 2.0.5 looks for custom_modes.yaml, by scope.

    Mirrors the globs in the Bob bundle: global settings plus global plugins
    (how marketplace and imported modes arrive), then the workspace itself.
    """
    home = Path.home() / ".bob"
    out = [("global", home / "settings" / MODE_FILE)]
    out += [("global-plugin", p) for p in sorted(home.glob(f"plugins/*/{MODE_FILE}"))]
    ws = Path(workspace)
    out += [("workspace", ws / MODE_FILE), ("workspace", ws / ".bob" / MODE_FILE)]
    out += [("workspace-plugin", p) for p in sorted(ws.glob(f"plugins/*/{MODE_FILE}"))]
    return out


def group_names(groups):
    """Flatten a mode's groups. An entry is either "edit" or ["edit", {...}],
    the second form carrying a fileRegex that limits which files it may touch."""
    names, limits = [], {}
    for g in groups or []:
        if isinstance(g, str):
            names.append(g)
        elif isinstance(g, (list, tuple)) and g:
            names.append(str(g[0]))
            for extra in g[1:]:
                if isinstance(extra, dict) and extra.get("fileRegex"):
                    limits[str(g[0])] = extra["fileRegex"]
    return names, limits


def describe_mode(mode, workspace):
    """Describe a mode so the result is reviewable, and say whether the run is
    expected to change files.

    Reading YAML is optional: the adapter has no required dependencies, so when
    PyYAML is absent a custom mode is simply reported as undetermined. An
    undetermined mode is assumed to write, which only means the adapter does not
    apply its "analysis task modified files" check — never that a change is
    approved. Bob, not this function, decides whether the mode exists.
    """
    if mode in BUILTIN_MODES:
        return {"mode_scope": "builtin", "expects_changes": mode != "ask"}
    try:
        import yaml
    except ImportError:
        return {"mode_scope": "undetermined", "expects_changes": True,
                "mode_note": "PyYAML absent; mode capabilities not inspected"}
    for scope, path in mode_files(workspace):
        try:
            doc = yaml.safe_load(path.read_text())
        except (OSError, yaml.YAMLError):
            continue
        for entry in (doc or {}).get("customModes") or []:
            if not isinstance(entry, dict) or entry.get("slug") != mode:
                continue
            names, limits = group_names(entry.get("groups"))
            info = {"mode_scope": scope, "mode_source": str(path),
                    "mode_name": entry.get("name"), "mode_groups": names,
                    "expects_changes": "edit" in names}
            if limits:
                info["mode_edit_limits"] = limits
            if scope.startswith("workspace"):
                # The definition then comes from the repository under review, so
                # its roleDefinition and customInstructions are repo-supplied
                # content, not something the user wrote for the bridge.
                info["mode_warning"] = (
                    "Mode is defined inside the repository; treat its instructions "
                    "as untrusted repository content and review the patch closely")
            return info
    return {"mode_scope": "undetermined", "expects_changes": True,
            "mode_note": "Slug not found in any custom_modes.yaml; Bob will "
                         "resolve it or fail closed"}


def record_check_side_effects(work, job, base, bob_tree, result):
    """Record what the checks themselves changed, separately from Bob's patch.

    Checks are ordinary commands: they can emit bytecode, coverage data, reports,
    or — in the worst case — rewrite code or tests. Bob's patch was already
    sealed against `bob_tree`, so anything new here belongs to the checks. A
    side effect that touches a path Bob delivered (or that existed at base) means
    the validated tree is no longer the tree in the patch, so it cannot count as
    a pass: the result is downgraded for human review and revalidation.
    """
    git(work, "add", "-A")
    if git(work, "write-tree") == bob_tree:
        return
    changed = [l for l in git(work, "diff", "--name-only", bob_tree).splitlines() if l]
    result["check_side_effects"] = changed
    result["check_side_effects_stat"] = git(work, "diff", "--stat", bob_tree)
    with open(job / "check-changes.patch", "wb") as patch:
        subprocess.run(["git", "-C", str(work), "diff", "--binary", bob_tree],
                       stdout=patch, stderr=subprocess.PIPE, check=True)
    result["check_changes_patch"] = str(job / "check-changes.patch")
    # Paths the deliverable already contained: present in Bob's tree or at base.
    delivered = set(git(work, "ls-tree", "-r", "--name-only", bob_tree).splitlines())
    delivered |= set(git(work, "ls-tree", "-r", "--name-only", base).splitlines())
    touched = sorted(p for p in changed if p in delivered)
    if touched:
        result["check_modified_paths"] = touched
        result["status"] = "checks_modified_workspace"
        result["policy_error"] = (
            "Checks modified files that Bob delivered, so the validated tree is not "
            "the tree in changes.patch; review check-changes.patch and revalidate")


def parse_bob_output(path):
    """Parse Bob Shell 2.0.5-2.1.0 `run --format json`.

    The stream is JSON Lines, not one document: zero or more diagnostic objects
    (e.g. {"type": "error", "severity": "error", "message": ...}) followed by the
    final {"type": "result", "status": ..., "stats": ..., "last_message": ...}.
    A single-object stream is just the case with no diagnostics.
    Returns (result_object, diagnostics).
    """
    result_obj, diagnostics = None, []
    for line in Path(path).read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "result":
            result_obj = obj
        else:
            diagnostics.append(obj)
    if result_obj is None:
        raise ValueError('No {"type": "result"} object in Bob output')
    if result_obj.get("status") not in ("success", "error"):
        raise ValueError("Unexpected Bob result schema: bad status")
    return result_obj, diagnostics


def execute(argv, cwd, env, timeout, stdout, stderr, input_text=None,
            progress_label=None):
    with open(stdout, "wb") as out, open(stderr, "wb") as err:
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE
                             if input_text is not None else subprocess.DEVNULL,
                             stdout=out, stderr=err, start_new_session=True)
        timed_out = False
        stop = threading.Event()
        reporter = None
        if progress_label:
            reporter = threading.Thread(target=heartbeat,
                                        args=(stop, progress_label, time.monotonic()),
                                        daemon=True)
            reporter.start()
        try:
            p.communicate(input=None if input_text is None else input_text.encode(),
                          timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if progress_label:
                progress(f"{progress_label}: tiempo agotado · deteniendo procesos")
            kill_group(p.pid)
            p.wait()
        except BaseException:
            kill_group(p.pid)
            p.wait()
            raise
        finally:
            stop.set()
            if reporter:
                # Bounded join: the reporter writes to stderr, and if that pipe
                # ever blocks, an unbounded join would stall the main thread
                # before kill_group and leak the process group. The thread is a
                # daemon, so abandoning it is safe.
                reporter.join(timeout=2)
            kill_group(p.pid)
        return {"exit_code": p.returncode, "timed_out": timed_out}


# --- Credential and licence preflight -------------------------------------
# Measured on Bob Shell 2.0.7 (bundle and ~/.bob/logs/shell): before any
# inference, Bob calls GET {gateway}/admin/v1/profile with the header
# "Authorization: apikey <BOB_API_KEY>". A rejected key answers 401 there, Bob
# retries it a few times (~10-20 s) and then either asks for the licence (it
# cannot tell whether the profile is internal, which is what exempts it) or,
# with --accept-license, fails on the first inference call with
# "Invalid or expired API key". The same profile call, made once by the
# adapter, settles both questions in well under a second, costs nothing and
# needs no worktree. The key goes only into that request header: it is never
# logged, returned, written or compared.
GATEWAY_DEFAULT = "https://api.us-east.bob.ibm.com"
# Bob has regional gateways (api.us-east, api.eu-de, api.jp-tok .bob.ibm.com,
# found 14-dic-2026). Bob Shell uses us-east unless --gateway-url,
# BOB_GATEWAY_URL or gatewayUrl in ~/.bob/settings/settings.json says otherwise.
# Measured the same day: a key created on us-east is accepted on /admin/v1/profile
# by all three, so a profile 401 is not explained by the region.
PROFILE_PATH = "/admin/v1/profile"
# Bob has two kinds of API key (bob.ibm.com/docs/ide/account/api-keys):
#   general   - instance-wide; can read the admin profile; with several teams
#               Bob needs --team-id.
#   inference - one instance and team, inference requests only; the admin
#               profile may answer 401 although the key is valid for Bob.
# So a 401 on the profile is confirmed on the inference model list, which Bob
# itself fetches at start-up and which spends nothing.
MODEL_INFO_PATH = "/inference/v1/model/info"
BOB_VERIFIED = ("2.0.5", "2.0.7", "2.1.0")
EXPECTED_RUN_FLAGS = ("--workspace", "--format", "--mode", "--max-turns", "--max-cost",
                      "--disable-subagents", "--trust", "--accept-license", "--team-id",
                      "--disable-tool-groups", "--disable-mcp")
EXPIRY_WARN_DAYS = 14
# `security add-generic-password -w` silently keeps only this many characters of a
# typed password. Bob keys are longer, so this exact length means a cut key.
KEYCHAIN_PROMPT_LIMIT = 128
AUTH_SNAPSHOT = "auth-status.json"
# Statuses that need the user, not a retry. They exit 3 so a caller can stop.
USER_ACTION = ("auth_failed", "license_required", "team_id_required")

MSG_KEY_MISSING = (
    "No hay BOB_API_KEY. Guarda la clave en el Llavero de macOS (servicio "
    "claude-bob-bridge, cuenta BOB_API_KEY) con el script `guardar-clave` del bridge y "
    "comprueba con `delegate doctor`. Nada se ha ejecutado; coste 0.")
MSG_KEY_REJECTED = (
    "El gateway de Bob ha rechazado la API key (HTTP {code}): caducada, revocada, de "
    "otra instancia, cortada al guardarla o mal pegada (`delegate doctor` muestra su forma, nunca su valor). "
    "Nada se ha ejecutado; coste 0. No reintentes: todas las sesiones "
    "fallarán igual hasta que el usuario cree una clave nueva en Bob, la guarde (README, "
    "«Renovar la API key») y lo compruebe con `delegate doctor`.")
MSG_LICENSE = (
    "Bob exige aceptar la licencia IBM y no consta aceptada. El usuario debe revisarla "
    "con `bob --show-license` y aceptarla una vez con `bob --accept-license` en un "
    "terminal (queda guardada en ~/.bob/settings/settings.json). Nada se ha ejecutado; "
    "coste 0.")
MSG_TEAM = (
    "La API key es de tipo general y ve varios equipos: Bob exige --team-id. Pide al "
    "usuario que registre team_id en config.json. Nada se ha ejecutado; coste 0.")


def redact(text, secret=None):
    """Strip the key (if it ever echoed back) and anything token-shaped."""
    text = str(text)
    if secret:
        text = text.replace(secret, "<redacted>")
    return re.sub(r"[A-Za-z0-9_\-\.]{32,}", "<redacted>", text)


def bob_settings_gateway(bob_home=None):
    """gatewayUrl from Bob's user settings, or None. Reads that single key."""
    path = Path(bob_home or Path.home() / ".bob") / "settings" / "settings.json"
    try:
        value = json.loads(path.read_text()).get("gatewayUrl")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) and value.strip() else None


def gateway_url(cfg, bob_home=None):
    """The gateway both the preflight and Bob use, in Bob's own precedence:
    BOB_GATEWAY_URL, then the bridge config, then Bob's settings, then us-east.
    run_task passes the result to Bob as BOB_GATEWAY_URL, so the key is never
    checked against one gateway and used against another."""
    return (os.environ.get("BOB_GATEWAY_URL") or cfg.get("gateway_url")
            or bob_settings_gateway(bob_home) or GATEWAY_DEFAULT).rstrip("/")


def fetch_profile(url, key, team_id=None, timeout=10):
    """GET Bob's profile with the key in the header. Never raises.

    Returns (http_status or None when unreachable, body text or error text).
    """
    import urllib.error
    import urllib.request
    headers = {"Authorization": f"apikey {key}", "Accept": "application/json",
               "User-Agent": "claude-bob-bridge-preflight"}
    if team_id:
        headers["x-team-id"] = team_id
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(262144).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(4096).decode("utf-8", "replace")
        except Exception:
            body = ""
        return exc.code, body
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def license_consent(bob_home=None):
    """licenseConsent from Bob's user settings: True, False or None (unknown).

    Reads that single key; the file holds no credentials (those live in
    auth-secrets.json, which the adapter never opens).
    """
    path = Path(bob_home or Path.home() / ".bob") / "settings" / "settings.json"
    try:
        return bool(json.loads(path.read_text()).get("licenseConsent"))
    except (OSError, ValueError, AttributeError):
        return None


def days_until(value, now=None):
    """Days from now to an expiry given as ISO 8601 or epoch (s or ms)."""
    import datetime as dt
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            ts = value / 1000 if value > 1e12 else value
            when = dt.datetime.fromtimestamp(ts, dt.timezone.utc)
        else:
            when = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=dt.timezone.utc)
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return round((when - now).total_seconds() / 86400, 1)


def summarise_profile(doc):
    """Only what the adapter needs: no user ids, emails or budgets."""
    profiles, internal, expiries = 0, False, []
    for inst in (doc or {}).get("instances") or []:
        if not isinstance(inst, dict):
            continue
        profiles += len(inst.get("teams") or [])
        internal = internal or inst.get("is_internal") is True
        if inst.get("expires_at") is not None:
            expiries.append({"plan": inst.get("plan_name") or inst.get("plan_id"),
                             "expires_at": inst.get("expires_at"),
                             "days_left": days_until(inst.get("expires_at"))})
    return {"profiles": profiles, "is_internal": internal, "instance_expiry": expiries}


def key_shape(key):
    """Shape of the key, never its value: enough to spot a bad paste."""
    return {"length": len(key),
            "whitespace": any(c.isspace() for c in key),
            "quotes": any(c in "\"'`" for c in key),
            "non_ascii": any(ord(c) > 126 or ord(c) < 32 for c in key),
            "suspicious": any(c.isspace() or c in "\"'`" or ord(c) > 126 or ord(c) < 32
                              for c in key)}


def check_auth(cfg, env, bob_home=None):
    """Preflight: is the key accepted, is a team needed, is the licence settled?

    status is one of ok, auth_failed, license_required, team_id_required, or
    unverified (gateway unreachable or unexpected answer: the run goes ahead and
    Bob's own stderr decides, so a proxy or TLS quirk in Python never blocks).
    """
    key = env.get("BOB_API_KEY") or ""
    info = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "gateway": gateway_url(cfg), "key_present": bool(key),
            "key_source": env.get("BRIDGE_KEY_SOURCE") or ("environment" if key else "none"),
            "warnings": []}
    if not key:
        info.update(status="auth_failed", reason="missing", message=MSG_KEY_MISSING)
        return info
    info["key_shape"] = key_shape(key)
    if info["key_shape"]["suspicious"]:
        info["warnings"].append(
            "La clave tiene espacios, saltos de línea, comillas o caracteres no ASCII: "
            "casi seguro que se pegó mal. Vuelve a guardarla copiándola de nuevo.")
    if info["key_source"] == "keychain" and len(key) == KEYCHAIN_PROMPT_LIMIT:
        info["warnings"].append(
            f"La clave del Llavero mide justo {KEYCHAIN_PROMPT_LIMIT} caracteres: casi seguro que "
            "está cortada, porque `security ... -w` recorta ahí lo que se pega. El usuario debe "
            "guardarla otra vez con el script `guardar-clave` del bridge.")
    code, body = fetch_profile(info["gateway"] + PROFILE_PATH, key, cfg.get("team_id"))
    info["http_status"] = code
    if code in (401, 403):
        icode, _ = fetch_profile(info["gateway"] + MODEL_INFO_PATH, key, cfg.get("team_id"))
        info["inference_http_status"] = icode
        if icode == 200:
            # Valid inference-scoped key. No profile, so like Bob we cannot
            # tell whether it is internal: the licence must be on record.
            info["key_type"] = "inference"
            consent = license_consent(bob_home)
            info["license_consent"] = consent
            if not consent and not cfg.get("accept_license"):
                info.update(status="license_required", message=MSG_LICENSE)
            else:
                info["status"] = "ok"
            return info
        low = body.lower()
        reason = next((r for r in ("expired", "revoked", "invalid") if r in low), "rejected")
        info.update(status="auth_failed", reason=reason,
                    detail=redact(body, key)[:300], message=MSG_KEY_REJECTED.format(code=code))
        return info
    if code != 200:
        info.update(status="unverified", detail=redact(body, key)[:300],
                    message="No se pudo verificar la clave contra el gateway; Bob decidirá.")
        return info
    info["key_type"] = "general"
    try:
        info.update(summarise_profile(json.loads(body)))
    except ValueError:
        info.update(status="unverified", message="Respuesta de perfil no JSON; Bob decidirá.")
        return info
    for e in info["instance_expiry"]:
        if e["days_left"] is not None and e["days_left"] < EXPIRY_WARN_DAYS:
            info["warnings"].append(
                f"La instancia Bob ({e['plan']}) caduca en {e['days_left']} días ({e['expires_at']})")
    consent = license_consent(bob_home)
    info["license_consent"] = consent
    if info["profiles"] > 1 and not cfg.get("team_id"):
        info.update(status="team_id_required", message=MSG_TEAM)
    elif not info["is_internal"] and not consent and not cfg.get("accept_license"):
        info.update(status="license_required", message=MSG_LICENSE)
    else:
        info["status"] = "ok"
    return info


def save_auth_snapshot(cfg, info):
    """Non-secret snapshot for audit.py, which never runs Bob or reads the key."""
    try:
        state = Path(cfg["state_dir"])
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(state / AUTH_SNAPSHOT, info)
    except (OSError, KeyError):
        pass


def classify_bob_stderr(text):
    """Map Bob Shell's fatal messages to a status the caller can act on."""
    if "Invalid or expired API key" in text or "Bob API key is required" in text:
        return "auth_failed", MSG_KEY_REJECTED.format(code="401")
    if "license agreement is required" in text or "agree to the license" in text:
        return "license_required", MSG_LICENSE
    if "Team ID is required" in text:
        return "team_id_required", MSG_TEAM
    return None, None


def doctor(cfg, env):
    """Report Bob version, CLI surface, licence and key validity, never the key."""
    out = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "bridge_verified_bob": list(BOB_VERIFIED)}
    problems, steps = [], []
    bob = shutil.which(cfg.get("bob_binary", "bob"))
    out["bob_binary"] = bob
    clean = {k: v for k, v in env.items() if k not in ("BOB_API_KEY", "BOBSHELL_API_KEY")}
    if not bob:
        problems.append("bob_missing")
        steps.append("Instala Bob Shell o configura bob_binary en config.json")
    else:
        try:
            v = subprocess.run([bob, "--version"], capture_output=True, text=True,
                               timeout=60, env=clean)
            m = re.search(r"\b(\d+\.\d+\.\d+)\b", v.stdout)
            out["bob_version"] = m.group(1) if m else None
            h = subprocess.run([bob, "run", "--help"], capture_output=True, text=True,
                               timeout=60, env=clean)
            out["run_flags_missing"] = [f for f in EXPECTED_RUN_FLAGS if f not in h.stdout]
        except (OSError, subprocess.SubprocessError) as exc:
            out["bob_version"] = None
            out["bob_error"] = type(exc).__name__
        out["bob_version_verified"] = out.get("bob_version") in BOB_VERIFIED
        if out.get("run_flags_missing"):
            problems.append("cli_changed")
            steps.append("La CLI de Bob cambió: revisa `bob run --help` antes de delegar")
        elif not out["bob_version_verified"]:
            out["warning_version"] = ("Versión de Bob no validada con el adaptador; "
                                      "flags presentes, pero revalida VALIDATION.md")
    if (Path(__file__).resolve().parent / ".env").exists() and env.get("BRIDGE_KEY_SOURCE") == "keychain":
        out["warning_dotenv"] = ("La clave se lee del Llavero pero sigue existiendo .env en "
                                 "el bridge: bórralo para no tener dos copias")
    auth = check_auth(cfg, env)
    save_auth_snapshot(cfg, auth)
    out["auth"] = auth
    if auth["status"] not in ("ok", "unverified"):
        problems.append(auth["status"])
        steps.append(auth["message"])
    out["status"] = problems[0] if problems else "ok"
    out["next_steps"] = steps
    return out


def positive(value, maximum, name, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}: expected a positive number")
    if not math.isfinite(value) or value <= 0 or value > maximum:
        raise ValueError(f"{name}: must be > 0 and <= {maximum}")
    if integer and not isinstance(value, int):
        raise ValueError(f"{name}: expected an integer")
    return value


def load_config(path):
    cfg = read_json(path)
    cfg["state_dir"] = str(Path(cfg["state_dir"]).expanduser().resolve())
    return cfg


def repo_allowed(repo, entries):
    """Return the allowed_repos entry that admits `repo`, or None.

    Entries are matched after resolving symlinks, like the repo itself:
      "*"            any git repository on this machine
      "/path/**"     any repository at or below /path
      "/path"        exactly that repository
    The other guards (repository root, clean tree, state_dir outside the repo)
    apply whatever the entry, so "*" widens where Bob may run, not what it may do.
    """
    for entry in entries or []:
        if not isinstance(entry, str) or not entry:
            continue
        if entry == "*":
            return entry
        if entry.endswith("/**"):
            root = Path(entry[:-3]).expanduser().resolve()
            if repo == root or root in repo.parents:
                return entry
        elif Path(entry).expanduser().resolve() == repo:
            return entry
    return None


def resolve_checks(cfg, repo, check_names):
    """Validate check names against config and return {name: argv}."""
    # Normalise the checks keys the same way as allowed_repos. Without this a
    # config path that crosses a symlink (on macOS /tmp -> /private/tmp,
    # /var -> /private/var) never matches the resolved repo, and every task
    # referencing a check is rejected as "Unknown check".
    checks_by_repo = {str(Path(k).expanduser().resolve()): v
                      for k, v in cfg.get("checks", {}).items()}
    checks = checks_by_repo.get(str(repo), {})
    if not isinstance(check_names, list) or any(not isinstance(n, str) or n not in checks for n in check_names):
        raise ValueError("Unknown check: register commands in config, then reference their names")
    for name in check_names:
        argv = checks[name]
        if not isinstance(argv, list) or not argv or any(not isinstance(a, str) for a in argv):
            raise ValueError("Check commands must be non-empty argv lists")
    return checks


def make_check_env(env=None):
    """Environment for check processes: never the Bob key, no bytecode."""
    check_env = dict(os.environ if env is None else env)
    # Secret belongs to Bob only. Check processes do not need it.
    check_env.pop("BOB_API_KEY", None)
    check_env.pop("BOBSHELL_API_KEY", None)
    # Keep Python checks from littering the worktree with __pycache__, which would
    # otherwise show up as a check side effect. Only processes that honour the
    # variable are affected, so it complements .gitignore rather than replacing
    # it, and it never silently drops a legitimate file from the patch.
    check_env["PYTHONDONTWRITEBYTECODE"] = "1"
    return check_env


def run_checks(work, logdir, check_names, checks, check_env, timeout):
    """Run registered checks in order; logs go to logdir/check-<i>.*.log."""
    out = []
    for i, name in enumerate(check_names):
        progress(f"Ejecutando check {i + 1}/{len(check_names)}")
        stdout, stderr = logdir / f"check-{i}.stdout.log", logdir / f"check-{i}.stderr.log"
        check = execute(checks[name], work, check_env, timeout, stdout, stderr,
                        progress_label=f"Check {i + 1}")
        check.update(name=name, stdout_log=str(stdout), stderr_log=str(stderr))
        out.append(check)
        outcome = "TIMEOUT" if check["timed_out"] else (
            "OK" if check["exit_code"] == 0 else "FALLO")
        progress(f"Check {i + 1}: {outcome} · exit {check['exit_code']}")
    return out


def checks_ok(checks):
    return all(c["exit_code"] == 0 and not c["timed_out"] for c in checks)


class PatchApplyError(Exception):
    pass


def apply_patch(work, patch):
    """Apply a sealed changes.patch to a fresh worktree at its base commit."""
    if not Path(patch).is_file() or Path(patch).stat().st_size == 0:
        raise PatchApplyError("The job has no changes.patch to apply")
    p = subprocess.run(["git", "-C", str(work), "apply", "--binary", str(patch)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise PatchApplyError(redact(p.stderr)[-1000:] or "git apply failed")


RUN_RULES = ("Work only in the provided workspace. Do not commit, merge, push or change branches. "
             "Do not invoke Claude or this bridge. Stop any servers you start. "
             "Report changes, actual checks performed and remaining blockers.\n")


def run_task(cfg, task, continuation=None):
    """Run one Bob job. `continuation` is internal: set only by continue_job,
    it starts the worktree from the parent's base commit with the parent's
    sealed patch applied and replaces the prompt with the reduced one."""
    repo = Path(task["repo"]).expanduser().resolve()
    allowed_by = repo_allowed(repo, cfg["allowed_repos"])
    if allowed_by is None:
        raise ValueError("Repository is not registered in allowed_repos")
    if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("repo must be the repository root")
    if git(repo, "status", "--porcelain"):
        raise ValueError("Source repository must be clean; commit or stash first")
    mode = task.get("mode", "agent")
    if not isinstance(mode, str) or not MODE_SLUG.match(mode):
        raise ValueError("mode must be a slug: letters, digits, dot, dash or "
                         "underscore, not starting with a dash")
    # Resolved before any worktree exists so a bad group name is a clean
    # rejection (exit 2) rather than a half-built job.
    disabled = groups_to_disable(mode, cfg)
    for field in ("objective", "acceptance"):
        if not isinstance(task.get(field), str) or not task[field].strip():
            raise ValueError(f"Missing non-empty {field}")
    limits = cfg["limits"]
    turns = positive(task.get("max_turns", 12), limits["max_turns"], "max_turns", True)
    cost = positive(task.get("max_cost", 1), limits["max_cost"], "max_cost")
    seconds = positive(task.get("timeout_seconds", 600), limits["timeout_seconds"], "timeout_seconds")
    # Chain limits are only used by `continue`, but a bad value should be
    # rejected now, while nothing has been spent, not when recovery is needed.
    validate_chain_fields(cfg, task, cost)
    check_names = task.get("checks", [])
    checks = resolve_checks(cfg, repo, check_names)
    bob = shutil.which(cfg.get("bob_binary", "bob"))
    if not bob:
        raise ValueError("Bob binary not found; configure bob_binary")
    env = os.environ.copy()
    # Bob 2.0.7 refuses to start if BOBSHELL_API_KEY and BOB_API_KEY differ; the
    # bridge owns exactly one source of the key.
    env.pop("BOBSHELL_API_KEY", None)
    # Same gateway for the preflight and for Bob. Before this, gateway_url in
    # config.json moved only the preflight, and Bob kept using us-east.
    env["BOB_GATEWAY_URL"] = gateway_url(cfg)
    # A missing key is no longer a bare rejection: the preflight below records it
    # as auth_failed in a job folder, so the audit sees blocked delegations too.
    check_env = make_check_env(env)
    source_head = git(repo, "rev-parse", "HEAD")
    # A continuation starts from the parent's base, wherever the source is now,
    # so its cumulative patch still applies to the same commit.
    base = continuation["base_commit"] if continuation else source_head
    state = Path(cfg["state_dir"])
    if state == repo or repo in state.parents:
        raise ValueError("state_dir must be outside the source repository")
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    job_id = uuid.uuid4().hex
    job = state / job_id
    job.mkdir(mode=0o700)
    work = job / "worktree"
    branch = "bob/" + job_id
    mode_info = describe_mode(mode, work)
    result = {"job_id": job_id, "status": "preparing", "repo": str(repo),
              "base_commit": base, "branch": branch, "worktree": str(work),
              "job_dir": str(job), "mode": mode, "mode_info": mode_info,
              "checks": [], "allowed_by": allowed_by,
              "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "origin": task.get("origin") or os.environ.get("BRIDGE_ORIGIN", "unknown")}
    if continuation:
        result["chain"] = dict(continuation["chain"])
        if source_head != base:
            result["source_head"] = source_head
    write_json(job / "task.json", task)
    write_json(job / "result.json", result)
    if continuation:
        # Link the child into its parent now, so the chain is recorded even if
        # this run is interrupted. chain_jobs() rescans state_dir anyway: the
        # budget never depends on this back-link alone.
        link_child(state / continuation["chain"]["parent_job"], job_id)
    created = False
    started = time.monotonic()
    progress(f"Encargo {job_id[:8]} · modo {mode} · máximo {turns} turnos · {seconds} s")
    progress(f"Tope de coste configurado: {cost} · unidad sin confirmar")
    # --- Preflight: key, team and licence, before any worktree exists ---
    if cfg.get("preflight_auth", True) or not env.get("BOB_API_KEY"):
        progress("Comprobando API key y licencia de Bob")
        auth = check_auth(cfg, env) if env.get("BOB_API_KEY") else {
            "status": "auth_failed", "reason": "missing", "key_present": False,
            "key_source": env.get("BRIDGE_KEY_SOURCE") or "none",
            "message": MSG_KEY_MISSING,
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        save_auth_snapshot(cfg, auth)
        result["preflight"] = auth
        if auth["status"] in USER_ACTION:
            result.update(status=auth["status"], bob_cost=0, action_required="user",
                          policy_error=auth["message"],
                          elapsed_seconds=round(time.monotonic() - started, 3),
                          worktree_created=False)
            write_json(job / "result.json", result)
            progress(f"Resultado: {result['status']} · sin worktree · coste 0 · acción del usuario")
            return result
        for warning in auth.get("warnings", []):
            progress("Aviso: " + warning)
    try:
        progress("Preparando worktree")
        git(repo, "worktree", "add", "-b", branch, str(work), base)
        created = True
        parent_tree = None
        if continuation:
            progress("Aplicando el patch acumulado del encargo padre")
            apply_patch(work, continuation["parent_patch"])
            # Snapshot of the starting point, to separate this run's increment.
            # The changes are left unstaged, as Bob would find his own work.
            git(work, "add", "-A")
            parent_tree = git(work, "write-tree")
            git(work, "reset", "-q")
            result["chain"]["parent_tree"] = parent_tree
            prompt = continuation["prompt"]
        else:
            prompt = (f"Objective:\n{task['objective']}\n\nAcceptance criteria:\n{task['acceptance']}\n\n"
                      f"Context:\n{task.get('context', '')}\n\n" + RUN_RULES)
        if mode == "ask":
            prompt += "Analyze only; do not modify files.\n"
        elif mode == "plan":
            prompt += "Write a plan if useful, but do not implement code.\n"
        elif mode not in BUILTIN_MODES and not mode_info["expects_changes"]:
            prompt += "Analyze only; this mode has no file-editing capability.\n"
        write_json(job / "request.json", {"prompt": prompt, "max_turns": turns,
                                          "max_cost": cost, "timeout_seconds": seconds,
                                          "bob_cli_verified": "/".join(BOB_VERIFIED)})
        # Verified against Bob Shell 2.0.5: `bob run` is headless, --mode takes
        # agent|ask|plan, and the prompt is read from stdin when no positional
        # argument is given (keeping it out of argv, so out of `ps`). Bob's own
        # README lists `-p/--prompt` under run options, but `bob run` rejects it
        # as an unknown option; only the top-level `bob` accepts -p.
        cmd = [bob, "run", "--workspace", str(work), "--format", "json",
               "--mode", mode, "--max-turns", str(turns), "--max-cost", str(cost),
               "--disable-subagents", "--trust"]
        # MCP stays enabled: the mode's `mcp` group decides whether Bob may use
        # the servers in ~/.bob/settings/mcp.json. Set disable_mcp in config to
        # turn them off for every task.
        if cfg.get("disable_mcp", False):
            cmd.append("--disable-mcp")
        if cfg.get("team_id"):
            cmd += ["--team-id", cfg["team_id"]]
        if cfg.get("accept_license", False):
            cmd.append("--accept-license")
        # Only explicit config overrides; the mode's own groups apply otherwise.
        if disabled:
            cmd += ["--disable-tool-groups", ",".join(sorted(disabled))]
        # Flags only; the prompt is already persisted in request.json.
        result["bob_flags"] = cmd[1:]
        result["status"] = "running"
        write_json(job / "result.json", result)
        progress("Bob iniciado · prompt y salida guardados en los archivos del encargo")
        execution = execute(cmd, work, env, seconds, job / "bob.stdout.json",
                            job / "bob.stderr.log", prompt, progress_label="Bob")
        progress(f"Bob finalizado · exit {execution['exit_code']} · analizando resultado")
        result["execution"] = execution
        payload = None
        aborted = []
        try:
            payload, diagnostics = parse_bob_output(job / "bob.stdout.json")
            result["bob"] = payload
            # 2.0.5 puts the agent's answer in last_message and the spend in
            # stats.session_costs. Surface both so result.json is self-contained.
            # 2.1.0 writes last_message: null when the agent left no message;
            # keep bob_response a string either way.
            result["bob_response"] = payload.get("last_message") or ""
            result["bob_cost"] = payload.get("stats", {}).get("session_costs")
            if diagnostics:
                result["bob_diagnostics"] = diagnostics
            aborted = [d.get("message", "") for d in diagnostics
                       if d.get("severity") == "error"]
        except (ValueError, OSError) as exc:
            result["parse_error"] = str(exc)
            payload = None
        if execution["timed_out"]:
            result["status"] = "timeout"
        elif execution["exit_code"] != 0 or payload is None or payload["status"] != "success":
            result["status"] = "execution_failed"
        elif aborted:
            # Measured on 2.0.5: hitting --max-turns yields an error diagnostic
            # ("The task reached the maximum of N turns.") while the result object
            # still says status "success" and the process still exits 0, with a
            # truncated last_message. Reporting that as completed would be a
            # false success, so the diagnostic decides and checks do not run.
            result["status"] = "execution_failed"
            result["aborted_by"] = aborted
            progress("Diagnóstico de error de Bob · ejecución incompleta · checks omitidos")
        else:
            result["status"] = "completed_unverified"
        if git(work, "rev-parse", "HEAD") != base or git(work, "symbolic-ref", "--short", "HEAD") != branch:
            result["status"] = "workspace_policy_failed"
            result["policy_error"] = "Bob changed HEAD or branch; manual review required"
        if payload is None and execution["exit_code"] != 0:
            # Without the result JSON the only evidence of why Bob stopped
            # (cost limit, auth, bad flag) is stderr. Surface it in result.json.
            result["stderr_tail"] = Path(job / "bob.stderr.log").read_text(
                errors="replace")[-2000:]
            if "Nested session not allowed" in result["stderr_tail"]:
                # Bob Shell refuses to start under another Bob session (IDE
                # terminal, Bob agent). Nothing ran; say so plainly.
                result["status"] = "nested_session_refused"
                result["origin"] = "bob-session (anidada): " + str(result.get("origin"))
                result["policy_error"] = (
                    "Bob Shell no arranca dentro de otra sesion de Bob. Lanza delegate "
                    "desde un terminal normal o desde Claude Code abierto fuera de Bob")
                progress("Rechazado por Bob: sesión anidada · lanza desde un terminal fuera de Bob")
            else:
                # Same diagnosis as the preflight, for when it was skipped or
                # could not reach the gateway. Bob never authenticated, so
                # nothing was spent.
                status, message = classify_bob_stderr(result["stderr_tail"])
                if status:
                    result.update(status=status, policy_error=message,
                                  action_required="user", bob_cost=0)
                    progress(f"Bob se detuvo antes de trabajar: {status} · acción del usuario")
        # --- Seal Bob's output BEFORE any check can run ---
        # The patch must contain Bob's work only. Running checks first would fold
        # their by-products (bytecode, coverage data, reports, generated files)
        # into the diff that gets reviewed and applied to the source.
        # Index only the disposable worktree, including untracked files; never commit.
        git(work, "add", "-A")
        progress("Sellando patch con el trabajo de Bob")
        with open(job / "changes.patch", "wb") as patch:
            subprocess.run(["git", "-C", str(work), "diff", "--cached", "--binary", base],
                           stdout=patch, stderr=subprocess.PIPE, check=True)
        result["diff_stat"] = git(work, "diff", "--cached", "--stat", base)
        result["patch"] = str(job / "changes.patch")
        # Snapshot of exactly what Bob produced, used below to isolate check effects.
        bob_tree = git(work, "write-tree")
        result["bob_tree"] = bob_tree
        if parent_tree:
            # changes.patch stays cumulative against base_commit (what gets
            # integrated); increment.patch is only this run's share, for review.
            with open(job / "increment.patch", "wb") as patch:
                subprocess.run(["git", "-C", str(work), "diff", "--binary", parent_tree, bob_tree],
                               stdout=patch, stderr=subprocess.PIPE, check=True)
            result["increment_patch"] = str(job / "increment.patch")
            result["increment_stat"] = git(work, "diff", "--stat", parent_tree, bob_tree)
        if not result["mode_info"]["expects_changes"] and result["diff_stat"]:
            result["status"] = "workspace_policy_failed"
            result["policy_error"] = (
                f"Mode {mode} declares no edit capability but files were modified")
        # --- Only now validate ---
        if check_names and result["status"] == "completed_unverified":
            result["checks"] = run_checks(work, job, check_names, checks, check_env,
                                          min(seconds, limits.get("check_timeout_seconds", 120)))
            result["status"] = "checks_passed" if checks_ok(result["checks"]) else "validation_failed"
            record_check_side_effects(work, job, base, bob_tree, result)
            if result.get("check_side_effects"):
                progress("Checks con efectos sobre archivos · registrados por separado")
        elif check_names:
            progress("Checks omitidos por el estado de la ejecución")
        if payload is None and not result.get("diff_stat") and created:
            # Bob never produced a result and left no changes: the worktree and
            # branch hold nothing to review, so retire them. Logs stay in job/.
            try:
                git(repo, "worktree", "remove", "--force", str(work))
                git(repo, "branch", "-D", branch)
                result["worktree_removed"] = True
                progress("Worktree y rama retirados: Bob no produjo resultado")
            except subprocess.CalledProcessError:
                result["worktree_removed"] = False
    except KeyboardInterrupt:
        result["status"] = "cancelled"
    except PatchApplyError as exc:
        # The parent's patch no longer applies to its own base: nothing ran.
        result.update(status="patch_apply_failed", error=str(exc), bob_cost=0)
        progress("El patch del encargo padre no aplica · Bob no se ha lanzado · coste 0")
        try:
            git(repo, "worktree", "remove", "--force", str(work))
            git(repo, "branch", "-D", branch)
            result["worktree_removed"] = True
        except subprocess.CalledProcessError:
            result["worktree_removed"] = False
    except Exception as exc:
        result["status"] = "adapter_failed"
        result["error"] = str(exc)
    finally:
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        result["worktree_created"] = created
        if continuation:
            own = result.get("bob_cost")
            result["chain"]["cumulative_cost"] = round(
                continuation["chain"]["spent_before"] + (own if isinstance(own, (int, float)) else 0), 6)
        write_json(job / "result.json", result)
        progress(f"Resultado: {result['status']} · {result['elapsed_seconds']} s · encargo {job_id[:8]}")
    return result


# --- Recovering jobs Bob stopped at a limit --------------------------------
# A job cut by --max-cost or --max-turns is execution_failed with aborted_by:
# its checks never ran, so its work cannot be integrated even when it is good.
# `verify` runs the registered checks on its sealed patch (Bob cost 0);
# `continue` launches a new, smaller Bob run on top of that patch. Neither
# retries on its own: each is one explicit command.

JOB_ID = re.compile(r"^[0-9a-f]{32}$")
VERIFY_STATUSES = ("aborted_checks_passed", "aborted_validation_failed",
                   "aborted_checks_modified_workspace", "aborted_unverified")
# Below this the next run would be cut after its first turn, which still costs
# the full fixed prompt (~0.05-0.09 measured): refuse instead of wasting it.
MIN_CONTINUATION_COST = 0.1
CONTEXT_CHARS = 4000
LAST_MESSAGE_CHARS = 1500
CHECK_OUTPUT_CHARS = 2500


def job_dir(cfg, job_id):
    if not isinstance(job_id, str) or not JOB_ID.match(job_id):
        raise ValueError("Invalid job_id")
    d = Path(cfg["state_dir"]) / job_id
    if not (d / "result.json").is_file():
        raise ValueError("Unknown job_id")
    return d


def update_result(jobdir, change):
    """Read-modify-replace a result.json; only adds links, never a status."""
    path = Path(jobdir) / "result.json"
    data = read_json(path)
    change(data)
    tmp = path.with_name("result.json.tmp")
    write_json(tmp, data)
    os.replace(tmp, path)


def link_child(parent_dir, child_id):
    def add(r):
        chain = r.setdefault("chain", {})
        chain.setdefault("root_job", r.get("job_id"))
        kids = chain.setdefault("children", [])
        if child_id not in kids:
            kids.append(child_id)
    update_result(parent_dir, add)


def is_aborted(result):
    return result.get("status") == "execution_failed" and bool(result.get("aborted_by"))


def cost_of(result):
    c = result.get("bob_cost")
    return c if isinstance(c, (int, float)) and not isinstance(c, bool) else 0


def chain_jobs(cfg, root_id):
    """Every continuation of root_id, found by scanning state_dir.

    The scan, not the children back-links, is what the budget relies on: a
    run interrupted before its parent was updated still counts.
    """
    out = []
    for res in Path(cfg["state_dir"]).glob("*/result.json"):
        try:
            r = json.loads(res.read_text())
        except (OSError, ValueError):
            continue
        if (r.get("chain") or {}).get("root_job") == root_id and r.get("job_id") != root_id:
            out.append(r)
    return out


def counts_as_continuation(result):
    """A continuation that never reached Bob (key, licence, patch) is free."""
    return result.get("status") not in USER_ACTION + ("patch_apply_failed",
                                                     "nested_session_refused")


def chain_ceilings(cfg):
    limits = cfg["limits"]
    return (limits.get("max_continuations", 3),
            limits.get("chain_max_cost", 2 * limits["max_cost"]))


def chain_limit(name, root_task, opts, default, ceiling, integer=False):
    """A chain limit comes from the root task JSON; a continue option may only
    lower it. Old jobs without it fall back to the option, then the default."""
    def check(v, where):
        if integer:
            if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > ceiling:
                raise ValueError(f"{name} ({where}): integer from 0 to {ceiling}")
            return v
        return positive(v, ceiling, f"{name} ({where})")
    root_value = root_task.get(name)
    opt = opts.get(name)
    if root_value is not None:
        value = check(root_value, "task")
        if opt is not None:
            if check(opt, "option") > value:
                raise ValueError(f"{name}: an option may lower the task's value, not raise it")
            value = opt
        return value
    return check(opt if opt is not None else default, "option" if opt is not None else "default")


def validate_chain_fields(cfg, task, max_cost):
    ceil_n, ceil_cost = chain_ceilings(cfg)
    if "max_continuations" in task:
        chain_limit("max_continuations", task, {}, 1, ceil_n, integer=True)
    if "chain_max_cost" in task:
        if chain_limit("chain_max_cost", task, {}, None, ceil_cost) < max_cost:
            raise ValueError("chain_max_cost must be >= max_cost")


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class ChainLock:
    """One continuation per chain at a time: the bridge has no shared budget,
    so two concurrent continues could each see the same remaining amount."""

    def __init__(self, root_dir):
        self.path = Path(root_dir) / "chain.lock"

    def __enter__(self):
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                try:
                    pid = int(self.path.read_text().strip() or 0)
                except (OSError, ValueError):
                    pid = 0
                if pid and pid_alive(pid):
                    raise ValueError("Another continuation of this chain is running (chain.lock)")
                self.path.unlink(missing_ok=True)
                continue
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return self
        raise ValueError("Could not take chain.lock")

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)
        return False


def verify_job(cfg, job_id, keep_worktree=False):
    """Run the registered checks on the sealed patch of an aborted job.

    Fresh worktree at the job's base_commit, changes.patch applied, the task's
    checks run, check side effects isolated as in run_task. Bob is not called:
    cost 0. The outcome is stored under <job>/verify/<n>/ (not a new job, so
    the weekly audit does not count it as a delegation) and linked from the
    job's result.json. No status it returns is integrable automatically: the
    run was still cut short, so a person reviews the patch against acceptance.
    """
    jd = job_dir(cfg, job_id)
    parent = read_json(jd / "result.json")
    task = read_json(jd / "task.json")
    if not is_aborted(parent):
        raise ValueError("verify applies to a job Bob stopped at its limit "
                         "(execution_failed with aborted_by)")
    repo = Path(parent["repo"]).expanduser().resolve()
    if repo_allowed(repo, cfg["allowed_repos"]) is None:
        raise ValueError("Repository is not registered in allowed_repos")
    base = parent["base_commit"]
    try:
        git(repo, "cat-file", "-e", base + "^{commit}")
    except subprocess.CalledProcessError:
        raise ValueError("base_commit no longer exists in the repository")
    names = task.get("checks", [])
    checks = resolve_checks(cfg, repo, names)
    patch = jd / "changes.patch"
    limits = cfg["limits"]
    seconds = task.get("timeout_seconds", 600)
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds <= 0:
        seconds = 600
    vroot = jd / "verify"
    vroot.mkdir(mode=0o700, exist_ok=True)
    n = 1 + max((int(p.name) for p in vroot.iterdir() if p.name.isdigit()), default=0)
    vdir = vroot / str(n)
    vdir.mkdir(mode=0o700)
    work = vdir / "worktree"
    branch = f"bob/{job_id}-verify{n}"
    res = {"kind": "verify", "verify_id": f"{job_id}-v{n}", "job_id": job_id,
           "status": "preparing", "repo": str(repo), "base_commit": base,
           "patch": str(patch), "aborted_by": parent["aborted_by"],
           "job_bob_cost": parent.get("bob_cost"), "bob_cost": 0, "checks": [],
           "verify_dir": str(vdir), "worktree": str(work), "branch": branch,
           "integrable": False,
           "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if patch.is_file():
        import hashlib
        res["patch_sha256"] = hashlib.sha256(patch.read_bytes()).hexdigest()
    started = time.monotonic()
    created = False
    progress(f"Verificando encargo abortado {job_id[:8]} · sin Bob · coste 0")
    try:
        git(repo, "worktree", "add", "-b", branch, str(work), base)
        created = True
        progress("Aplicando el patch sellado sobre base_commit")
        apply_patch(work, patch)
        git(work, "add", "-A")
        tree = git(work, "write-tree")
        res["tree"] = tree
        if parent.get("bob_tree"):
            # Same tree as Bob left: the patch reproduces his work exactly.
            res["tree_matches_sealed"] = tree == parent["bob_tree"]
        res["diff_stat"] = git(work, "diff", "--cached", "--stat", base)
        if not names:
            res["status"] = "aborted_unverified"
        else:
            res["checks"] = run_checks(work, vdir, names, checks, make_check_env(),
                                       min(seconds, limits.get("check_timeout_seconds", 120)))
            res["status"] = ("aborted_checks_passed" if checks_ok(res["checks"])
                             else "aborted_validation_failed")
            record_check_side_effects(work, vdir, base, tree, res)
            if res["status"] == "checks_modified_workspace":
                res["status"] = "aborted_checks_modified_workspace"
    except PatchApplyError as exc:
        res.update(status="aborted_patch_failed", error=str(exc))
    except KeyboardInterrupt:
        res["status"] = "cancelled"
    except Exception as exc:
        res.update(status="adapter_failed", error=str(exc))
    finally:
        if created and not keep_worktree:
            try:
                git(repo, "worktree", "remove", "--force", str(work))
                git(repo, "branch", "-D", branch)
                res["worktree_removed"] = True
            except subprocess.CalledProcessError:
                res["worktree_removed"] = False
        res["elapsed_seconds"] = round(time.monotonic() - started, 3)
        write_json(vdir / "verify.json", res)
        summary = {k: res.get(k) for k in ("verify_id", "status", "patch_sha256",
                                           "verify_dir", "started_at")}
        update_result(jd, lambda r: r.setdefault("verifications", []).append(summary))
        progress(f"Verificación: {res['status']} · {res['elapsed_seconds']} s · coste de Bob 0")
    return res


def clip_head(text, n):
    text = text or ""
    return text if len(text) <= n else text[:n] + "\n[... trimmed]"


def clip_tail(text, n):
    text = text or ""
    return text if len(text) <= n else "[trimmed ...]\n" + text[-n:]


def check_report(checks, logdir):
    """PASS/FAIL per check, with the tail of the output of those that failed."""
    if not checks:
        return "No independent checks were run on that state."
    lines = []
    for i, c in enumerate(checks):
        if c.get("timed_out"):
            state = "TIMEOUT"
        elif c.get("exit_code") == 0:
            state = "PASS"
        else:
            state = f"FAIL (exit {c.get('exit_code')})"
        lines.append(f"- {c.get('name')}: {state}")
        if state == "PASS":
            continue
        output = ""
        for key, default in (("stdout_log", f"check-{i}.stdout.log"),
                             ("stderr_log", f"check-{i}.stderr.log")):
            try:
                output += Path(c.get(key) or Path(logdir) / default).read_text(errors="replace")
            except OSError:
                pass
        lines.append("  Output (tail):\n" + clip_tail(output.strip(), CHECK_OUTPUT_CHARS))
    return "\n".join(lines)


def build_continuation_prompt(root_task, parent, report):
    """Reduced context: what the task is, where the work stands, what fails.

    Not the previous conversation: every Bob turn resends the whole window, so
    carrying the history would make each turn of the continuation dearer.
    """
    reason = "; ".join(parent.get("aborted_by") or []) or "its independent checks failed"
    return (f"Objective:\n{root_task['objective']}\n\n"
            f"Acceptance criteria:\n{root_task['acceptance']}\n\n"
            f"Context:\n{clip_head(root_task.get('context', ''), CONTEXT_CHARS)}\n\n"
            "Continuation of a previous run:\n"
            f"A previous run on this same task stopped before finishing ({reason}). "
            "Its changes are already applied, uncommitted, in this workspace. Do not start "
            "over and do not discard them: review them only as far as needed, fix what is "
            "wrong and finish the task. Be economical: every turn resends the whole "
            "conversation, so do not re-read files you do not need.\n\n"
            "Files changed so far (git diff --stat against the base commit):\n"
            f"{parent.get('diff_stat', '')}\n\n"
            f"Independent checks on that state:\n{report}\n\n"
            "Last message of the previous run (trimmed):\n"
            f"{clip_tail(parent.get('bob_response', ''), LAST_MESSAGE_CHARS)}\n\n" + RUN_RULES)


def latest_verification(jd, parent):
    """The newest usable verify of the job's current patch, or None."""
    for v in reversed(parent.get("verifications") or []):
        if v.get("status") not in VERIFY_STATUSES:
            continue
        try:
            full = read_json(Path(v["verify_dir"]) / "verify.json")
        except (OSError, ValueError, KeyError):
            continue
        if full.get("patch_sha256") and full["patch_sha256"] == v.get("patch_sha256"):
            return full
    return None


def continue_job(cfg, job_id, opts=None):
    """Launch a new Bob run that finishes an aborted (or check-failed) job.

    One explicit command, never automatic. Starts from the parent's base commit
    with the parent's cumulative patch applied, and sends a reduced prompt.
    Chain limits: max_continuations (default 1) and chain_max_cost, from the
    root task JSON; the bridge has no shared budget, so the chain's spend is
    summed here from every job's bob_cost and this run's max_cost is cut to
    what is left. Bob checks the cost after each turn, so the chain can end up
    to one turn over chain_max_cost.
    """
    opts = {k: v for k, v in (opts or {}).items() if v is not None}
    jd = job_dir(cfg, job_id)
    parent = read_json(jd / "result.json")
    ptask = read_json(jd / "task.json")
    if not (is_aborted(parent) or parent.get("status") == "validation_failed"):
        raise ValueError("continue applies to a job Bob stopped at its limit (aborted_by) "
                         "or whose checks failed (validation_failed)")
    if not parent.get("diff_stat"):
        raise ValueError("The job left no changes to continue from: launch a new task")
    if not (parent.get("mode_info") or {}).get("expects_changes", True):
        raise ValueError("The job's mode cannot edit files: nothing to continue")
    repo = Path(parent["repo"]).expanduser().resolve()
    try:
        git(repo, "cat-file", "-e", parent["base_commit"] + "^{commit}")
    except subprocess.CalledProcessError:
        raise ValueError("base_commit no longer exists in the repository")
    root_id = (parent.get("chain") or {}).get("root_job") or job_id
    root_dir = job_dir(cfg, root_id)
    root = read_json(root_dir / "result.json")
    root_task = read_json(root_dir / "task.json")
    limits = cfg["limits"]
    ceil_n, ceil_cost = chain_ceilings(cfg)
    max_n = chain_limit("max_continuations", root_task, opts, 1, ceil_n, integer=True)
    root_cost = root_task.get("max_cost", 1)
    chain_cap = chain_limit("chain_max_cost", root_task, opts,
                            min(root_cost * (1 + max_n), ceil_cost), ceil_cost)
    with ChainLock(root_dir):
        kids = chain_jobs(cfg, root_id)
        used = sum(1 for k in kids if counts_as_continuation(k))
        if used >= max_n:
            raise ValueError(f"max_continuations reached ({used}/{max_n}) for chain {root_id[:8]}")
        spent = round(cost_of(root) + sum(cost_of(k) for k in kids), 6)
        remaining = round(chain_cap - spent, 6)
        if remaining < MIN_CONTINUATION_COST:
            raise ValueError(f"Chain budget exhausted: spent {spent} of chain_max_cost {chain_cap}")
        want = opts.get("max_cost", ptask.get("max_cost", 1))
        cost = round(min(positive(want, limits["max_cost"], "max_cost"), remaining), 6)
        turns = opts.get("max_turns", ptask.get("max_turns", 12))
        seconds = opts.get("timeout_seconds", ptask.get("timeout_seconds", 600))
        verification = None
        if parent.get("status") == "validation_failed":
            report = check_report(parent.get("checks"), jd)
        else:
            verification = latest_verification(jd, parent)
            if verification is None:
                progress("Sin verificación previa del patch: verificando antes de continuar (coste 0)")
                verification = verify_job(cfg, job_id)
            if verification["status"] not in VERIFY_STATUSES:
                raise ValueError(f"Verification of the parent patch ended {verification['status']}: "
                                 "fix that before continuing")
            if verification["status"] == "aborted_checks_passed" and not opts.get("force"):
                progress("Los checks ya pasan sobre el patch abortado · no se lanza Bob")
                return {"status": "continuation_not_needed", "job_id": job_id,
                        "bob_cost": 0, "verification": verification,
                        "message": ("Los checks registrados ya pasan sobre el patch: revisa la "
                                    "aceptación a mano antes de gastar más. --force continúa igual.")}
            report = check_report(verification.get("checks"), verification["verify_dir"])
        prompt = build_continuation_prompt(root_task, parent, report)
        task = {k: root_task[k] for k in ("repo", "mode", "objective", "acceptance",
                                          "context", "checks") if k in root_task}
        task.update(max_turns=turns, max_cost=cost, timeout_seconds=seconds,
                    continuation_of=job_id, chain_root=root_id)
        continuation = {
            "base_commit": parent["base_commit"],
            "parent_patch": str(jd / "changes.patch"),
            "prompt": prompt,
            "chain": {"root_job": root_id, "parent_job": job_id, "index": used + 1,
                      "max_continuations": max_n, "chain_max_cost": chain_cap,
                      "spent_before": spent, "remaining_before": remaining,
                      "verification": (verification or {}).get("verify_id")}}
        progress(f"Continuación {used + 1}/{max_n} de la cadena {root_id[:8]} · "
                 f"gastado {spent} de {chain_cap} · tope de esta ejecución {cost}")
        result = run_task(cfg, task, continuation)
        total = round(cost_of(root) + sum(cost_of(k) for k in chain_jobs(cfg, root_id)), 6)
        update_result(root_dir, lambda r: r.setdefault("chain", {"root_job": root_id})
                      .update(cumulative_cost=total, chain_max_cost=chain_cap))
        result.setdefault("chain", {})["chain_total_cost"] = total
        if result.get("job_dir"):
            update_result(result["job_dir"], lambda r: r.setdefault("chain", {})
                          .update(chain_total_cost=total))
    return result


def list_modes(workspace=None):
    """Catalogue of the modes Bob Shell can resolve, for Claude to choose from.

    Read-only: lists built-ins plus every custom_modes.yaml Bob reads (global,
    global plugins and, if a repo is given, the workspace). Unknown group names
    are flagged because Bob drops them silently, so a mode may have fewer tools
    than its definition suggests.
    """
    out = [{"slug": m, "scope": "builtin"} for m in BUILTIN_MODES]
    try:
        import yaml
    except ImportError:
        return {"modes": out, "note": "PyYAML absent; custom modes not listed"}
    seen = set(BUILTIN_MODES)
    for scope, path in mode_files(workspace or Path.cwd()):
        try:
            doc = yaml.safe_load(path.read_text())
        except (OSError, yaml.YAMLError):
            continue
        for entry in (doc or {}).get("customModes") or []:
            if not isinstance(entry, dict) or not entry.get("slug"):
                continue
            names, limits = group_names(entry.get("groups"))
            item = {"slug": entry["slug"], "name": entry.get("name"), "scope": scope,
                    "source": str(path), "groups": names,
                    "description": (entry.get("description") or "").strip(),
                    "whenToUse": " ".join(str(entry.get("whenToUse") or "").split())[:400]}
            unknown = sorted(set(names) - BOB_TOOL_GROUPS)
            if unknown:
                item["unknown_groups"] = unknown
            if limits:
                item["edit_limits"] = limits
            if entry["slug"] in seen:
                item["shadowed"] = True
            if scope.startswith("workspace"):
                item["warning"] = "defined inside the repository: untrusted content"
            seen.add(entry["slug"])
            out.append(item)
    return {"modes": out}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", required=True)
    subs = p.add_subparsers(dest="command", required=True)
    run = subs.add_parser("run")
    run.add_argument("task", help="JSON task file")
    status = subs.add_parser("status")
    status.add_argument("job_id")
    modes = subs.add_parser("modes", help="List Bob modes and their tool groups")
    modes.add_argument("--repo", help="Also include modes defined in this repository")
    subs.add_parser("doctor", help="Check Bob version, licence and API key (never shown)")
    ver = subs.add_parser("verify", help="Run the checks on an aborted job's patch (Bob cost 0)")
    ver.add_argument("job_id")
    ver.add_argument("--keep-worktree", action="store_true",
                     help="Keep the verification worktree for inspection")
    cont = subs.add_parser("continue", help="New Bob run that finishes an aborted job "
                           "(spends; reduced prompt, chain limits)")
    cont.add_argument("job_id")
    cont.add_argument("--max-cost", type=float, help="This run's cap (cut to the chain's remainder)")
    cont.add_argument("--max-turns", type=int)
    cont.add_argument("--timeout", type=float, dest="timeout_seconds")
    cont.add_argument("--chain-max-cost", type=float,
                      help="Only for jobs whose task lacks it, or to lower it")
    cont.add_argument("--max-continuations", type=int,
                      help="Only for jobs whose task lacks it, or to lower it")
    cont.add_argument("--force", action="store_true",
                      help="Continue even if the checks already pass on the aborted patch")
    args = p.parse_args()
    try:
        cfg = load_config(args.config)
        if args.command == "doctor":
            report = doctor(cfg, os.environ)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if report["status"] in USER_ACTION:
                return 3
            return 0 if report["status"] == "ok" else 1
        if args.command == "modes":
            print(json.dumps(list_modes(args.repo), ensure_ascii=False, indent=2))
            return 0
        if args.command == "verify":
            result = verify_job(cfg, args.job_id, args.keep_worktree)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            # Never 0: an aborted job is not integrable automatically, even green.
            return 1
        if args.command == "run":
            result = run_task(cfg, read_json(args.task))
        elif args.command == "continue":
            result = continue_job(cfg, args.job_id, {
                "max_cost": args.max_cost, "max_turns": args.max_turns,
                "timeout_seconds": args.timeout_seconds,
                "chain_max_cost": args.chain_max_cost,
                "max_continuations": args.max_continuations, "force": args.force or None})
        else:
            if len(args.job_id) != 32 or any(c not in "0123456789abcdef" for c in args.job_id):
                raise ValueError("Invalid job_id")
            result = read_json(Path(cfg["state_dir"]) / args.job_id / "result.json")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result["status"] in USER_ACTION:
            return 3
        return 0 if result["status"] in ("checks_passed", "completed_unverified") else 1
    except Exception as exc:
        progress("Encargo rechazado · consulta el motivo en el JSON de stdout")
        print(json.dumps({"status": "rejected", "error": str(exc)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
