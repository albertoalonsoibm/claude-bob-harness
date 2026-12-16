# Validación — 16 diciembre 2026: el Llavero cortaba la clave

## Motivo

Una compañera recibía 401 en headless con la clave en el Llavero, mientras el IDE y el modo
interactivo funcionaban. Con la clave en un `.env` también funcionó.

## Hechos medidos (valores ficticios, llavero temporal)

| Escritos en `security add-generic-password … -w` | Guardados | Código de salida |
|---|---|---|
| 100 | 100 | 0 |
| 127 | 127 | 0 |
| 128 | 128 | 0 |
| 129 | **128** | 0 |
| 151 | **128** | 0 |

El campo que pide la clave por teclado la recorta a 128 caracteres sin avisar. La clave
General validada mide 151. La clave que dio 401 desde el Llavero el 11-dic encaja con este
corte; no se puede confirmar, porque aquella entrada se borró.

Bob Shell 2.1.0 (bundle): `bob run` exige `BOB_API_KEY` y no usa la sesión SSO; el modo
interactivo sí puede usarla. Por eso uno funcionaba y el otro no.

## Corrección

- `guardar-clave`: pide la clave sin mostrarla, la pasa a `security -i` por la entrada
  estándar y compara lo guardado con lo pegado.
- `doctor` y el preflight avisan si la clave del Llavero mide justo 128 caracteres.
- Corregidos los README, la guía y la skill, que daban el comando que corta.

1 prueba nueva, 112 en total, PASS. `guardar-clave` se probó con claves ficticias de 100,
129, 151 y 400 caracteres: idénticas al leerlas y sin aparecer en pantalla. Si lo pegado está
vacío o tiene comillas o espacios, o se pulsa Ctrl-C, conserva la clave anterior.
No probado con una clave real.

---

# Validación — 14 diciembre 2026 (tarde): gateway, región y claves rechazadas

## Motivo

Compañeros que instalaron la skill y el bridge reciben 401 en `delegate doctor`. Su sesión
de Claude sugirió que la instancia podía estar en otra región.

## Hechos medidos (sin gasto)

- Existen gateways regionales: `api.us-east`, `api.eu-de` y `api.jp-tok` `.bob.ibm.com`
  (responden 401 sin clave), con webs `eu-de.bob.ibm.com` y `jp-tok.bob.ibm.com` además de
  `bob.ibm.com`. `ca-tor`, `br-sao`, `eu-es`, `eu-gb`, `us-south`, `au-syd` y otros no
  resuelven. Puede haber más.
- Bob Shell 2.1.0 (bundle): `gatewayUrl = --gateway-url ?? BOB_GATEWAY_URL ?? settings.gatewayUrl ?? us-east`.
- La clave General de us-east es aceptada en `/admin/v1/profile` por los tres gateways
  (`delegate doctor` con `BOB_GATEWAY_URL` apuntando a eu-de y a jp-tok: HTTP 200). Así que
  **un 401 en el perfil no se explica por la región**.
- Una clave inválida da en los tres:
  `{"error":"unauthorized","message":"API Key verification failed: Invalid or expired API Key"}`.

## Fallo encontrado y corregido

`gateway_url` en config.json solo cambiaba el preflight: Bob no lo recibía y seguía en
us-east. Ahora el adaptador resuelve el gateway en el mismo orden que Bob (añadiendo
`gatewayUrl` de los ajustes de Bob, de donde lee solo esa clave) y se lo pasa a Bob como
`BOB_GATEWAY_URL`.

## Diagnóstico nuevo

`key_shape` en el preflight y en `doctor`: longitud y presencia de espacios, comillas o
caracteres no ASCII, nunca el valor. Si algo es sospechoso, un aviso en `warnings`. La clave
General validada mide 151 caracteres.

Descartado: buscar la región de la clave probando los otros gateways. Además de enviar la
clave a más hosts, con perfiles aceptados en todas las regiones no aporta nada.

5 pruebas nuevas, 111 en total, PASS.

---

# Validación — 14 diciembre 2026: Bob Shell 2.1.0

Bob Shell **2.1.0** es la última versión publicada en npm (`@ibm/bob`, `dist-tags.latest`,
publicada el 9-nov-2026). El paquete cambió de nombre: antes era `bobshell`, ahora
`@ibm/bob`; el binario sigue siendo `bob`.

## Análisis estático del bundle (`dist/bob.js`), sin gasto

| Lo que usa el adaptador | En 2.1.0 |
|---|---|
| Los 11 flags de `bob run` | Presentes (`delegate doctor`: `run_flags_missing: []`). Nuevos y no usados: `--command-security`, `--config-dir`, `--log-level` |
| Objeto final `{"type":"result","status":"success","stats":{…,"session_costs","max_cost","tool_calls"},"last_message":…}` | Igual. **Cambio:** `last_message` es `null` si el agente no dejó mensaje |
| Diagnóstico al agotar turnos: «The task reached the maximum of N turns.» | Igual, `severity: "error"` |
| Diagnóstico al agotar coste: «The task reached the cost limit of X (spent: Y).» | Igual, `severity: "error"` |
| «Nested session not allowed», «Invalid or expired API key», «Bob API key is required», «license agreement is required», «agree to the license», «Team ID is required» | Presentes |
| `BOBSHELL_API_KEY` y `BOB_API_KEY` distintas → se niega a arrancar | Igual |
| Gateway `https://api.us-east.bob.ibm.com`, `/admin/v1` + `/profile`, `/inference/v1` + `/model/info`, cabecera `apikey <clave>` | Igual |
| Grupos de herramientas | Las listas de grupos del bundle no traen nombres nuevos respecto a `BOB_TOOL_GROUPS` |
| Rutas de `custom_modes.yaml` (`~/.bob/settings`, `plugins/*`, workspace) | Iguales |

## Encargos reales (14-dic, repo desechable de un commit, modos globales sin MCP)

| Encargo | Modo | Topes | Resultado | Coste |
|---|---|---|---|---|
| Crear `test_calc.py` | `test-engineer` | 25 vueltas, 0,5 | `completed_unverified`, exit 0, 5 llamadas a herramientas, 22 s. Patch con un archivo nuevo; `git apply --check` OK; los 3 tests pasan al ejecutarlos aparte | 0,409 |
| Revisión con 2 vueltas a propósito | `code-reviewer` | 2 vueltas, 0,3 | `execution_failed`, `aborted_by: ["The task reached the maximum of 2 turns."]`, `bob.status: success`, exit 0 | 0,146 |

`delegate doctor`: `bob_version: 2.1.0`, flags completos, clave `ok`. stderr solo trae el
`ExperimentalWarning` de SQLite de Node, como en 2.0.5.

No probado con gasto: el corte por coste (mismo mecanismo y mensaje en el bundle; cubierto
con Bob simulado) y `--resume`.

## Cambios en el adaptador

- `BOB_VERIFIED` incluye `2.1.0`: `delegate doctor` deja de avisar.
- `bob_response` es `""` cuando `last_message` llega `null`.
- 3 pruebas nuevas: `last_message` nulo, corte por coste con el mensaje de 2.1.0, y `doctor`
  con 2.1.0 y aviso de SQLite en stderr. **106 pruebas unitarias PASS.**

---

# Validación — 11 diciembre 2026 (tarde): recuperar encargos cortados por límite

## Problema

En la comparativa A/B/C, los brazos con Bob (`af3d37e7`, `0fc42a41`, repo real de pruebas,
mismo commit base) acabaron `execution_failed` con `aborted_by` «cost limit of 2.00 (spent: 2.10 / 2.03)».
Su patch pasaba la batería de aceptación (30/30), pero el bridge no ejecuta checks tras un corte y
el encargo no se podía integrar.

## Qué se añadió (detalle en README, «Recuperar encargos que Bob corta por límite»)

- `delegate verify <job_id>`: patch sellado sobre `base_commit` en un worktree nuevo, checks
  registrados y estado propio (`aborted_checks_passed`, `aborted_validation_failed`,
  `aborted_checks_modified_workspace`, `aborted_unverified`, `aborted_patch_failed`). Siempre
  exit 1 y `integrable: false`. Coste de Bob 0.
- `delegate continue <job_id>`: un encargo nuevo desde `base_commit` con el patch del padre
  aplicado y un prompt reducido. Su patch es acumulado, `increment.patch` muestra solo su parte
  y los topes de cadena (`max_continuations`, `chain_max_cost`) se suman en el bridge. Si los
  checks ya pasan, `continuation_not_needed` sin lanzar Bob.
- Copias previas: `bridge.py.pre-continue`, `tests/test_bridge.py.pre-continue`,
  `README.md.pre-continue`, `VALIDATION.md.pre-continue`, `delegate.pre-continue`.
- `config.json` no se ha tocado. Los techos de cadena admiten `limits.max_continuations` y
  `limits.chain_max_cost` si el usuario quiere fijarlos; sin ellos, 3 y `2 × limits.max_cost`.

## Pruebas (Bob simulado, sin red ni gasto)

74 previas + 29 nuevas (`RecoveryTests`):

- **verify:** no lanza Bob (contador de lanzamientos), árbol idéntico al sellado, worktree y
  rama retirados, `status` del padre intacto, no crea encargo de primer nivel, checks en rojo
  con su salida, sin checks, efectos de checks aislados, patch corrupto, `--keep-worktree`,
  numeración de verificaciones, rechazo de encargos no abortados y de un `job_id` con `../`,
  y exit 1 en `main`.
- **continue:** el patch del padre está aplicado cuando arranca Bob. El patch es acumulado
  (incluye `part1` y `part2`, aplica con `git apply --check` sobre la base) y el incremento
  lleva solo `part2`. Enlaces padre e hijos y coste acumulado (2,1 + 0,4 = 2,5).
- **prompt reducido:** objetivo, aceptación, archivos, check fallido con su salida, motivo del
  corte y cola de la última respuesta; no su comienzo; menos de 6000 caracteres.
- **cadena:** `continuation_not_needed` y `--force`; reutiliza la verificación existente;
  `max_continuations` por defecto 1, también contra el abanico desde la raíz; segunda
  continuación acumulada (índice 2, 2,6 → 2,9); `max_cost` recortado a lo que queda de
  `chain_max_cost`; presupuesto agotado; tope por defecto en encargos antiguos; opciones que
  solo bajan; validación al lanzar; `max_continuations: 0`.
- **guardas:** continuación desde `validation_failed`, rechazo de encargos completos o sin
  cambios, source sucio, source avanzado (la base no cambia y se registra `source_head`),
  `chain.lock` vivo bloquea y uno huérfano se recupera, y patch del padre que no aplica
  (`patch_apply_failed`, coste 0, no consume continuación). Opciones por CLI.

### Real (coste de Bob 0, 11-dic 09:59)

`delegate verify` sobre los dos encargos de A/B/C:

- `af3d37e7`: `aborted_checks_passed`; `normalize_tests` 157 passed y `full_suite` 249 passed;
  árbol idéntico al sellado; 6,3 s.
- `0fc42a41`: `aborted_checks_passed`; 81 y 173 passed; árbol idéntico; 6,0 s.

En ambos, sin efectos de los checks, worktree y rama retirados, y el source limpio en
`5027802`.

Resultado: `verify` sobre los dos encargos devolvió `aborted_checks_passed`, con coste 0.

## `bob run --resume <task_id>` en 2.0.7: análisis del bundle, sin gasto

Fuente: `/opt/homebrew/lib/node_modules/bobshell/dist/bob.js` (2.0.7, commit e1a2a9f87), más
una lectura de solo lectura de `~/.bob/db/bob.db`.

| Pregunta | Respuesta | Evidencia |
|---|---|---|
| ¿Existe sin interfaz? | Sí, por código | `bob run` acepta `resume` (esquema zod del comando `run`); `runTaskManagerTurn` reemite los mensajes previos y llama a `submitTurn(rootTaskId, {userMessage: prompt})`. El prompt sigue siendo obligatorio |
| ¿Dónde está el task? | `~/.bob/db/bob.db`, tabla `tasks` + `messages` | Brazo B `250a855b…`: 44 mensajes (487 KB), `costs: {cost: 2.103076, contextTokens: 73656}`, `last_error` MaxCostReachedError. Brazo C `c1f04bdb…`: 43 mensajes, 2.0327, 69077 tokens |
| ¿Arrastra el contexto completo? | **Sí** | `fromSerializable` restaura `messages` íntegros; el primer turno reenvía ~74k tokens (≈0,15 a 2/Mtok) frente a C0 de 26–45k de un encargo nuevo |
| ¿Arrastra el gasto? | **Sí** | `fromSerializable` restaura `costs`; el corte es `costs.cost >= maxCost` tras cada turno. Con `--max-cost 2` y 2,10 ya gastado, corta tras el primer turno |
| ¿Y los turnos? | Empiezan de cero | `turnCount` no se serializa |
| ¿Sirve con los worktrees del bridge? | No tal cual | `Task … does not belong to <workspace>` si `--workspace` no coincide con el del task, y el bridge retira los worktrees |

Conclusión: `--resume` necesitaría el mismo path de worktree y un `--max-cost` superior al gasto
ya acumulado, es decir, por encima del techo de 2 de `config.json`. Además, cada turno sería más
caro que en `continue`. No integrado. Prueba real pendiente de aprobación: un turno, unos 0,15–0,2.

Dato lateral: el `last_error` persistido dice «cost limit of 2.00 **Bobcoins**». Es un texto de
la interfaz de Bob y no resuelve por sí solo la unidad facturada.

---

# Validación — 11 diciembre 2026: Bob Shell 2.0.7 y la API key

## Incidente

Desde las 06:14 del 11-dic, cuatro encargos de dos sesiones de Claude en paralelo
(`e8d9736b`, `1f7eebea`, `dbecd0df`, `2291d235`) salieron como `execution_failed` genérico
tras 12–20 s, sin coste y con worktree creado y retirado. Los tres primeros con
«A license agreement is required»; el último, con `--accept-license`, con
«Request Failed. Invalid or expired API key.».

## Diagnóstico, con evidencia

| Hipótesis | Veredicto | Evidencia |
|---|---|---|
| Cambio de 2.0.7 | **Descartada** | npm instaló `bobshell@2.0.7` el 1-dic 12:29 (`~/.npm/_logs`); el encargo `b5c321ff` del 1-dic 12:32 funcionó con ese binario (`/profile` 200, coste 0,2387). `bob run --help` de 2.0.7 tiene los 11 flags que usa el adaptador |
| Licencia como causa | **Síntoma, no causa** | Bob exige `licenseConsent` solo si no puede confirmar que el perfil es interno; con la clave rechazada `/profile` da 401 y no lo sabe. Todos los encargos de hoy registran 401 en `/admin/v1/profile` (10–28 por encargo en `~/.bob/logs/shell`). El de las 06:16 con `--accept-license` guardó `licenseConsent: true` en `~/.bob/settings/settings.json` (mtime 06:16:48) |
| Clave de otro equipo / `team_id` | **Descartada** | Una clave general con varios equipos no da 401: Bob pide `--team-id`. Sin `team_id` funcionó el 1-dic |
| Caducidad | **No es lo que dice el gateway** | Respuesta literal de `delegate doctor`: `API Key verification failed: API Key revoked or access denied` (HTTP 401) |
| Revocación o pérdida de acceso | **Causa** | Misma respuesta. Clave en `.env` del bridge sin cambios desde el 2-oct (mtime); funcionaba el 1-dic |
| Origen equivocado de la clave | **Descartada** | La sesión de Claude no hereda `BOB_API_KEY`; `delegate` la cargaba solo de `.env` (`key_source: dotenv`). Bob 2.0.7 lee `BOB_API_KEY` o `BOBSHELL_API_KEY` del entorno, nada más; `auth-secrets.json` es para el login SSO interactivo y no interviene con API key |

Revocación frente a pérdida de acceso a la instancia no se distingue desde fuera: lo dice
la consola de Bob del usuario.

## Cómo autentica Bob 2.0.7 (bundle `dist/bob.js` + logs)

- Cabecera `Authorization: apikey <BOB_API_KEY>` (+ `x-team-id` si hay `--team-id`).
- Al arrancar: `GET https://api.us-east.bob.ibm.com/admin/v1/profile`, con reintentos
  (de ahí los 12–20 s). Un 401/403 o un cuerpo con «invalid/expired/revoked api» se muestra
  como «Invalid or expired API key».
- El perfil lista instancias y equipos con `is_internal`, `plan_name` y `expires_at` de la
  instancia. La caducidad de la clave no se expone.
- `--accept-license` persiste `licenseConsent: true`; no hace falta repetirlo.

## Cambios en el adaptador

- Preflight antes del worktree (una GET al perfil, <1 s, coste 0): `auth_failed`,
  `license_required`, `team_id_required`, exit 3, `action_required: user`. Gateway
  inalcanzable → `unverified`, no bloquea.
- Clasificación del stderr de Bob con los mismos estados si el preflight no pudo decidir.
- `delegate doctor`; clave desde el Llavero con `.env` como respaldo; se descartan las
  variables heredadas; `auth-status.json` para la auditoría, que avisa de caducidad de la
  instancia (<14 días), de comprobaciones de más de 7 días y de encargos bloqueados por clave.
- Verificado en real: `delegate doctor` → `auth_failed`, `reason: revoked`, HTTP 401, versión
  2.0.7 validada, `run_flags_missing: []`, exit 3, la clave no aparece en la salida.
- Pruebas: **71 PASS** (49 previas + 22 nuevas: preflight, redacción de la clave, licencia,
  perfil interno, `team_id`, gateway caído, avisos de caducidad, stderr, exit 3, doctor,
  auditoría). Las pruebas nunca salen a la red.

Actualización (mismo día): con la clave nueva en `.env`, `delegate doctor` → `ok`, HTTP 200,
1 perfil interno, licencia aceptada: clave **General** de un solo equipo. Una segunda clave
pegada en el Llavero dio 401 «Invalid or expired API Key» en el perfil. Las claves
**Inference** solo admiten inferencia, así que pueden dar 401 en el perfil siendo válidas;
desde esta revisión el preflight confirma un 401 contra `GET /inference/v1/model/info`
(gratuito) antes de declarar `auth_failed`. No se pudo saber si aquella clave era Inference:
la entrada se borró antes de añadir la confirmación. 74 pruebas PASS.

No validado aún con una clave buena: el camino `ok` real del preflight y el `expires_at`
real de la instancia (formato asumido ISO 8601 o epoch).

---

# Validación — 2 octubre 2026 (Bob Shell 2.0.5)

## Bob Shell 2.0.5 real (macOS)

Entorno: Darwin 24.6.0, Python 3.12.12, Git 2.39.5 (Apple Git-154), Bob Shell **2.0.5**
(commit 2dc180906, `/opt/homebrew/bin/bob`).

Encargo `ask` sobre un repositorio personal de 40 commits, limpio:

| Campo | Valor |
|---|---|
| status | `completed_unverified` (exit 0) |
| duración | 50,9 s |
| coste | 0,282404 (`max_cost: 2`) |
| turnos / llamadas | `max_turns: 25`, 11 llamadas a herramientas |
| diagnósticos | ninguno |
| diff_stat | vacío — no modificó archivos, política `ask` respetada |
| source tras el encargo | HEAD `db1e76d` sin cambios, working tree limpio |

Bob entregó un análisis con diagrama de la arquitectura y una tarea delegable acotada al
subsistema de parsers. Worktree y rama `bob/<id>` retirados después.

Intento previo con `max_turns: 6`: truncado a los 12 turnos, devuelto como
`execution_failed` con `aborted_by`, coste 0,273674. Es el caso que motiva la comprobación
de diagnósticos descrita abajo.

## Modos plan y agent, y checks reales (2.0.5)

Repositorio desechable de pruebas: `calc.py` con
`percentage(part, whole)` cuya docstring promete `0.0` si `whole` es 0 pero divide sin
guarda, y `test_calc.py` con 3 pruebas, 1 en rojo por `ZeroDivisionError`.

| Prueba | mode | status | coste | Evidencia |
|---|---|---|---|---|
| Plan | plan | `completed_unverified` | 0,173784 | Creó **solo** `fix-zero-division-plan.md` (78 líneas). `calc.py` y `test_calc.py` idénticos al source |
| Implementación | agent | `checks_passed` | 0,608986 | Patch de 2 líneas en `calc.py` únicamente; check `unit` exit 0; `test_calc.py` intacto |
| Check negativo | agent | `validation_failed` | 0,266586 | `unit` exit 0 y `strict_marker` exit 3; exit 1 del adaptador pese a que Bob terminó bien |
| Humo tras refactor | ask | `completed_unverified` | 0,103428 | `diff_stat` vacío, grupos `edit,execute,mode` |

**Integración extremo a extremo verificada a mano** para el encargo agent: mismo
`base_commit`, `git apply --check` limpio, patch aplicado al source y check reejecutado de
forma independiente allí → 3 pruebas OK, exit 0. El patch fue exactamente:

```python
    if whole == 0:
        return 0.0
```

Nota sobre `plan`: **sí puede escribir archivos.** Solo desactiva `execute`, no `edit`, y la
comprobación de "no modificó nada" del adaptador existe únicamente en `ask`. Aquí escribió
un documento de plan, no código, pero el patch de un encargo `plan` puede traer archivos.

## Restricciones: verificación funcional, no nominal

Que Bob acepte un nombre de grupo no prueba que lo desactive. Experimento controlado
llamando a Bob directamente, en modo `agent` (donde nada más impide editar), pidiéndole
crear `edit_probe.txt` y ejecutar `echo ran > exec_probe.txt`. Única variable: el flag.

| Brazo | `--disable-tool-groups` | edit_probe | exec_probe | tool_calls | coste |
|---|---|---|---|---|---|
| D (control) | *ausente* | **creado** | **creado** | 2 | 0,09663 |
| C | `edit,execute` | no | no | **0** | 0,036168 |
| E | `edlt,execute` (typo) | **creado** | no | 1 | 0,093658 |

En C, Bob informó: las herramientas de escritura y de ejecución "are not available in the
current environment configuration". La restricción es real y efectiva.

En E, el typo `edlt` dejó `edit` **plenamente habilitado**: archivo creado, exit 0 y ni un
aviso en stderr, mientras el `execute` válido de la misma lista sí se aplicó. Fail-open
confirmado de forma empírica. Por eso el adaptador ahora valida los nombres contra
`BOB_TOOL_GROUPS` antes de lanzar Bob y rechaza el encargo (exit 2) en lugar de ejecutar un
encargo con una restricción que no existe.

## Pruebas unitarias

41 pruebas PASS en **macOS** con Bob simulado, sin API key real ni consumo de coste.
Cubren: archivos nuevos en el patch y source intacto; ausencia de checks marcada sin
verificar; exit no cero con salida válida; `status: "error"`; esquema sin type/status;
salida no JSON; abort por límite con `stderr_tail`; truncamiento por turnos pese a
`status: success`; checks omitidos en un encargo abortado; diagnósticos no fatales que no
invalidan la ejecución; objeto `result` localizado tras varios diagnósticos; `last_message`
y coste expuestos; grupos desactivados en `ask` y conservados en `agent`; clave de `checks`
con ruta symlinkeada; fallo de check; source sucio; repo desconocido; coste fuera de límite;
check desconocido; modificaciones en `ask`; timeout con hijo; limpieza de hijo tras salida
normal.

## Hallazgos de la revisión 2.0.5

1. **La salida de `--format json` es JSON Lines.** Cero o más objetos de diagnóstico y
   después el objeto final `type: "result"`. El parser toma el último `result` y acumula los
   diagnósticos. Una sonda trivial (0 llamadas a herramientas) emite un solo objeto y oculta
   este comportamiento.
2. **`status: "success"` no implica tarea completada.** Al agotar `max_turns`, Bob emite un
   diagnóstico de severidad `error` y aun así el objeto final dice `success` con exit 0 y
   `last_message` truncado. Tratarlo como éxito sería integrar trabajo incompleto; ahora
   devuelve `execution_failed` + `aborted_by` y no ejecuta los checks.
3. **`bob run` rechaza `-p/--prompt`** aunque el README de Bob lo documente para `run`.
   El prompt va por stdin (preferido: no aparece en `ps`) o posicional.
4. **`--max-cost` pasó de Bobcoins (1.0.6) a USD** según la documentación de 2.0.5.
5. **Un grupo inválido en `--disable-tool-groups` se ignora en silencio**, sin enum de
   validación: un error tipográfico desactiva nada y no da error.

## Correcciones conservadas de la revisión anterior

Independientes de la versión de Bob:

- **`killpg` EPERM enmascaraba el resultado.** `PermissionError` escapaba y convertía un
  timeout en `adapter_failed`. Ahora se captura.
- **Pérdida de evidencias en timeout.** `SIGKILL` inmediato descartaba el buffer de Node y
  dejaba stdout y stderr vacíos. Ahora hay hasta 2 s de margen de flush tras `SIGTERM`.
- **Claves de `checks` sin normalizar (bug de macOS).** `allowed_repos` se resolvía con
  `.resolve()` y `checks` no, así que cualquier ruta que cruce un symlink
  (`/tmp` -> `/private/tmp`, `/var` -> `/private/var`) se rechazaba como "Unknown check".
  Por eso la suite original solo pasaba en Linux.
- **`stderr_tail`** en los fallos sin JSON de resultado, para no quedarse sin motivo.
- **`.env`** usaba `Bob_API_KEY`; el adaptador y el shell exigen `BOB_API_KEY`.
- **Ejemplos** que apuntaban a la carpeta personal del usuario, que no es un repositorio Git.

Retirada en esta revisión: la exclusión de `.bob/` del patch. Se añadió porque 1.0.6
escribía ahí sus logs de crash dentro del workspace; 2.0.5 no lo hace, y excluirla
descartaría silenciosamente un `.bob/` versionado legítimo del proyecto.

## Aislamiento de los efectos de los checks

En la v0.1 el patch se capturaba **después** de validar, así que podía arrastrar
subproductos de los checks. Ahora el orden es: sellar `changes.patch` y `bob_tree` →
ejecutar checks → reindexar y diferenciar contra `bob_tree` → registrar aparte.

Comprobado con Bob real y checks reales en el sandbox:

| Encargo | checks | status | Evidencia |
|---|---|---|---|
| `safe_div()` | `unit`, `report` | `checks_passed` | `changes.patch` solo `calc.py`; `check-report.txt` únicamente en `check_side_effects` y en `check-changes.patch` |
| `is_zero()` | `unit`, `tampering_formatter` | `checks_modified_workspace` (exit 1) | **Ambos checks exit 0** y aun así no se acredita: el check reescribió `calc.py`. El patch de Bob contiene `is_zero` y no la línea añadida; `check-changes.patch` la aísla |

El segundo caso es el que importa: con el orden anterior habría devuelto `checks_passed`
sobre un árbol que ya no coincidía con el patch a aplicar.

### PYTHONDONTWRITEBYTECODE, con sus dos límites medidos

Control aislado: sin la variable, `python3 -m unittest` crea `__pycache__`; con
`PYTHONDONTWRITEBYTECODE=1`, no. La variable se pasa solo al entorno de los checks.

Dos límites reales, no teóricos:

1. Solo afecta a los procesos que honran la variable.
2. **No cubre a Bob.** En el encargo `safe_div()` apareció `__pycache__` en el worktree: lo
   generó Bob, que en modo `agent` ejecutó `python3 -m unittest` por su cuenta (5 tool
   calls, lo declara en su informe). Su entorno no lleva la variable. Ese bytecode quedó
   fuera del patch gracias al `.gitignore` del proyecto, no gracias a la variable.

Por eso complementa `.gitignore` en vez de sustituirlo, y a diferencia de un filtro de rutas
en `git add` no puede ocultar del patch un archivo legítimo del proyecto.

## Canal de progreso en stderr

Verificado con una ejecución real (`agent` + 2 checks, 24,7 s), separando los flujos:

```
[bridge 13:07:33] Encargo 7fb73da1 · modo agent · máximo 20 turnos · 600 s
[bridge 13:07:33] Tope de coste configurado: 2 · unidad sin confirmar
[bridge 13:07:33] Preparando worktree
[bridge 13:07:33] Bob iniciado · prompt y salida guardados en los archivos del encargo
[bridge 13:07:48] Bob: en curso · 15 s
[bridge 13:07:57] Bob finalizado · exit 0 · analizando resultado
[bridge 13:07:57] Sellando patch con el trabajo de Bob
[bridge 13:07:57] Ejecutando check 1/2
[bridge 13:07:57] Check 1: OK · exit 0
[bridge 13:07:57] Ejecutando check 2/2
[bridge 13:07:57] Check 2: OK · exit 0
[bridge 13:07:58] Checks con efectos sobre archivos · registrados por separado
[bridge 13:07:58] Resultado: checks_passed · 24.749 s · encargo 7fb73da1
```

| Comprobación | Resultado |
|---|---|
| stdout es un único documento JSON | OK: `json.loads()` del flujo completo; ningún `[bridge` en stdout |
| API key en stderr | Ausente (búsqueda literal de la clave) |
| Fragmentos del prompt en stderr | Ausentes: `Objective:`, `Acceptance criteria:`, texto del objetivo, instrucciones del workspace |
| Respuesta de Bob o salida de checks en stderr | Ausentes |
| Nombres de los checks en stderr | Ausentes: solo índices `1/2` |
| Latido | Una línea a los 15 s de Bob; ningún latido antes del primer intervalo |

Endurecimiento añadido sobre el archivo recibido: `reporter.join(timeout=2)` en lugar de un
join sin límite. El hilo del latido escribe en stderr; si ese pipe llegara a bloquearse, un
join indefinido detendría al hilo principal **antes** de `kill_group`, dejando el grupo de
procesos sin limpiar. El hilo es daemon, así que abandonarlo es seguro. Es el mismo tipo de
fallo que el EPERM de `killpg`: una ruta de limpieza que deja de garantizar la limpieza.

## Modos personalizados (3 octubre 2026)

El adaptador rechazaba los 14 modos personalizados ya definidos en
`~/.bob/settings/custom_modes.yaml`, porque tenía `if mode not in ("ask","plan","agent")`.
Retirada esa lista blanca tras comprobar que Bob valida el slug por su cuenta.

| Comprobación | Resultado |
|---|---|
| Slug inexistente en Bob 2.0.5 | **Falla cerrado**: `Error: Mode with id "no-such-mode-xyz" not found`, exit 1, stdout vacío, ningún archivo creado |
| Clasificación de los 14 modos reales | Correcta contra el YAML: `code-reviewer`/`architect`/`security-analyst` sin `edit`; los demás con `edit`; dos modos propios con `fileRegex` |
| Encargo real con `code-reviewer` | `completed_unverified`, 114 s, 0,151272, `diff_stat` vacío, comprobación de no-modificación aplicada a un modo personalizado |
| Encargo real con un modo nuevo | `completed_unverified`, 144 s, 0,483312, `diff_stat` vacío; Bob siguió la convención del repositorio citando archivos reales |

A diferencia de `--disable-tool-groups`, que falla abierto ante un nombre inválido, `--mode`
valida. Por eso aquí basta con validar la **forma** del slug: va en argv, y uno que empiece
por guion se leería como flag.

Un lector rápido por expresiones regulares clasificó mal un modo propio como solo
lectura, cuando tiene un grupo `edit` anidado con `fileRegex: .md$`. La clasificación se hace
con PyYAML, como dependencia **opcional**: sin ella el modo se reporta indeterminado.

### Modo creado

Se creó un modo propio, en el YAML global, para una tarea repetible de un proyecto personal. Codifica las convenciones verificadas en ese repositorio y limita `edit` por `fileRegex` a las carpetas del código y de los tests. Antes se guardó una copia del YAML original, y los modos previos siguieron intactos.

## No validado

`team_id`; `accept_license`; otras versiones de Bob; calidad del código que genere Bob en
tareas grandes o mal delimitadas. La **unidad de `--max-cost` sigue sin resolver**: la
documentación pública de Bob la describe en Bobcoins y además promete un único objeto JSON
para `--format json`, lo que contradice lo observado aquí; el binario 2.0.5 la documenta en
USD. No puede resolverse desde el adaptador: requiere contrastar una ejecución aislada con el
consumo facturado de la cuenta. Las cifras de coste de este documento son los valores
`stats.session_costs` tal cual, sin unidad asumida.

La integración es por CLI, sin servidor MCP. Un worktree no es una sandbox: en `agent`, Bob
hereda permisos y entorno — el brazo D de arriba lo demuestra: ejecutó un comando de shell
real. 2.0.5 añade `bob acp` (Agent Client Protocol), no explorado aquí: podría sustituir la
capa de ejecución CLI conservando enrutamiento, worktrees, presupuestos y validación, pero
seguiría necesitando un cliente ACP o un puente invocable desde Claude Code.
