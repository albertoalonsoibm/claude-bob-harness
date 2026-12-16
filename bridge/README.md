# Claude → IBM Bob: adaptador local v0.1

> **Proyecto experimental, no es un producto oficial de IBM.** Ejecuta Bob Shell y comandos con tus permisos y maneja tu API key de Bob. Revisa el código antes de instalarlo y usa siempre una versión etiquetada.
>
> Forma parte del repo [claude-bob-harness](../README.md). El [router](../router) decide **qué** se delega; el bridge es el que **lanza** los encargos.

Primera implementación: Claude Code invoca este runner mediante su herramienta de terminal.
Bob Shell resuelve el encargo; Python devuelve estado, logs, estadísticas, worktree y patch.
No requiere servidor MCP, API de Anthropic ni dependencias Python externas.

## Estado de validación

**11 de diciembre de 2026 (tarde):** recuperación de encargos abortados por `max_cost` o
`max_turns`: `delegate verify` (checks sobre el patch sellado, coste de Bob 0) y
`delegate continue` (encargo nuevo con contexto reducido y topes de cadena). Probado con Bob
simulado (29 pruebas nuevas). Ver «Recuperar encargos que Bob corta por límite».

**14 de diciembre de 2026:** revalidado contra **Bob Shell 2.1.0**, la última versión publicada
(paquete npm `@ibm/bob`; antes `bobshell`). Mismos flags, mismo JSON de salida, mismos
mensajes de límite, clave y licencia. Dos encargos reales: uno completo (`completed_unverified`,
patch correcto) y uno cortado a 2 vueltas (`execution_failed` + `aborted_by`). Único cambio:
`last_message` puede llegar como `null`, y el adaptador lo trata como texto vacío. Ver
`VALIDATION.md`.

**11 de diciembre de 2026:** revalidado contra **Bob Shell 2.0.7** (instalado el 1-dic; misma
superficie de flags que 2.0.5, comprobada con `bob run --help` y por `delegate doctor`).
Nuevo: preflight de credencial y licencia (`auth_failed`, `license_required`,
`team_id_required`, exit 3, coste 0, sin worktree), `delegate doctor` y clave en el Llavero
de macOS. 71 pruebas unitarias PASS. Ver «API key de Bob» y `VALIDATION.md`.

Validado el 2 de octubre de 2026 contra **Bob Shell 2.0.5 real** en macOS (Darwin 24.6.0,
Python 3.12.12, Git 2.39.5). 41 pruebas unitarias PASS en macOS con Bob simulado.

| Parte | Estado |
|---|---|
| `ask` | Validado: `completed_unverified`, sin modificar el source |
| `plan` | Validado: escribió solo un documento de plan, código intacto |
| `agent` + check real | Validado: `checks_passed`, patch de 2 líneas, aplicado y reverificado a mano en el source |
| Check negativo | Validado: `validation_failed` con un check en verde y otro en rojo |
| Restricciones de herramientas | Validadas funcionalmente con control y typo (ver VALIDATION.md) |
| Aislamiento de efectos de checks | Validado: patch sellado antes de validar, `checks_modified_workspace` con checks en verde |
| Aplicación del patch al source | **Validada a mano, no automatizada**: la hace una persona |
| Unidad de `session_costs` | **Sin resolver**: cifras sin unidad asumida |
| `team_id`, `accept_license` | `accept_license` probado el 11-dic (persiste `licenseConsent`); `team_id` sin probar con clave real |
| Preflight de API key | Validado contra el gateway real: clave revocada → `auth_failed` en <1 s, coste 0 |

La estructura de comandos de la v0.1 es correcta para 2.x. Lo que hubo que corregir es el
tratamiento de la salida y de los límites: la salida es JSON Lines y un `status: "success"`
puede corresponder a una tarea truncada. Ver "Versiones de Bob y superficie CLI".

No validado: `team_id`, `accept_license`, ni otras versiones de Bob. Comprueba
`bob run --help` antes de actualizar o degradar Bob: la CLI cambió por completo entre 1.0.6
y 2.0.5. Detalle de evidencias y cifras en `VALIDATION.md`.

## Instalación en tu Mac

1. Descarga **la versión etiquetada**, no la rama principal, en una carpeta estable:

   ```bash
   git clone --branch v0.2.4 --depth 1 https://github.com/albertoalonsoibm/claude-bob-harness.git ~/claude-bob
   ```

   El bridge queda en `~/claude-bob/bridge`. Los comandos de este README (`./delegate`, `config.json`…) se ejecutan desde esa carpeta.
2. Comprueba Python 3.10+, Git y Bob Shell:

```bash
python3 --version
git --version
bob --version
bob run --help
```

3. Copia `config.example.json` a `config.json`. Cambia `allowed_repos` y la clave de
   `checks` por la ruta absoluta real del proyecto. Ajusta los comandos de comprobación:
   el ejemplo unittest no es una validación universal. Usa nombres de checks y listas
   argv; no cadenas ejecutadas por shell. Un proyecto puede necesitar instalar sus
   dependencias también en el worktree; un venv no se copia automáticamente.
4. Crea una API key en tu instancia Bob y guárdala en el Llavero de macOS (ver «API key
   de Bob → Renovar la API key»). `delegate` la lee de ahí y, si no está, del `.env` del
   bridge. No pegues la key en la conversación ni en el repositorio. Comprueba con
   `./delegate doctor`.
5. Licencia: revísala con `bob --show-license` y acéptala una vez con
   `bob --accept-license` en un terminal; queda guardada en `~/.bob/settings/settings.json`.
   `accept_license: true` en config.json hace que el runner pase el flag en cada encargo:
   decisión del usuario. Para una API key general, añade `team_id` a la configuración.
6. Inicia Claude Code desde ese terminal autenticado con tu suscripción. El adaptador
   no necesita credenciales de Anthropic.

## Primera prueba real: solo análisis

Edita `task.example.json`: cambia repo y conserva mode ask.
El repositorio debe tener al menos un commit y estar limpio; no se incluyen cambios sin commit.

Lánzalo con el envoltorio, que carga la clave sin exponerla:

```bash
./delegate doctor
```

```bash
./delegate run task.example.json
```

**Dale turnos y presupuesto suficientes.** Medido en 2.0.5 sobre un repo de 40 commits: el
análisis completo costó 0,282404 en 50,9 s con 11 llamadas a herramientas. Con
`max_turns: 6` el mismo encargo se truncó a los 12 turnos y el adaptador lo devolvió como
`execution_failed` con `aborted_by`. Empieza en `max_turns: 25`, `max_cost: 2` y
`timeout_seconds: 600`.

El prompt se envía por stdin y stdin se cierra al terminar, así que no queda visible en `ps`;
la clave va por entorno. El resultado aparece en stdout como JSON y queda en job_dir. Si Bob
no emite el objeto `type: "result"`, se devuelve fallo; consulta `bob.stderr.log` y
`stderr_tail`, sin interpretar salidas parciales como éxito.

## Conexión con Claude Code

Añade el contenido de `CLAUDE-INSTRUCTIONS.md` al CLAUDE.md de tu proyecto. Sustituye las
dos rutas indicadas. No sobrescribas el archivo existente. Después pide a Claude:

> Lee la política de delegación a Bob. Analiza este proyecto y realiza primero un encargo
> ask de alcance pequeño con el adaptador. Revisa el JSON, el diff y los bloqueos. Después,
> para las tareas de implementación bien delimitadas, decide si delegarlas conforme a la
> política y revisa el resultado antes de integrarlo.

Claude puede requerir autorización de terminal conforme a su configuración. No se
cambian sus permisos. La configuración del runner es administrada por ti: el modelo no
debe editarla para saltarse repositorios, checks ni límites.

## Versiones de Bob y superficie CLI

Validado contra **Bob Shell 2.0.5**, **2.0.7** (11-dic-2026) y **2.1.0** (14-dic-2026), con los mismos flags, cuya CLI coincide con el diseño original del adaptador:
`bob run` headless, `--workspace`, `--format json`, `--mode agent|ask|plan`, `--max-turns`,
`--max-cost`, `--disable-mcp`, `--disable-subagents`, `--disable-tool-groups`, `--trust`,
`--team-id`, `--accept-license`. El prompt se envía por stdin y stdin se cierra al terminar.

La CLI cambió por completo entre 1.0.6 y 2.x. En 1.0.6 no existía `bob run` ni ninguno de
esos flags (eran `--chat-mode`, `--output-format`, `--max-coins`). Si degradas Bob, el
adaptador deja de funcionar: `bridge.py.v1.0.6-adaptation` conserva la versión compatible
con 1.0.6 y `bridge.py.orig-v0.1` el original. **Tras cualquier cambio de versión de Bob,
comprueba `bob run --help` antes de confiar en el adaptador.**

### Hechos verificados en 2.0.5, no deducidos de la documentación

- **La salida de `--format json` es JSON Lines, no un único documento.** Son cero o más
  objetos de diagnóstico seguidos del objeto final `{"type":"result","status":...,
  "stats":{...},"last_message":...}`. Con cero llamadas a herramientas solo aparece el
  objeto final, lo que puede dar la falsa impresión de que siempre es uno.
- **`status: "success"` no implica tarea completada.** Al agotar `max_turns`, Bob emite
  `{"type":"error","severity":"error","message":"The task reached the maximum of N turns."}`
  y, pese a ello, el objeto final dice `success` y el proceso sale con 0, con
  `last_message` truncado. El adaptador trata cualquier diagnóstico de severidad `error`
  como fallo (`execution_failed` + `aborted_by`) y no ejecuta los checks.
- **`bob run` rechaza `-p/--prompt`** con "unknown option", aunque el README de Bob lo
  lista entre las opciones de `run`. Solo el `bob` de primer nivel acepta `-p`. El prompt
  va posicional o por stdin; el adaptador usa stdin, así que no queda visible en `ps`.
- **La unidad de `--max-cost` está sin resolver.** El binario 2.0.5 la documenta en USD;
  la documentación pública de Bob sigue describiéndola en Bobcoins (y sigue prometiendo un
  único objeto JSON para `--format json`, lo que contradice lo observado). No es resoluble
  desde aquí: contrasta una ejecución aislada con el consumo facturado de tu cuenta antes de
  subir topes. Las cifras de este paquete son `stats.session_costs` sin unidad asumida.
- **Las restricciones funcionan, pero un grupo mal escrito falla abierto.** Comprobado con
  un control: en `agent` sin el flag Bob creó un archivo y ejecutó un comando; con
  `edit,execute` no pudo ninguna de las dos cosas (0 llamadas a herramientas). Con el typo
  `edlt,execute`, `edit` quedó plenamente habilitado, exit 0 y sin aviso alguno. Por eso el
  adaptador valida los nombres contra `BOB_TOOL_GROUPS` y rechaza el encargo (exit 2) antes
  de lanzar Bob. Grupos reales: `read`, `edit`, `execute`, `browser`, `mcp`, `skill`,
  `todo`, `artifact`, `subagent`, `subtask`, `mode`, `plan`.
- **`plan` puede escribir archivos.** Solo desactiva `execute`, no `edit`, y la comprobación
  de "no modificó nada" existe únicamente en `ask`. Un patch de un encargo `plan` puede
  traer un documento de plan; revísalo como cualquier otro diff.
- Bob 2.0.5 escribe en stderr un `ExperimentalWarning` de SQLite de Node en cada ejecución.
  Es ruido inocuo: stdout queda limpio.
- 2.0.5 no escribe `.bob/` dentro del workspace (1.0.6 sí lo hacía al abortar), por lo que
  el adaptador no excluye esa ruta del patch: un `.bob/` versionado en el proyecto es
  contenido legítimo y debe aparecer en el diff.

## Canales de salida

Dos canales con contratos distintos:

- **stdout: solo JSON.** Un único documento, el `result`. Es el canal de máquina y es el
  autoritativo. `python3 bridge.py ... run t.json | python3 -m json.tool` funciona.
- **stderr: solo eventos legibles**, con prefijo `[bridge HH:MM:SS]`. Inicio del encargo y
  sus límites, preparación del worktree, arranque y fin de Bob con su exit code, un latido
  cada 15 s mientras Bob o un check siguen vivos, sellado del patch, inicio y resultado de
  cada check, y estado final.

Los mensajes llevan solo metadatos del adaptador: identificador corto del encargo, modo,
topes, índices de check, exit codes y duraciones. **No llevan el prompt, la API key, la
respuesta de Bob, la salida de los checks ni los nombres de los checks.** Verificado
buscando la clave y fragmentos del prompt en stderr tras una ejecución real.

No uses stderr para decidir: un latido no es un resultado, y el estado final también está en
el JSON. Si solo quieres el JSON, redirige stderr: `2>/dev/null`.

## Modos

El adaptador **no** lleva lista blanca de modos. Acepta cualquier slug, porque Bob valida y
**falla cerrado**: con un slug inexistente devuelve `Error: Mode with id "..." not found`,
exit 1, sin ejecutar nada (verificado). Lo único que el adaptador impone sobre el slug es su
forma — letras, dígitos, punto, guion y subrayado, sin empezar por guion — porque el valor va
en argv y un slug como `--accept-license` se leería como flag.

De dónde puede venir un modo, en el orden en que se busca su definición:

| Scope | Ruta |
|---|---|
| `builtin` | `agent`, `ask`, `plan` |
| `global` | `~/.bob/settings/custom_modes.yaml` |
| `global-plugin` | `~/.bob/plugins/*/custom_modes.yaml` (marketplace e importados) |
| `workspace` | `<repo>/custom_modes.yaml` y `<repo>/.bob/custom_modes.yaml` |
| `workspace-plugin` | `<repo>/plugins/*/custom_modes.yaml` |

Restricciones por modo:

- Los tres **built-in** los restringe el adaptador: `ask` desactiva `edit` y `execute`;
  `plan` desactiva `execute`.
- Un **modo personalizado** declara sus propios `groups`, que es justamente para lo que se
  define. El adaptador no añade restricciones más allá de bloquear el cambio de modo: forzar
  `execute` a off rompería un modo de revisión que lo pide a propósito.
- Todos los modos bloquean el grupo `mode`, para que una ejecución no pueda escaparse del
  modo con el que se lanzó.

`result.json` incluye `mode_info` con scope, archivo de origen, nombre, grupos declarados y
`expects_changes`. Si el modo declara un `fileRegex` en su grupo `edit`, aparece en
`mode_edit_limits`: es un control de qué archivos puede tocar que los tres modos built-in no
saben expresar.

La comprobación de "no debía modificar nada" ya no está atada a `ask`: se aplica a cualquier
modo que **no** declare `edit`. Un modo indeterminado (slug no encontrado en ningún
`custom_modes.yaml`, o PyYAML ausente) se asume que escribe, lo que solo significa que no se
aplica esa comprobación — nunca que un cambio quede aprobado.

> **Un modo de scope `workspace` está definido dentro del repositorio.** Su `roleDefinition`
> y sus `customInstructions` son contenido del repositorio, no algo que hayas escrito tú para
> el puente. `mode_info.mode_warning` lo señala. Trátalo como entrada no confiable y prefiere
> un modo global para trabajo delegado.

Leer los YAML es opcional: el adaptador sigue sin dependencias obligatorias. Si PyYAML no
está, un modo personalizado se reporta como indeterminado y todo lo demás funciona igual.

## Orden de ejecución y efectos de los checks

El patch se sella **antes** de validar, no después:

1. Bob termina; se comprueba HEAD y rama.
2. Se indexa el worktree y se escribe `changes.patch`. Contiene solo el trabajo de Bob.
   Se guarda el árbol resultante en `bob_tree`.
3. Se ejecutan los checks.
4. Se vuelve a indexar y se compara contra `bob_tree`. Lo que aparezca es obra de los
   checks: se registra en `check_side_effects` y en un `check-changes.patch` aparte.
5. Si algún efecto toca una ruta que Bob entregó o que ya existía en el commit base, el
   estado baja a `checks_modified_workspace` (exit 1), aunque todos los checks estén en
   verde: el árbol validado ya no es el del patch, así que exige revisión y revalidación.

Capturar el patch después de validar, como hacía la v0.1, metía en el diff los
subproductos de los checks: bytecode, informes, datos de cobertura o archivos generados.

Los checks se lanzan con `PYTHONDONTWRITEBYTECODE=1`, así que los procesos Python que
respeten esa variable no dejan `__pycache__` en el worktree. **Complementa `.gitignore`, no
lo sustituye**, y no excluye nada del patch: a diferencia de un filtro de rutas, no puede
ocultar un archivo legítimo. Dos límites medidos: solo afecta a los procesos que honran la
variable, y **no cubre a Bob**, que en modo `agent` ejecuta comandos por su cuenta — en una
de las pruebas Bob corrió los tests él mismo y generó bytecode, que quedó fuera del patch
gracias al `.gitignore` del proyecto. Para proyectos Python, ignora el bytecode en Git.

## Contrato y comportamiento

| Campo de tarea | Significado |
|---|---|
| repo | Raíz Git registrada en allowed_repos |
| mode | Cualquier slug de modo que Bob resuelva: `agent`, `ask`, `plan` o un modo personalizado |
| objective / acceptance | Objetivo y criterios no vacíos |
| context | Archivos relevantes, decisiones y restricciones |
| max_turns / max_cost | Topes por invocación, aplicados por Bob 2.0.5–2.1.0 (coste en USD según su doc) |
| timeout_seconds | Tiempo máximo para Bob |
| checks | Nombres de comandos de validación registrados por el usuario |
| max_continuations / chain_max_cost | Opcionales: topes de la cadena de `continue` (ver «Recuperar encargos…») |

Cada tarea crea una rama `bob/<id>` y un worktree desde HEAD. MCP, subagents y cambios
de modo se desactivan por defecto. ask también desactiva edición y ejecución; plan
desactiva ejecución. agent puede ejecutar comandos. Las restricciones de plan sobre
qué archivos editar son instrucciones, no un control de extensiones en esta versión.

| Estado | Interpretación |
|---|---|
| rejected | Error previo a ejecutar (exit 2) |
| auth_failed | API key ausente, revocada o caducada. Sin worktree, coste 0, `action_required: user` (exit 3) |
| license_required | Bob exige aceptar la licencia y no consta aceptada. Sin worktree, coste 0 (exit 3) |
| team_id_required | Clave general con varios equipos y sin `team_id`. Sin worktree, coste 0 (exit 3) |
| execution_failed | Bob falló, devolvió error, JSON inesperado, o abortó por límite de turnos/coste (ver `aborted_by`). Si hay `aborted_by`, se puede recuperar con `verify` / `continue` |
| patch_apply_failed | Continuación: el patch del padre no aplica sobre su `base_commit`. Bob no se lanza, coste 0 (exit 1) |
| timeout / cancelled | Ejecución detenida (exit 1) |
| adapter_failed / workspace_policy_failed | Fallo interno o cambio de HEAD/rama/archivos en ask (exit 1) |
| validation_failed | Un check falló o agotó su tiempo (exit 1) |
| checks_modified_workspace | Los checks pasaron pero alteraron archivos entregados: el árbol validado no es el de changes.patch (exit 1) |
| completed_unverified | Bob terminó, pero no hubo checks independientes (exit 0) |
| checks_passed | Los checks configurados terminaron con exit 0 (exit 0); falta revisar aceptación |

Se guardan task.json, request.json, bob.stdout.json, bob.stderr.log, result.json,
logs de checks y changes.patch (incluye archivos nuevos). No se hacen commits automáticos.
Se conserva el worktree, incluso tras fallo. La rama puede seguir apuntando al commit
base: los cambios se dejan en el índice del worktree y se entregan en el patch.

```bash
python3 bridge.py --config config.json status ID_DEL_JOB
```

Este comando consulta el resultado persistido; no reanuda sesiones ni realiza polling
remoto. Para un fallo o timeout, conserva las evidencias y formula un nuevo encargo si
procede. No hay reintentos automáticos, cola ni concurrencia. El único presupuesto
acumulado es el de una cadena de continuaciones (abajo); entre encargos independientes no
hay ninguno.

## Recuperar encargos que Bob corta por límite

Bob comprueba `max_cost` y `max_turns` al final de cada turno. Al pasarse corta, devuelve
`status: success` con un diagnóstico de error y el bridge marca `execution_failed` con
`aborted_by`. Así no se ejecutan los checks y el trabajo no se integra, aunque esté bien
hecho (comparativa A/B/C del 11-dic: dos brazos abortados en 2,10 y 2,03 con un patch que
pasaba la aceptación). Hay dos comandos, y ninguno se lanza solo.

### `delegate verify <job_id>` (coste de Bob 0)

```bash
./delegate verify ID_DEL_JOB
```

Solo para encargos `execution_failed` con `aborted_by`. Hace lo siguiente:

1. Crea un worktree nuevo en `base_commit` (rama `bob/<id>-verify<n>`). El source puede
   haber avanzado, porque no se toca.
2. Aplica el `changes.patch` sellado y comprueba que el árbol resultante es el que Bob dejó
   (`tree_matches_sealed`).
3. Ejecuta los checks registrados del encargo, con el mismo entorno que `run` (sin la clave
   y con `PYTHONDONTWRITEBYTECODE=1`), y aísla sus efectos igual que `run`.
4. Retira el worktree y la rama, salvo con `--keep-worktree`.

| Estado | Significado (exit 1 siempre) |
|---|---|
| aborted_checks_passed | Los checks pasan sobre el patch abortado. Sigue sin ser integrable automáticamente: revisa la aceptación a mano |
| aborted_validation_failed | Algún check falla o agota su tiempo |
| aborted_checks_modified_workspace | Los checks alteraron archivos entregados; revisa `check-changes.patch` |
| aborted_unverified | El encargo no tenía checks registrados |
| aborted_patch_failed | El patch no aplica sobre `base_commit` |

El resultado va a `<job>/verify/<n>/verify.json` con los logs de los checks, y se enlaza en
`verifications` del `result.json` del encargo. El `status` original no cambia: es evidencia.
No crea un encargo de primer nivel, así que la auditoría semanal no lo cuenta como
delegación.

### `delegate continue <job_id>` (gasta Bob)

```bash
./delegate continue ID_DEL_JOB --max-cost 0.6 --max-turns 10
```

Lanza **un** encargo nuevo de Bob que termina el trabajo. Sirve para encargos abortados
(`aborted_by`) y para `validation_failed`.

- **Punto de partida:** worktree en el `base_commit` del padre con su `changes.patch`
  aplicado y sin indexar. Si el source ha avanzado, se registra `source_head`, pero la base
  no cambia. El source debe estar limpio, como en `run`.
- **Prompt reducido, no el historial:** contiene el objetivo y la aceptación originales, y
  el contexto original recortado a 4000 caracteres. Añade el motivo del corte, el
  `diff --stat` de lo hecho, cada check con PASS o FAIL y la cola de la salida de los que
  fallan, y la cola de la última respuesta de Bob (1500 caracteres). Cada turno de Bob
  reenvía la ventana entera, así que arrastrar el historial encarecería cada turno.
- **Checks previos gratis:** si el padre abortado no tiene una verificación de su patch
  actual, `continue` ejecuta antes `verify`. Si los checks ya pasan, no lanza Bob y devuelve
  `continuation_not_needed` (coste 0, exit 1). `--force` continúa igualmente.
- **Patch acumulado:** el `changes.patch` de la continuación va contra `base_commit` e
  incluye el trabajo del padre, así que se integra como cualquier otro
  (`git apply --check` sobre la misma base). `increment.patch` e `increment_stat` muestran
  solo lo que añadió esta ejecución, para revisarla.
- **Estados:** los de `run`. Un `checks_passed` de una continuación es tan integrable como
  uno normal, con revisión humana.

#### Topes de cadena

El bridge no tiene presupuesto compartido entre encargos, así que la cadena se contabiliza
aquí. Se suma el `bob_cost` del encargo raíz y de todas sus continuaciones, buscándolas en
`state_dir` (no solo en los enlaces).

| Campo del JSON del encargo | Por defecto | Techo |
|---|---|---|
| `max_continuations` | 1 (0 prohíbe continuar) | `limits.max_continuations` de config.json, o 3 |
| `chain_max_cost` | `max_cost × (1 + max_continuations)` | `limits.chain_max_cost`, o `2 × limits.max_cost` |

- Se validan al lanzar el encargo raíz (`run`), cuando aún no se ha gastado nada.
- Las opciones `--chain-max-cost` y `--max-continuations` de `continue` solo pueden
  **bajar** el valor del encargo. En un encargo antiguo sin esos campos lo fijan, dentro
  del techo.
- El `max_cost` de la continuación es el menor entre `--max-cost` (o el del padre),
  `limits.max_cost` y lo que queda de `chain_max_cost`. Si quedan menos de 0,1, se rechaza:
  el primer turno ya cuesta el prompt fijo, unos 0,05–0,09.
- Bob se pasa como mucho el coste de un turno, así que la cadena también puede pasarse de
  `chain_max_cost` en ese margen.
- Un `chain.lock` en el directorio del encargo raíz impide dos `continue` simultáneos de la
  misma cadena. Si el proceso que lo tenía ha muerto, el lock se recupera.
- Las continuaciones que no llegan a Bob (clave, licencia, `patch_apply_failed`) no
  consumen una continuación.

`result.json` enlaza la cadena en `chain`:

| Dónde | Campos |
|---|---|
| Continuación | `root_job`, `parent_job`, `index`, `max_continuations`, `chain_max_cost`, `spent_before`, `remaining_before`, `verification`, `parent_tree`, `cumulative_cost`, `chain_total_cost` |
| Padre | `children` |
| Raíz | `cumulative_cost` y `chain_max_cost` |

### Por qué no `bob run --resume <task_id>`

Bob Shell 2.0.7 tiene `-r, --resume [task-id]` y el `task_id` está en `stats`. Leyendo el
bundle (sin gastar; ver `VALIDATION.md`) se ve lo siguiente:

- Exige que el task pertenezca al mismo `--workspace`. Los worktrees de los encargos se
  retiran, así que habría que recrear el mismo path.
- Recarga **todo** el historial, de modo que cada turno reenvía la ventana completa (74k
  tokens en el brazo B, frente a los 26–45k del prompt fijo de un encargo nuevo).
- Restaura el gasto acumulado (2,10). Con el techo de 2 del bridge, Bob cortaría tras el
  primer turno. Continuar exigiría un `--max-cost` mayor que el techo, que no se toca.

`continue` es por eso el camino soportado. `--resume` no se ha probado con gasto real.

## API key de Bob

La API key es lo que permite delegar: Bob Shell headless (`bob run`) solo se autentica con
`BOB_API_KEY`; no hay login interactivo posible dentro de un encargo. Si la clave deja de
valer, **todas** las sesiones de Claude que delegan se paran a la vez.

### De dónde sale la clave

`delegate` usa una única fuente, por este orden, y descarta cualquier `BOB_API_KEY` o
`BOBSHELL_API_KEY` heredado de la sesión (Bob 2.0.7 se niega a arrancar si ambas existen y
difieren):

1. Llavero de macOS: contraseña genérica, servicio `claude-bob-bridge`, cuenta `BOB_API_KEY`.
2. `.env` del bridge (texto plano, heredado).

`BRIDGE_KEY_SOURCE` (`keychain`, `dotenv`, `none`) dice cuál ganó; aparece en
`delegate doctor` y en `preflight.key_source` de cada `result.json`. Nunca el valor.

### Preflight y `delegate doctor`

Antes de crear el worktree, el adaptador hace **una** llamada
`GET {gateway}/admin/v1/profile` (por defecto `https://api.us-east.bob.ibm.com`) con la cabecera
`Authorization: apikey …`, la misma que Bob hace al arrancar (medido en el bundle y en los
logs de 2.0.7). Sin inferencia, sin coste, <1 s:

- 401/403 en el perfil → se confirma con `GET /inference/v1/model/info` (gratis, Bob lo pide
  al arrancar). Si responde 200 es una clave **Inference** válida (`key_type: inference`);
  si no, `auth_failed` con la respuesta del gateway (p. ej. «API Key revoked or access denied»).
- Perfil 200 → clave **General** (`key_type: general`).
- Varios equipos sin `team_id` → `team_id_required`.
- Perfil no interno y licencia sin aceptar (ni `accept_license`) → `license_required`.
- Gateway inalcanzable → `unverified`: el encargo sigue y Bob decide (un proxy o TLS de
  Python no bloquea). Si Bob falla igualmente por clave o licencia, su stderr se clasifica
  con los mismos estados.

Se desactiva con `"preflight_auth": false` (no recomendado). El resultado, sin la clave, se
guarda en `state_dir/auth-status.json`, que lee la auditoría semanal.

```bash
./delegate doctor
```

Devuelve versión de Bob, si está validada, flags de `bob run` que falten, origen de la clave,
estado HTTP, licencia y caducidad de la instancia (`expires_at`), con exit 0 (ok), 1 o 3.

`doctor` y el preflight informan también de la **forma** de la clave en `key_shape`:
longitud y si tiene espacios, saltos de línea, comillas o caracteres no ASCII. Nunca el
valor. Si algo de eso aparece, añaden un aviso en `warnings`: casi siempre es una clave mal
pegada. Como referencia, la clave General con la que se validó el bridge mide 151 caracteres.

### Gateway y región

Bob tiene gateways regionales: `api.us-east`, `api.eu-de` y `api.jp-tok` `.bob.ibm.com`,
con sus webs `bob.ibm.com`, `eu-de.bob.ibm.com` y `jp-tok.bob.ibm.com` (encontrados el
14-dic-2026; puede haber más). Bob Shell usa us-east salvo que se indique otro con
`--gateway-url`, `BOB_GATEWAY_URL` o `gatewayUrl` en `~/.bob/settings/settings.json`.

El adaptador elige el gateway con el mismo orden que Bob (`BOB_GATEWAY_URL`, luego
`gateway_url` en config.json, luego `gatewayUrl` de los ajustes de Bob, luego us-east), lo usa
en el preflight y **se lo pasa a Bob** como `BOB_GATEWAY_URL`. Hasta v0.2.2, `gateway_url`
solo cambiaba el preflight y Bob seguía en us-east.

Medido el 14-dic: una clave creada en us-east es aceptada en `/admin/v1/profile` por los tres
gateways. Un 401 en el perfil **no** se explica por la región: es una clave caducada,
revocada, de otra instancia o mal copiada. Aun así, si entras en Bob por la web de otra región,
pon su gateway en `gateway_url` para que el trabajo vaya a esa región.

### Diagnosticar un 401

1. No reintentes: con la misma clave fallarán todas las sesiones.
2. `./delegate doctor` y mira `auth.reason`, `auth.detail`, `auth.key_shape` y `auth.warnings`.
3. Si `key_shape.length` es **128** y `key_source` es `keychain`, la clave está cortada: se
   guardó con el comando que daban estas instrucciones hasta v0.2.3. Guárdala otra vez con
   `guardar-clave`; no hace falta crear otra si aún tienes la clave entera.
4. Si `key_shape` es mucho más corta que la referencia o marca espacios o comillas, la clave
   se copió mal: es habitual copiar el nombre o el identificador de la clave en vez de la
   clave, que la web suele enseñar una sola vez al crearla.
5. Si la forma es normal, crea una clave nueva en la instancia y el equipo con los que usas
   Bob, y guárdala como en «Renovar la API key».
6. `key_source` dice de dónde la leyó el bridge: si es `dotenv`, el Llavero estaba vacío y
   se usó el `.env`, que puede tener una clave antigua. Al revés también: mientras haya una
   entrada en el Llavero, gana al `.env` aunque esté cortada.

Que Bob funcione en el IDE o en el terminal interactivo no demuestra que la clave valga: ahí
puede usar el inicio de sesión SSO. `bob run` (headless) solo acepta `BOB_API_KEY`.

### Tipos de clave

Bob ofrece dos (https://bob.ibm.com/docs/ide/account/api-keys); ambas valen para el bridge:

| Tipo | Alcance | Con Bob Shell |
|---|---|---|
| General | Usuario + instancia; varios servicios | Si ve más de un equipo, exige `team_id` en config.json |
| Inference | Instancia + un equipo; solo inferencia | Sin `team_id`; no puede leer el perfil, así que la licencia debe constar aceptada |

La clave en uso desde el 11-dic es General con un solo equipo (no necesita `team_id`).

### Renovar la API key (lo hace el usuario)

1. Entra en Bob con tu cuenta (https://bob.ibm.com, o la web de tu región, como
   https://eu-de.bob.ibm.com), abre la gestión de API keys de tu
   instancia/equipo y crea una clave nueva. Revoca la anterior si sigue listada.
2. Guárdala en el Llavero con el script del bridge. La pide sin mostrarla, no deja rastro
   en el historial y comprueba que lo guardado es idéntico a lo pegado:

   ```bash
   ~/claude-bob/bridge/guardar-clave
   ```

   **No uses `security add-generic-password … -w`** con la clave pedida por teclado: guarda
   solo los primeros 128 caracteres, sin avisar, y las claves de Bob miden unos 150. Es lo
   que indicaban estas instrucciones hasta v0.2.3.

3. Comprueba: `./delegate doctor` debe dar `"status": "ok"` y `key_source: keychain`.
4. Borra la copia en claro: `rm ~/claude-bob/bridge/.env` (doctor avisa si aún existe).
   Revisa también si `~/.bob/.env` contiene una clave antigua.

Rotación: repite 1–4; la clave nueva sustituye a la anterior. El gateway no expone la
caducidad de la clave, solo la de la instancia (`expires_at`): el preflight avisa si faltan
menos de 14 días y la auditoría semanal lo repite junto con el último estado de la clave.

## Revisión e integración

Revisa changes.patch y los archivos del worktree. Confirma que el source esté limpio
y que HEAD siga siendo base_commit. Comprueba antes de aplicar:

```bash
git -C /ruta/al/proyecto apply --check /ruta/al/job/changes.patch
git -C /ruta/al/proyecto apply /ruta/al/job/changes.patch
```

Ejecuta de nuevo las verificaciones pertinentes en el source antes de commit/push.
No apliques un patch fallido sin revisar. Si Bob creó commits pese a las instrucciones,
el runner devuelve workspace_policy_failed; no integra automáticamente.

Cuando termines, revisa si deseas conservar los cambios y retira manualmente el worktree
con `git worktree remove`; si está sucio Git lo rechazará. No uses force hasta haber
preservado lo que necesites. La limpieza de ramas y logs queda a tu criterio.

## Límites prácticos

Un worktree separa cambios Git; NO es una sandbox. Bob agent comparte permisos y entorno
del usuario y los worktrees comparten metadatos Git. Los prompts no impiden escrituras
externas, commits o acceso a secretos. Usa solo repositorios confiables. Para aislamiento
de permisos real, añade un contenedor/usuario restringido en una iteración posterior.
El runner elimina BOB_API_KEY del entorno de checks, pero Bob sí la recibe y otros env
vars se heredan. Logs y prompts pueden contener datos del proyecto.

En macOS/Linux se termina el grupo de procesos del encargo al finalizar, fallar o
cancelar por Ctrl-C, incluyendo hijos que sigan en ese grupo. Procesos que se separen
mediante otra sesión, servicios remotos o contenedores no quedan cubiertos. Un SIGKILL
al adaptador puede impedir la limpieza. El coste se limita por Bob, no por contabilidad
independiente del runner; entre varias tareas no se impone un presupuesto global.

## Pruebas locales

```bash
python3 -m unittest discover -s tests -v
```

Las pruebas no requieren API key real ni consumen Bobcoins. Verifican fallos,
rechazos, JSON, cambios, checks y limpieza de procesos mediante un ejecutable simulado.

## Próxima iteración

Tras validar el primer encargo real, la misma lógica puede exponerse mediante MCP.
Un servicio de tareas necesitaría ejecución asíncrona, registro persistido, cancelación,
reanudación por task_id y un presupuesto acumulado. No se incluye un servidor MCP ficticio
ni comandos para registrar uno que no existe.

Fuentes oficiales consultadas el 2 de octubre de 2026:
- https://bob.ibm.com/docs/shell/getting-started/start-bobshell-non-interactive
- https://bob.ibm.com/docs/shell/core-concepts/tools
- https://code.claude.com/docs/en/memory

La política de CLAUDE.md guía la delegación; los controles implementados por Python
validan los argumentos antes de lanzar Bob. Ninguno equivale a aislamiento del sistema.
