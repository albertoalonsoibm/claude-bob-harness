---
name: claude-o-bob
description: Decide, con reglas fijas y explicadas, si una tarea la hace Claude, se pasa a IBM Bob (con qué modo y qué tope de coste) o hay que hacerla en Bob IDE, y prepara el encargo para Bob. Úsala siempre que el usuario pregunte si algo se puede o conviene pasar a Bob, pida delegar, enviar o encargar algo a Bob, pida extraer texto o tablas de documentos (PDF, Word, PowerPoint, Excel, escaneados), o pida preparar una carpeta para Bob o activar Git en ella.
---

# Claude o Bob

Esta skill reparte el trabajo entre Claude e IBM Bob con unas reglas fijas, para que la decisión sea **siempre la misma ante la misma petición** y se pueda explicar. No necesita programas: tú aplicas las reglas.

## Paso 0. Lee la configuración del usuario

Lee `mi-configuracion.md`, en esta misma carpeta. Ahí el usuario indica:
- **sus modos de Bob:** qué nombre tiene el modo para cada tipo de tarea;
- **sus sistemas con MCP:** nombres de sistemas externos que se tocan por MCP;
- **los topes de coste** por tipo de tarea;
- **si tiene el bridge** (el programa que lanza encargos a Bob desde Claude Code) y dónde está.

Si un dato falta o está vacío, usa el valor por defecto que indica ese mismo archivo. No preguntes nada que ya esté ahí.

## Paso 1. Prepara la petición

Trabaja con la petición tal como la escribió el usuario, más los archivos que mencione.

Antes de comparar con las reglas, ponla en minúsculas y sin tildes. Busca las señales por su **significado**, no por palabras exactas: «sácame el texto de los PDF» es una extracción, igual que «extrae el texto».

## Paso 2. Aplica las reglas EN ESTE ORDEN y quédate con la primera que se cumpla

| # | Regla | Se cumple si… | Decisión |
|---|---|---|---|
| R1 | Premium Packages | La tarea necesita modernizar o migrar Java (Java EE, WebSphere, WebLogic, JBoss, Spring, Liberty), DevSecOps (SAST, DAST, SBOM, supply chain, superficie de ataque), mainframe Z (COBOL, JCL, z/OS, CICS, PL/I) o IBM i (RPG, AS/400, iSeries, CL). **Excepción:** si lo que se pide es extraer texto de un *documento* que habla de esos temas, no aplica: sigue con las demás reglas | **Bob IDE**. Esos paquetes no llegan a Bob cuando se le encarga algo desde Claude Code |
| R2 | Escribir en sistemas reales | Nombra MCP, FileNet, CP4BA, legal hold, w3, Content Platform/Manager/Cortex **o un sistema de la lista del usuario**, **y** pide crear, borrar, eliminar, modificar, actualizar, subir o mover algo allí | **Claude**, riesgo **alto**. Nunca se delega: Bob ejecuta las herramientas MCP sin pedir permiso. Claude propone cada acción y el usuario la aprueba |
| R3 | Tarea compleja | Pide arquitectura, diseño, estrategia, planificar, integrar varios sistemas, decidir o comparar entre opciones, o es ambigua («mejora esto», «lo que veas», «propón ideas», «haz que funcione», «¿qué opinas?») | **Claude**. Nombrar FileNet en una pregunta de diseño no la convierte en R2b |
| R2b | Consultar un sistema real (va después de R3 a propósito: una pregunta de diseño que nombra FileNet es diseño, no una consulta) | Nombra MCP, uno de los sistemas anteriores o uno de la lista del usuario, y solo pide **leer o consultar** | **Bob** con el modo de **consulta MCP**, riesgo **alto**. El encargo se limita a lecturas. Avisa: «Modo con MCP: puede tocar sistemas reales» |
| R4 | Duda o cambio mínimo | Es una pregunta («qué», «cómo», «por qué», o acaba en «?») y no pide implementar ni extraer nada; o el propio usuario lo presenta como una errata, un cambio de una línea o renombrar algo | **Claude**. Delegar cuesta más que hacerlo |
| R5 | Extraer documentos | Pide extraer, convertir, volcar, sacar, pasar a Markdown, texto, CSV o JSON, o hacer OCR, **y** se trata de documentos: PDF, Word, PowerPoint, Excel, facturas, contratos, escaneados, presentaciones, o archivos con esas extensiones | **Bob** con el modo de **documentos** |
| R6 | Implementación acotada | Pide implementar, añadir, corregir, arreglar, encontrar y arreglar un fallo, refactorizar, documentar, crear o generar algo concreto (un archivo, una función, un endpoint, un Dockerfile, un README) **o** con un criterio comprobable (tests, «que pase», «debe devolver…»), **y** hay un proyecto o carpeta de trabajo | **Bob** con un modo de implementación de la configuración: recórrelos **en el orden de la lista** y elige el primero cuyo tema aparezca en la petición, por significado y no por palabra exacta (por ejemplo, «tests» → el de tests). Si el tema de ninguno aparece: **Claude**, y propón al usuario crear en Bob un modo de implementación general sin MCP |
| R7 | Nada de lo anterior | — | **Claude** |

Antes de elegir un modo de Bob, comprueba estas tres cosas:
- **El modo debe existir.** Si el usuario puede consultar su lista de modos y el modo no está, la decisión pasa a ser **Claude** y le dices que añada o corrija el nombre en `mi-configuracion.md`.
- **Un modo de implementación nunca puede traer MCP.** Si la configuración dice que lo trae, sáltalo.
- **Sin proyecto o carpeta de trabajo:** R6 y R2b pasan a **Claude**. R5 se mantiene como Bob, pero el encargo no se prepara hasta que el usuario indique la carpeta con los documentos; avísalo.

**Riesgo:**
- **bajo:** se lo queda Claude, o Bob solo lee;
- **medio:** Bob puede editar archivos o ejecutar comandos en una copia del proyecto, que no es un entorno aislado;
- **alto:** hay MCP, es decir, sistemas reales.

## Paso 3. Enseña la decisión con esta tarjeta, siempre igual

```
Decisión: <Claude | Bob · modo <nombre> | Bob IDE>
Regla: <R1…R7> — <nombre de la regla>
Por qué: <una frase>
Riesgo: <bajo | medio | alto>
Tope de coste: <número, solo si va a Bob>
Avisos: <solo si los hay>
```

## Paso 4. Actúa según la decisión

- **Claude:** haz la tarea tú, con normalidad.
- **Bob IDE:** explica en una línea por qué, y prepara un texto que el usuario pueda pegar en Bob IDE.
- **Bob:** prepara el encargo con estas partes:
  - **Objetivo:** lo que pidió el usuario, sin reinterpretarlo.
  - **Criterio de aceptación:** cómo se sabe que está bien hecho.
    - Para documentos: un archivo de texto por documento con todo su contenido, las tablas con las mismas filas y columnas, sin tocar los originales, sin instalar nada, sin red y escribiendo solo en una carpeta `extracted/`.
    - Para implementación: un cambio mínimo, tests que lo cubran y nada fuera de lo pedido.
    - Para consultas MCP: **solo lecturas**.
  - **Modo**, **tope de turnos** (25 si la configuración no dice otra cosa) y **tope de coste** según la tabla del paso 5.

  Después:
  - **Si el usuario tiene el bridge** (según `mi-configuracion.md`): primero comprueba la carpeta como explica el **paso 4b**. Después enséñale el encargo y **pregúntale si lo lanzas**, porque gasta su presupuesto de Bob. Solo con su sí, lánzalo con el bridge. Al terminar, cuéntale el resultado: estado, coste, qué archivos cambió Bob y si las comprobaciones pasaron. Que Bob diga «success» no basta: revisa lo que entregó.
  - **Si no tiene el bridge:** dale el encargo en un bloque listo para copiar y pegar en Bob, y dile qué modo elegir allí.
  - **Si no tiene el bridge pero quiere que lances tú los encargos:** ofrécele instalarlo. Hazlo solo si te lo pide:
    - Usa **siempre la versión `v0.2.4`** de https://github.com/albertoalonsoibm/claude-bob-harness, nunca la rama principal: `git clone --branch v0.2.4 --depth 1 https://github.com/albertoalonsoibm/claude-bob-harness.git ~/claude-bob`. El bridge queda en `~/claude-bob/bridge`.
    - Sigue el README de `bridge/` paso a paso, contándole qué hace cada paso y **pidiendo permiso antes de cada uno**.
    - Comprueba antes que tiene Python 3.10 o superior, Git y Bob Shell. Si falta algo, díselo y para.
    - **La API key la guarda el usuario**, ejecutando él mismo `~/claude-bob/bridge/guardar-clave` en la app Terminal; tú no la tocas ni ejecutas ese script. No le des nunca `security add-generic-password … -w`: corta la clave a 128 caracteres sin avisar. Después compruébalo con `delegate doctor`.
    - **Si `delegate doctor` da `auth_failed` (HTTP 401):** no reintentes ni preguntes primero por la región, que no suele ser la causa. Mira en su salida `auth.key_shape` y `auth.warnings`, que describen la clave sin mostrarla:
      - si mide **justo 128** y `auth.key_source` es `keychain`, está cortada: se guardó con el comando que daban las versiones anteriores. Pídele que la guarde otra vez con `guardar-clave`. Si su bridge no trae ese script, es anterior a v0.2.4: ofrécele actualizarlo;
      - si mide mucho menos de unos 150 caracteres o tiene espacios o comillas, se pegó mal: pídele que cree una clave nueva, la copie **entera** (no el nombre ni el identificador) y la guarde otra vez;
      - si la forma es normal, está caducada, revocada o es de otra instancia: pídele que cree una nueva en la instancia y el equipo con los que usa Bob;
      - si `auth.key_source` es `dotenv`, el Llavero está vacío y se está usando un `.env` que puede tener una clave antigua: díselo;
      - que Bob le funcione en el IDE o en el terminal interactivo no demuestra que la clave valga: ahí usa su inicio de sesión. `bob run` solo acepta la API key.
    - **Si el usuario entra en Bob por la web de otra región** (por ejemplo `eu-de.bob.ibm.com` o `jp-tok.bob.ibm.com`), ofrécele poner `"gateway_url": "https://api.<región>.bob.ibm.com"` en el `config.json` del bridge, con su sí, y repite `delegate doctor`.
    - Al terminar, cambia en `mi-configuracion.md` «Tengo el bridge» a **sí** y la carpeta a `~/claude-bob/bridge`.

## Paso 4b. Antes de lanzar con el bridge: la carpeta tiene que ser un repositorio Git

El bridge solo trabaja sobre un **repositorio Git**. Lo usa para hacerle a Bob una copia aislada de la carpeta, saber desde qué punto partió y entregar en un patch exactamente lo que cambió. Si la carpeta no cumple, el bridge rechaza el encargo, así que **compruébalo antes de pedir el sí para lanzarlo**. Sin bridge (el usuario pega el encargo en Bob) nada de esto hace falta: sáltate este paso.

**Mucha gente confunde Git con GitHub.** Cada vez que este paso le pida algo al usuario, explícaselo en una o dos frases, con estas ideas:
- **Git** es un programa que guarda en tu Mac un **historial de versiones** de una carpeta: fotos fijas del contenido, llamadas *commits*. Vive en una carpeta oculta `.git` dentro de la propia carpeta. No sube nada a internet ni necesita cuenta.
- **GitHub** es una **web** para guardar copias de esos historiales en internet y compartirlas. El bridge **no la necesita** y nunca sube nada.
- Bob solo ve **lo que está guardado en la última foto**. Lo que el usuario cambie después, o lo que esté en la lista de ignorados (`.gitignore`), Bob no lo recibe.

Comprueba, en este orden, con comandos que solo leen, y para en el primero que falle:

| # | Comprobación | Comando | Si falla |
|---|---|---|---|
| 1 | Git está instalado | `git --version` | Explícale que falta Git y que en el Mac lo instala él con `xcode-select --install` (abre una ventana de Apple). Tú no lo instalas. Mientras, ofrécele el camino de pegar el encargo en Bob |
| 2 | La carpeta es la raíz de un repositorio | `git -C <carpeta> rev-parse --show-toplevel` | Si da error, **no es un repositorio**: ofrécele crearlo (abajo). Si devuelve **otra** carpeta, la suya está **dentro** de un repositorio mayor: no crees otro dentro; propón usar esa raíz como carpeta del encargo |
| 3 | Tiene al menos una foto (commit) | `git -C <carpeta> rev-parse --verify HEAD` | Ofrécele hacer la primera foto (pasos 3 a 5 de abajo) |
| 4 | Está «limpia»: nada cambiado desde la última foto | `git -C <carpeta> status --porcelain` | Enséñale la lista de archivos cambiados y explícale que Bob no vería esos cambios. Ofrécele hacer una foto nueva con ellos, con su sí. **Nunca** descartes, borres ni guardes aparte (`stash`) sus cambios por tu cuenta |
| 5 | El bridge admite esa carpeta | Lee `allowed_repos` en el `config.json` del bridge | Si no la admite, díselo y ofrécele añadirla a la lista, con su sí. No cambies nada más de ese archivo |

**Crear el repositorio, guiado.** Hazlo solo si el usuario dice que sí, y **pide permiso antes de cada paso**, contándole qué hace:

1. **Explica** qué va a pasar: «Voy a activar Git en esta carpeta. Se crea una carpeta oculta `.git` con el historial; tus archivos no cambian, no se sube nada a internet y no necesitas cuenta en GitHub. Para deshacerlo basta con borrar esa carpeta `.git`.»
2. **Activa Git:** `git -C <carpeta> init`.
3. **Revisa qué entraría en la primera foto:** `git -C <carpeta> status --short --untracked-files=all`. Enséñale la lista y señala lo que **no debería ver Bob**: contraseñas, claves, archivos `.env`, datos personales, copias de seguridad o archivos enormes que no hagan falta. Propón escribir esos nombres en un archivo `.gitignore` y créalo solo con su sí. Recuérdale que **todo lo que entre en la foto se le dará a Bob**.
4. **Firma de las fotos.** Git pide un nombre y un correo para firmar cada foto. Compruébalo con `git -C <carpeta> config user.name` y `git -C <carpeta> config user.email`. Si falta, pregúntale qué quiere poner (no tiene que ser real: se queda en su Mac) y guárdalo **solo para esta carpeta**, con `git -C <carpeta> config user.name "…"` y `git -C <carpeta> config user.email "…"`, sin `--global`.
5. **Haz la primera foto:** `git -C <carpeta> add -A` y `git -C <carpeta> commit -m "Punto de partida antes de Bob"`.
6. **Comprueba** de nuevo las filas 2 a 4 de la tabla y dile en una frase que la carpeta ya está lista.

**Nunca**, en este paso: añadas un remoto, hagas `push`, crees una cuenta o un repositorio en GitHub, ni cambies la configuración global de Git del usuario.

**Después del encargo**, explícale que lo que entregó Bob es un **patch**: una lista de cambios sobre esa foto. Aplicarlo a su carpeta y hacer una foto nueva lo decide él.

## Paso 5. Topes de coste por defecto

Úsalos si `mi-configuracion.md` no dice otra cosa. Bob cobra por cada vuelta de trabajo, unos 0,06–0,09 por vuelta, y se para al pasar el tope: puede pasarse como mucho el coste de una vuelta. Un tope demasiado bajo no ahorra nada: corta un trabajo que igualmente se paga.

| Tipo de encargo | Tope |
|---|---|
| Consulta o respuesta corta, sin editar | 0,3 |
| Cálculo con la respuesta en un archivo | 1,0 |
| Corregir un fallo, refactorizar, implementación pequeña, documentar, extraer documentos | 1,5 |
| Implementación grande con muchos tests en un proyecto real | más de 2: avisa al usuario de que quizá haya que subir el límite |

## Reglas que no te saltas nunca

1. **No toques la API key de Bob:** no la leas, no la escribas, no la pidas por el chat y no la pongas en un comando. Si falta o falla, dile al usuario que la renueve él siguiendo su guía; si `delegate doctor` da un 401, sigue el diagnóstico del paso 4.
2. **No lances nada en Bob sin el sí del usuario**, y no reintentes un encargo fallido por tu cuenta.
3. **Escribir en sistemas reales por MCP nunca se delega** (regla R2).
4. **No subas nada a internet con Git:** ni remotos, ni `push`, ni GitHub. Y no hagas fotos (commits) ni descartes cambios del usuario sin su sí.
5. **Si dudas entre dos reglas**, quédate con la que va antes en la tabla y dilo en «Avisos».
