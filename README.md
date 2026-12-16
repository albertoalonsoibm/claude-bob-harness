# claude-bob-harness

Herramientas para que **Claude Code** reparta trabajo con **IBM Bob**: Claude decide y revisa, y Bob ejecuta encargos concretos con topes de coste y verificación.

> **Proyecto experimental. No es un producto oficial de IBM.** El bridge ejecuta Bob Shell y comandos con tus permisos y maneja tu API key de Bob. Revisa el código antes de instalarlo y usa siempre una versión etiquetada.

![Claude + Bob, capa a capa](docs/capas.png)

## Qué hay en el repo

| Carpeta | Qué es | Para quién |
|---|---|---|
| [skill-sin-codigo/](skill-sin-codigo) | La skill **claude-o-bob**: las reglas de reparto escritas en texto, más un archivo de configuración y una [guía paso a paso](skill-sin-codigo/GUIA.md) | Cualquiera. No hace falta programar |
| [router/](router) | El **router** en Python: las mismas reglas, deterministas, con tests, log de decisiones y configuración de modos y sistemas MCP. Incluye una skill y el comando `/route` para Claude Code | Gente técnica |
| [bridge/](bridge) | El **bridge**: lanza los encargos en Bob Shell. Valida la API key, trabaja en una copia aislada del proyecto, aplica topes, sella el patch y pasa los checks. Incluye `verify` y `continue` | Gente técnica |
| [docs/](docs) | El diagrama por capas y su fuente editable (`capas.yaml`) | — |

**El router y la skill deciden; el bridge ejecuta.** Puedes usar solo la skill o el router: te dirán qué hace Claude, qué va a Bob y qué va a Bob IDE, y te prepararán el encargo para pegarlo en Bob. El bridge solo hace falta si quieres que Claude lance los encargos por ti.

## Empezar

- **Sin conocimientos técnicos:** descarga `claude-o-bob.zip` y `GUIA.pdf` de la [última versión publicada](https://github.com/albertoalonsoibm/claude-bob-harness/releases/latest) y sigue la guía.
- **Con conocimientos técnicos:** clona una versión etiquetada y sigue los README de [router/](router/README.md) y [bridge/](bridge/README.md):

  ```bash
  git clone --branch v0.2.4 --depth 1 https://github.com/albertoalonsoibm/claude-bob-harness.git ~/claude-bob
  ```

  El bridge queda en `~/claude-bob/bridge`, que es donde el router lo busca por defecto.

## Versiones

| Versión | Contenido |
|---|---|
| `v0.2.0` | Router, bridge y skill sin código juntos en un único repo, más el diagrama por capas |
| `v0.2.1` | La skill comprueba Git antes de lanzar con el bridge y guía la creación del repositorio; la guía explica que Git no es GitHub |
| `v0.2.2` | Bridge validado con Bob Shell 2.1.0, la última versión publicada |
| `v0.2.3` | El bridge pasa a Bob el gateway configurado; `delegate doctor` describe la forma de la clave; la guía y la skill explican cómo resolver un 401 |
| `v0.2.4` | La API key se guarda con `guardar-clave`: el comando anterior la cortaba a 128 caracteres y Bob respondía 401; `delegate doctor` detecta ese corte |

Antes de esta versión, el bridge se publicó como `claude-bob-bridge v0.1.0`, en un repo que ahora está archivado.

Validado con Bob Shell 2.0.5, 2.0.7 y 2.1.0 (la última, a 14-dic-2026). Si actualizas Bob, comprueba `bob run --help` y ejecuta `delegate doctor`.
