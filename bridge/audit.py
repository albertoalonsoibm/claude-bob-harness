#!/usr/bin/env python3
"""Weekly audit of Claude -> Bob delegations. Reads job folders and, if
available, Bob's own task store and logs; writes a classified Markdown report.

Usage:
  python3 audit.py --state-dir ~/.local/state/claude-bob-bridge \
                   [--bob-home ~/.bob] [--days 7] [--out FILE]

No dependencies. Read-only: result.json/task.json of each job, a temporary copy
of ~/.bob/db/bob.db and ~/.bob/logs/shell/*.log. Never reads .env, credential
files or tool outputs beyond tool names, permissions and error flags.
"""
import argparse
import datetime as dt
import json
import shutil
import sqlite3
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

VERIFIED = {"checks_passed"}
UNVERIFIED = {"completed_unverified"}
POLICY = {"workspace_policy_failed", "checks_modified_workspace"}
FAILED = {"execution_failed", "timeout", "adapter_failed", "cancelled", "unreadable"}
NESTED = {"nested_session_refused"}
AUTH = {"auth_failed", "license_required", "team_id_required"}
# Bob Shell's own words, for jobs recorded before the adapter classified them.
AUTH_MARKERS = ("Invalid or expired API key", "Bob API key is required",
                "license agreement is required", "Team ID is required")
EXPIRY_WARN_DAYS = 14
STALE_CHECK_DAYS = 7


# ---------- bridge jobs ----------

def load_jobs(state):
    jobs = []
    for res in Path(state).glob("*/result.json"):
        task_file = res.parent / "task.json"
        try:
            r = json.loads(res.read_text())
        except (OSError, ValueError):
            r = {"job_id": res.parent.name, "status": "unreadable"}
        try:
            r["_task"] = json.loads(task_file.read_text()) if task_file.exists() else {}
        except (OSError, ValueError):
            r["_task"] = {}
        when = None
        if r.get("started_at"):
            try:
                when = dt.datetime.strptime(r["started_at"], "%Y-%m-%dT%H:%M:%S%z").replace(tzinfo=None)
            except ValueError:
                pass
        ref = task_file if task_file.exists() else res
        r["_when"] = when or dt.datetime.fromtimestamp(ref.stat().st_mtime)
        r["_dir"] = res.parent
        jobs.append(r)
    return sorted(jobs, key=lambda j: j["_when"])


def bob_task_id(job):
    return ((job.get("bob") or {}).get("stats") or {}).get("task_id")


# ---------- Bob's task store and logs ----------

def load_bob_store(bob_home):
    """task_id -> {model, mode, available, calls[]} from a temp copy of bob.db."""
    db = Path(bob_home) / "db" / "bob.db"
    if not db.exists():
        return None, "bob.db no encontrado"
    tmp = Path(tempfile.mkdtemp(prefix="bobaudit-"))
    try:
        for suffix in ("", "-wal", "-shm"):
            src = db.with_name(db.name + suffix)
            if src.exists():
                shutil.copy2(src, tmp / src.name)
        con = sqlite3.connect(tmp / db.name)
        store = {}
        for tid, env, costs in con.execute("select id, env, costs from tasks"):
            info = {"model": None, "mode": None, "available": [], "calls": []}
            try:
                e = json.loads(env or "{}")
                info["mode"] = e.get("modeId")
                m = e.get("model")
                if isinstance(m, str):
                    m = json.loads(m.replace("'", '"')) if m.startswith("{") else {"id": m}
                info["model"] = (m or {}).get("id") if isinstance(m, dict) else None
            except (ValueError, TypeError):
                pass
            store[tid] = info
        for tid, role, data in con.execute(
                "select task_id, role, data from messages order by created_at"):
            info = store.get(tid)
            if info is None:
                continue
            try:
                d = json.loads(data)
            except ValueError:
                continue
            if role == "user" and d.get("availableTools") and not info["available"]:
                info["available"] = [t.get("name") if isinstance(t, dict) else str(t)
                                     for t in d["availableTools"]]
            if role == "tool" and isinstance(d.get("toolUsage"), dict):
                u = d["toolUsage"]
                sig = u.get("signature") or {}
                name = sig.get("name") or "?"
                call = {"name": name, "permission": u.get("permission") or "?",
                        "error": bool(sig.get("isError"))}
                args = sig.get("arguments") or {}
                if name == "use_skill" and isinstance(args, dict):
                    call["skill"] = args.get("skill") or args.get("name") or args.get("skill_name")
                if name.startswith("mcp__"):
                    call["mcp_server"] = name.split("__")[1] if name.count("__") >= 2 else "?"
                info["calls"].append(call)
        con.close()
        return store, None
    except sqlite3.Error as exc:
        return None, f"bob.db ilegible: {exc}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def load_bob_logs(bob_home):
    """task_id -> {mode_groups, mode_scope, mcp_connected, mcp_failed, mcp_tools}."""
    out = {}
    for log in sorted((Path(bob_home) / "logs" / "shell").glob("bob-shell-*.log")):
        tid, info = None, {"mcp_connected": set(), "mcp_failed": set(), "mcp_tools": 0,
                           "mode_groups": None, "mode_scope": None, "log": log.name}
        for line in log.read_text(errors="replace").splitlines():
            try:
                o = json.loads(line)
            except ValueError:
                continue
            msg, data = o.get("msg", ""), o.get("data")
            data = data if isinstance(data, dict) else {}
            if msg == "Run context initialized":
                tid = data.get("taskId")
                mode = data.get("mode") or {}
                info["mode_groups"] = mode.get("groups")
                info["mode_scope"] = mode.get("scope")
            elif "Session connected" in msg and data.get("serverName"):
                info["mcp_connected"].add(data["serverName"])
            elif ("Session failed to start" in msg or "Max reconnect" in msg) and "]" in msg:
                info["mcp_failed"].add(msg.split("][")[-1].split("]")[0])
            elif "Loaded tools from server" in msg:
                info["mcp_tools"] += int(data.get("toolCount") or 0)
        if tid:
            info["mcp_failed"] -= info["mcp_connected"]
            out[tid] = info
    return out


# ---------- classification ----------

def lines_changed(stat):
    if not stat:
        return 0
    n = 0
    for part in stat.strip().splitlines()[-1].split(","):
        part = part.strip()
        if "insertion" in part or "deletion" in part:
            n += int(part.split()[0])
    return n


def files_changed(stat):
    if not stat:
        return []
    return [l.split("|")[0].strip() for l in stat.strip().splitlines()[:-1] if "|" in l]


def classify(job):
    s = job.get("status")
    diff = bool(job.get("diff_stat"))
    if s in VERIFIED:
        return "Verificado por checks", "Revisar diff e integrar a mano"
    if s in UNVERIFIED and not diff:
        return "Análisis sin cambios", "Leer la respuesta de Bob; nada que integrar"
    if s in UNVERIFIED:
        return "Cambios sin verificar", "Revisión humana del patch antes de integrar"
    if s in POLICY:
        return "Incidencia de política", "No integrar; revisar policy_error"
    if s == "validation_failed":
        return "Checks en rojo", "No integrar; revisar logs de checks"
    if s in AUTH or any(m in str(job.get("stderr_tail", "")) for m in AUTH_MARKERS):
        return ("No ejecutado: API key o licencia de Bob",
                "Acción del usuario: renovar la clave o aceptar la licencia; `delegate doctor`")
    if s in NESTED or "Nested session not allowed" in str(job.get("stderr_tail", "")):
        return "No ejecutado: sesión de Bob anidada", "Relanzar desde un terminal fuera de Bob"
    if s in FAILED:
        return "Fallido", "Ver error/aborted_by y decidir si se reformula"
    return f"Otro ({s})", "Revisar result.json"


def enrich(job, store, logs):
    tid = bob_task_id(job)
    job["_bob"] = (store or {}).get(tid) if tid else None
    job["_log"] = (logs or {}).get(tid) if tid else None
    alerts = []
    jid = (job.get("job_id") or "?")[:8]
    s = job.get("status")
    if s in POLICY:
        alerts.append(f"**{s}**: {job.get('policy_error', '')}")
    if job.get("aborted_by"):
        alerts.append("truncado por Bob: " + "; ".join(job["aborted_by"])[:200])
    if s == "adapter_failed":
        alerts.append("fallo del adaptador: " + str(job.get("error", ""))[:200])
    if s == "timeout":
        alerts.append(f"timeout tras {job.get('elapsed_seconds')} s")
    if s in AUTH:
        alerts.append(f"**{s}**: " + str(job.get("policy_error", ""))[:200])
    if (job.get("mode_info") or {}).get("mode_warning"):
        alerts.append("modo definido dentro del repo (contenido no confiable)")
    if job.get("worktree_created") and (job["_dir"] / "worktree").exists():
        alerts.append(f"worktree sin retirar (rama `{job.get('branch')}`)")
    if (job.get("mode_info") or {}).get("expects_changes") and s in UNVERIFIED and not job.get("checks"):
        alerts.append("modo con edición sin checks registrados: cambio sin validar")
    b, lg = job["_bob"], job["_log"]
    if b:
        groups = set((lg or {}).get("mode_groups") or [])
        used = {c["permission"] for c in b["calls"]}
        extra = sorted(p for p in used - groups if p not in ("?",)) if groups else []
        if extra:
            alerts.append(f"usó permisos no declarados por el modo: {', '.join(extra)}")
        WRITE = ("create", "update", "delete", "checkin", "checkout", "cancel_",
                 "file_document", "unfile", "add_object", "remove", "set_", "send", "post")
        ext = sorted({c["name"] for c in b["calls"]
                      if c.get("mcp_server") and any(k in c["name"] for k in WRITE)})
        if ext:
            alerts.append("**acción MCP con efecto externo**: " + ", ".join(ext))
        avail_w = [t for t in b["available"] if str(t).startswith("mcp__")
                   and any(k in str(t) for k in WRITE)]
        if avail_w and not (job.get("mode_info") or {}).get("expects_changes", True):
            job["_note_mcp_write"] = len(avail_w)
        errs = sum(1 for c in b["calls"] if c["error"])
        if errs:
            alerts.append(f"{errs} llamadas a herramientas con error")
    if "--disable-mcp" in (job.get("bob_flags") or []):
        alerts.append("MCP desactivado por el bridge en este encargo (--disable-mcp)")
    if lg and lg["mcp_failed"]:
        alerts.append("MCP sin conectar: " + ", ".join(sorted(lg["mcp_failed"])))
    if tid and store is not None and not b:
        alerts.append("sin registro en bob.db: no hay detalle de herramientas")
    job["_alerts"] = alerts
    job["_class"], job["_action"] = classify(job)
    return job


# ---------- credential status ----------

def load_auth_status(state):
    """Last non-secret preflight/doctor snapshot written by the bridge."""
    try:
        return json.loads((Path(state) / "auth-status.json").read_text())
    except (OSError, ValueError):
        return None


def auth_section(snap, jobs, now):
    """Markdown lines on the API key and licence. Never needs the key itself:
    it reads what the bridge's last preflight or `delegate doctor` recorded."""
    out = ["## Estado de la API key de Bob"]
    blocked = [j for j in jobs if j.get("_class", "").startswith("No ejecutado: API key")]
    if blocked:
        origins = sorted({str(j.get("origin") or "sin registrar") for j in blocked})
        out.append(f"- **{len(blocked)} encargos bloqueados por clave/licencia** desde "
                   f"{len(origins)} orígenes distintos: " + "; ".join(origins))
    if not snap:
        out.append("- Sin comprobación registrada: ejecuta `delegate doctor`.")
        return out + [""]
    when = None
    try:
        when = dt.datetime.strptime(snap.get("checked_at", ""), "%Y-%m-%dT%H:%M:%S%z").replace(tzinfo=None)
    except ValueError:
        pass
    status = snap.get("status")
    line = f"- Última comprobación: {when:%Y-%m-%d %H:%M} · " if when else "- Última comprobación: ? · "
    line += f"estado `{status}` · origen de la clave `{snap.get('key_source', '?')}`"
    if snap.get("http_status") is not None:
        line += f" · HTTP {snap['http_status']}"
    out.append(line)
    if status not in ("ok", "unverified"):
        out.append(f"- **ALERTA:** {snap.get('message', status)}")
        if snap.get("detail"):
            out.append(f"- Respuesta del gateway: `{str(snap['detail']).strip()[:200]}`")
    if when and (now - when).days >= STALE_CHECK_DAYS:
        out.append(f"- Comprobación con más de {STALE_CHECK_DAYS} días: ejecuta `delegate doctor`.")
    for e in snap.get("instance_expiry") or []:
        d = e.get("days_left")
        if isinstance(d, (int, float)) and when:
            d = d - (now - when).total_seconds() / 86400
        if isinstance(d, (int, float)) and d < EXPIRY_WARN_DAYS:
            out.append(f"- **AVISO de caducidad:** la instancia Bob ({e.get('plan')}) caduca el "
                       f"{e.get('expires_at')} (≈{d:.0f} días). Renueva antes de que se paren "
                       "todas las sesiones.")
    out.append("- La caducidad de la propia API key no la expone el gateway; la de la "
               "instancia sí (`expires_at`) y es la que se vigila aquí.")
    return out + [""]


# ---------- report ----------

def money(x):
    return f"{x:.3f}" if isinstance(x, (int, float)) else "—"


def report(jobs, all_jobs, days, now, bob_note, auth=None):
    out = []
    w = out.append
    since = now - dt.timedelta(days=days)
    w("# Auditoría de delegación Claude → IBM Bob")
    w(f"Periodo: {since:%Y-%m-%d} → {now:%Y-%m-%d} ({days} días) · generado "
      f"{now:%Y-%m-%d %H:%M} (reloj del sistema que ejecuta la auditoría)")
    w(f"Fuentes: resultados del bridge · {bob_note}\n")
    out.extend(auth_section(auth, jobs, now))

    w("## Resumen")
    if not jobs:
        last = all_jobs[-1]["_when"] if all_jobs else None
        w(f"- **Sin encargos delegados en el periodo.** Histórico: {len(all_jobs)}"
          + (f"; último el {last:%Y-%m-%d}." if last else "."))
        return "\n".join(out) + "\n"
    cls = Counter(j["_class"] for j in jobs)
    w(f"- Encargos: **{len(jobs)}** · " + " · ".join(f"{k}: {v}" for k, v in cls.most_common()))
    w(f"- Coste Bob: **{money(sum(j.get('bob_cost') or 0 for j in jobs))}** "
      "(`session_costs`; unidad sin confirmar)")
    el = [j.get("elapsed_seconds") or 0 for j in jobs]
    w(f"- Duración total {sum(el)/60:.1f} min · media {sum(el)/len(el):.0f} s · "
      f"líneas cambiadas {sum(lines_changed(j.get('diff_stat')) for j in jobs)}")
    w(f"- Encargos con alertas: **{sum(1 for j in jobs if j['_alerts'])}**")
    w(f"- Histórico total: {len(all_jobs)} encargos · coste "
      f"{money(sum(j.get('bob_cost') or 0 for j in all_jobs))}\n")

    def table(title, key, cols=("Encargos", "Coste")):
        w(f"## {title}")
        w("| Valor | Encargos | Coste | Con alertas |")
        w("|---|---|---|---|")
        g = defaultdict(list)
        for j in jobs:
            g[key(j)].append(j)
        for k, js in sorted(g.items(), key=lambda kv: -len(kv[1])):
            w(f"| {k} | {len(js)} | {money(sum(x.get('bob_cost') or 0 for x in js))} | "
              f"{sum(1 for x in js if x['_alerts'])} |")
        w("")

    table("Clasificación", lambda j: j["_class"])
    table("Por modo", lambda j: f"{j.get('mode')} ({(j.get('_log') or {}).get('mode_scope') or (j.get('mode_info') or {}).get('mode_scope', '?')})")
    table("Por repositorio", lambda j: Path(j.get("repo") or "?").name)
    table("Por origen", lambda j: j.get("origin") or "sin registrar")

    with_store = [j for j in jobs if j.get("_bob")]
    w("## Herramientas usadas por Bob")
    if not with_store:
        w("- Sin datos de bob.db para estos encargos.\n")
    else:
        calls = Counter()
        perms = {}
        errs = Counter()
        for j in with_store:
            for c in j["_bob"]["calls"]:
                calls[c["name"]] += 1
                perms[c["name"]] = c["permission"]
                errs[c["name"]] += c["error"]
        w("| Herramienta | Permiso | Llamadas | Errores |")
        w("|---|---|---|---|")
        for name, n in calls.most_common():
            w(f"| `{name}` | {perms[name]} | {n} | {errs[name]} |")
        w("")
        skills = Counter(c.get("skill") for j in with_store for c in j["_bob"]["calls"] if c["name"] == "use_skill")
        mcp = Counter(c["name"] for j in with_store for c in j["_bob"]["calls"] if c.get("mcp_server"))
        w("**Skills invocadas:** " + (", ".join(f"`{k}` ({v})" for k, v in skills.items()) or "ninguna"))
        w("")
        w("**Herramientas MCP invocadas:** " + (", ".join(f"`{k}` ({v})" for k, v in mcp.items()) or "ninguna"))
        w("")
        models = Counter(j["_bob"].get("model") or "?" for j in with_store)
        w("**Modelo de Bob:** " + ", ".join(f"`{k}` ({v})" for k, v in models.items()))
        w("")
    logged = [j for j in jobs if j.get("_log")]
    if logged:
        ok, bad = Counter(), Counter()
        for j in logged:
            ok.update(j["_log"]["mcp_connected"])
            bad.update(j["_log"]["mcp_failed"])
        w("## Servidores MCP en los encargos")
        w("| Servidor | Conectado | Sin conectar |")
        w("|---|---|---|")
        for srv in sorted(set(ok) | set(bad)):
            w(f"| {srv} | {ok[srv]} | {bad[srv]} |")
        w("")

    w("## Alertas")
    al = [(j, a) for j in jobs for a in j["_alerts"]]
    w("\n".join(f"- `{(j.get('job_id') or '?')[:8]}` {a}" for j, a in al) if al else "- Ninguna")
    w("")

    w("## Revisión por encargo")
    for j in jobs:
        jid = (j.get("job_id") or "?")[:8]
        obj = " ".join(((j.get("_task") or {}).get("objective") or "").split())
        w(f"### `{jid}` · {j['_when']:%Y-%m-%d %H:%M} · {Path(j.get('repo') or '?').name}")
        w(f"- **Clasificación:** {j['_class']} → {j['_action']}")
        w(f"- **Estado bridge:** `{j.get('status')}` · coste {money(j.get('bob_cost'))} · "
          f"{j.get('elapsed_seconds') or '—'} s · origen `{j.get('origin') or 'sin registrar'}`")
        lg, b = j.get("_log") or {}, j.get("_bob")
        groups = lg.get("mode_groups") or (j.get("mode_info") or {}).get("mode_groups")
        w(f"- **Modo:** `{j.get('mode')}` · grupos efectivos: "
          f"{', '.join(groups) if groups else 'no disponibles'}")
        if b:
            avail = b["available"]
            n_mcp = sum(1 for t in avail if str(t).startswith("mcp__"))
            used = Counter(c["name"] for c in b["calls"])
            w(f"- **Herramientas:** {len(avail)} disponibles ({n_mcp} MCP) · usadas: "
              + (", ".join(f"`{k}`×{v}" for k, v in used.items()) or "ninguna"))
            if j.get("_note_mcp_write"):
                w(f"- **Nota:** modo sin edición pero con {j['_note_mcp_write']} herramientas MCP "
                  "que escriben o borran en sistemas externos disponibles (no usadas)")
        if lg:
            w(f"- **MCP:** conectados {', '.join(sorted(lg['mcp_connected'])) or 'ninguno'}"
              + (f" · sin conectar {', '.join(sorted(lg['mcp_failed']))}" if lg['mcp_failed'] else ""))
        fc = files_changed(j.get("diff_stat"))
        w(f"- **Cambios:** {lines_changed(j.get('diff_stat'))} líneas"
          + (f" en {', '.join(fc[:8])}" if fc else ""))
        if j.get("checks"):
            w("- **Checks:** " + ", ".join(
                f"{c.get('name')}={'OK' if c.get('exit_code') == 0 and not c.get('timed_out') else 'FALLO'}"
                for c in j["checks"]))
        w(f"- **Encargo:** {obj[:240]}")
        if j["_alerts"]:
            w("- **Alertas:** " + " · ".join(j["_alerts"]))
        w("")
    return "\n".join(out) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--state-dir", default="~/.local/state/claude-bob-bridge")
    p.add_argument("--bob-home", default="~/.bob")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--out")
    a = p.parse_args()
    now = dt.datetime.now()
    all_jobs = load_jobs(Path(a.state_dir).expanduser())
    jobs = [j for j in all_jobs if j["_when"] >= now - dt.timedelta(days=a.days)]
    bob_home = Path(a.bob_home).expanduser()
    store, err = load_bob_store(bob_home) if bob_home.exists() else (None, "~/.bob no disponible")
    logs = load_bob_logs(bob_home) if bob_home.exists() else {}
    note = (f"bob.db ({len(store)} tareas) y {len(logs)} logs de Bob Shell" if store is not None
            else f"sin datos de Bob ({err})")
    for j in all_jobs:
        enrich(j, store, logs)
    md = report(jobs, all_jobs, a.days, now, note,
                load_auth_status(Path(a.state_dir).expanduser()))
    if a.out:
        Path(a.out).write_text(md)
    print(md)


if __name__ == "__main__":
    main()
