# Claude o Bob: guía paso a paso

Esta guía es para ti aunque no hayas programado nunca. En 10 minutos tendrás a Claude decidiendo solo qué trabajo le pasa a IBM Bob y cuál se queda él.

---

## 1. ¿Qué es esto?

Tienes dos asistentes de inteligencia artificial:

- **Claude** (en la app Claude Code): piensa, diseña, revisa y coordina.
- **IBM Bob**: hace bien encargos concretos, como sacar el texto de documentos o corregir un fallo en un programa.

**«Claude o Bob»** es un pequeño manual de instrucciones que le das a Claude. Con él, cada vez que le pidas algo, Claude decide con unas reglas fijas:

- **lo hago yo**;
- **se lo paso a Bob**, con qué modo y cuánto puede gastar como máximo;
- **esto hay que hacerlo en Bob IDE** (la aplicación de escritorio de Bob).

Y te enseña la decisión en una tarjeta, explicando por qué.

> No hay que programar nada ni usar GitHub. Son dos archivos de texto dentro de una carpeta. (Si más adelante instalas el bridge, usará **Git**, que no es lo mismo que GitHub: lo explica el apartado 9.)

---

## 2. Cómo encaja todo

![Claude + Bob, capa a capa](../docs/capas.png)

El diagrama se lee de arriba abajo, siguiendo los números:

1. **Tú** le pides algo a **Claude**, en la app Claude Code.
2. Claude pasa la petición por la **skill claude-o-bob** (o por el router, la versión con código), que decide quién la hace: Claude, Bob o Bob IDE. Si va a Bob, también decide con qué **modo** y con qué **tope de coste**.
3. Si va a Bob y tienes el **bridge**, Claude le entrega el encargo. Si no lo tienes, te da el texto para que lo pegues tú en Bob.
4. El bridge saca la **API key** del Llavero, prepara una copia aislada del proyecto y lanza **Bob Shell**, que es Bob trabajando sin ventanas, con los topes puestos.
5. Al terminar, el bridge **sella** lo que cambió Bob en un patch, pasa las comprobaciones y devuelve a Claude el **patch y su estado**. Claude lo revisa y te lo cuenta. Aplicarlo al proyecto lo decides tú.

**Las tres capas de tu Mac**

| Capa | Qué es | Quién la instala |
|---|---|---|
| 1 · Claude Code | La app. Aquí viven Claude y la skill que decide | Tú (apartado 4) |
| 2 · Bridge | Un programa opcional que lanza los encargos a Bob y los vigila | Claude, si se lo pides (apartado 8) |
| 3 · Bob Shell | Bob sin ventanas. Hace el trabajo | Viene con Bob |

**Qué es un modo de Bob.** Es una **especialidad** de Bob, por ejemplo documentos, tests o depuración. Cada modo trae unos **grupos de herramientas** que dicen qué puede hacer:

| Grupo | Permite |
|---|---|
| `read` | Leer archivos |
| `edit` | Cambiar archivos |
| `execute` | Ejecutar comandos en tu Mac |
| `mcp` | Usar servidores MCP, es decir, tocar sistemas reales |

Por eso la skill nunca elige para programar un modo con `mcp`.

**Qué es un servidor MCP.** Es un **conector** que deja a un asistente trabajar con un sistema real, como FileNet, Jira o una base de datos. Hay dos sitios donde pueden estar:

- **Los de Claude** piden tu aprobación en cada uso (flecha azul).
- **Los de Bob**, si el modo trae `mcp`, actúan **sin preguntar** (flecha roja). Por eso cambiar o borrar algo en un sistema real **nunca se pasa a Bob**: se queda en Claude, que te pide permiso.

**Fuera de tu Mac** están el **servidor de Bob**, que comprueba tu API key y cobra cada encargo según lo que trabaje; los **sistemas reales**; y **Bob IDE**, la aplicación de escritorio de Bob, donde pegas el texto que te da Claude cuando hacen falta los Premium Packages.

---

## 3. Qué necesitas

- La app **Claude** con la pestaña **Code** (Claude Code).
- El archivo **`claude-o-bob.zip`** que te han pasado.
- **IBM Bob**, solo si quieres que Claude le pase trabajo. Para ver las decisiones no hace falta.

---

## 4. Instalarlo (elige una opción)

### Opción A: que lo instale Claude (la más fácil)

1. Abre la app **Claude** y ve a la pestaña **Code**.
2. Arrastra el archivo **`claude-o-bob.zip`** a la ventana del chat.
3. Escribe:
   > Instala esta skill en mi carpeta de skills de Claude (~/.claude/skills) y comprueba que ha quedado la carpeta claude-o-bob con su SKILL.md.
4. Si Claude te pide permiso para crear archivos, dale a **Permitir**.
5. Cierra la conversación y **abre una nueva**. Las skills se cargan al empezar una conversación.

### Opción B: a mano con el Finder (Mac)

1. Haz **doble clic** en `claude-o-bob.zip`. Aparece una carpeta llamada **`claude-o-bob`**.
2. En el Finder, pulsa **Cmd + Mayúsculas + G** (menú *Ir* → *Ir a la carpeta…*).
3. Escribe `~/.claude` y pulsa **Intro**.
4. Si dentro hay una carpeta **`skills`**, ábrela. Si no la hay, créala: clic derecho → *Nueva carpeta* → nómbrala `skills` → ábrela.
5. **Arrastra** la carpeta `claude-o-bob` dentro de `skills`.
6. Abre una **conversación nueva** en Claude Code.

> La carpeta `.claude` está oculta: por eso hay que llegar con «Ir a la carpeta».

---

## 5. Comprobar que funciona

En una conversación nueva de Claude Code, escribe:

> ¿Esto lo puede hacer Bob? Extrae el texto y las tablas de los PDF de la carpeta facturas.

Claude debería responder con una tarjeta como esta:

```
Decisión: Bob · modo docling
Regla: R5 — Extraer documentos
Por qué: piden sacar texto y tablas de documentos PDF.
Riesgo: medio
Tope de coste: 1,5
```

Prueba también:

> ¿Esto lo puede hacer Bob? Diseña la arquitectura para conectar nuestro gestor documental con el CRM.

Esta vez la tarjeta debe decir **Decisión: Claude**, con la regla **R3** (tarea compleja).

Si Claude contesta sin tarjeta, añade al final de tu petición: **«usa la skill claude-o-bob»**.

---

## 6. Usarlo en el día a día

No tienes que hacer nada especial: pide las cosas como siempre. Cuando la petición tenga que ver con Bob, Claude enseñará la tarjeta. Estos son los cuatro resultados posibles:

| La tarjeta dice | Qué pasa |
|---|---|
| **Claude** | Claude hace la tarea él mismo. |
| **Bob · modo …** | Claude prepara el encargo para Bob: qué hay que hacer, cómo saber que está bien y cuánto puede gastar. **Antes de enviar nada, te pregunta.** Si no tienes el bridge (ver apartado 8), te da el texto para que lo pegues tú en Bob. |
| **Bob IDE** | Hace falta un paquete especial de Bob (por ejemplo, para modernizar Java o mainframe) que solo funciona en la aplicación Bob IDE. Claude te prepara el texto para pegarlo allí. |
| **Riesgo alto** | La tarea toca sistemas reales, como FileNet. Si es para **cambiar o borrar** algo, **nunca** se pasa a Bob: Claude te propone cada paso y tú lo apruebas. |

**Sobre el coste:** usar la skill no cuesta nada. Lo que cuesta es cada encargo que Bob ejecuta, y por eso cada uno lleva un **tope**. Bob se para al llegar a él, aunque puede pasarse un poco, el coste de una última vuelta de trabajo. Un encargo normal lleva un tope de 1,5.

---

## 7. Personalizarlo para tu Bob

Todo lo personalizable está en **un solo archivo**: `mi-configuracion.md`, dentro de la carpeta `claude-o-bob`.

**La forma fácil:** pídeselo a Claude. Por ejemplo:

> Abre la configuración de la skill claude-o-bob y pon que mis sistemas con MCP son Jira y Salesforce.

> En la configuración de claude-o-bob, mi modo para documentos se llama "extractor-docs".

**A mano:** ve a la carpeta como en la opción B del apartado 4, haz clic derecho en `mi-configuracion.md` → *Abrir con* → **TextEdit**, cambia lo que hay **después de los dos puntos** y guarda.

Qué puedes cambiar:

1. **El nombre de tus modos de Bob.** Míralos en el selector de modos de Bob. Si tu Bob no tiene alguno, déjalo: esas tareas las hará Claude.
2. **Tus sistemas con MCP**, como Jira, Salesforce o una base de datos. Así Claude sabrá que tocarlos es tocar algo real.
3. **Los topes de coste.** Mejor no tocarlos si no te lo piden.
4. **Si tienes el bridge.** Si no sabes qué es, deja **no**.

---

## 8. La API key de Bob (solo si tienes el bridge)

Si en la configuración tienes **«Tengo el bridge: no»**, **sáltate este apartado**: pegas tú los encargos en Bob, y Bob usa tu sesión de siempre.

El **bridge** es un programa que deja a Claude enviar encargos a Bob directamente.

**Instalarlo:** pídele a Claude «instala el bridge de Bob». Lo descarga de un sitio fijo, en una versión concreta, y te va pidiendo permiso en cada paso. Necesitas tener instalados Python, Git y Bob Shell; si te falta algo, Claude te lo dirá. Además, la carpeta en la que trabaje Bob tiene que ser un repositorio Git (apartado 9).

Para lanzar encargos, Bob necesita una **API key**: una contraseña larga que le dice a Bob quién eres y a quién cargar el coste. Si te lo ha instalado alguien técnico, pídele que te ayude con esto la primera vez.

**Conseguir la clave**

1. Entra en la web de Bob con tu cuenta: **bob.ibm.com**, o la de tu región si es otra (por ejemplo, **eu-de.bob.ibm.com**).
2. Busca la sección de **API keys** de tu instancia y crea una nueva. Si te deja elegir el tipo, elige **General**.
3. Cópiala **entera**, con el botón de copiar, en el momento de crearla: normalmente la web solo la enseña esa vez. Es muy larga (unos 150 caracteres). **No copies el nombre ni el identificador de la clave**, y **no la pegues en el chat de Claude ni la guardes en un documento.**

**Guardarla en el Llavero del Mac** (es un lugar seguro):

1. Abre la app **Terminal** (búscala con Cmd + Espacio).
2. Copia y pega esta línea y pulsa **Intro**:
   ```
   ~/claude-bob/bridge/guardar-clave
   ```
3. Te pedirá la clave. Pégala con **Cmd + V** y pulsa **Intro**. **No verás nada mientras la pegas**: es normal, así no queda en pantalla.
4. Debe responder **«Guardada entera en el Llavero»** y cuántos caracteres tiene: unos 150.

Si dice **«no such file or directory»**, tu bridge es anterior a la versión v0.2.4 o está en otra carpeta: pídele a Claude «actualiza el bridge de Bob a la v0.2.4».

**Comprobar que funciona:** pídele a Claude «comprueba el bridge de Bob con delegate doctor». Si todo está bien, dirá **ok**. Claude comprueba la clave sin verla nunca.

**Si Claude dice que Bob rechaza la clave (HTTP 401)**, no lo reintentes: fallará igual hasta que cambie la clave. Pídele a Claude «comprueba el bridge de Bob con delegate doctor». Te dirá cuánto mide la clave que guardaste y si tiene espacios o comillas, **sin enseñártela**:

- **Si mide justo 128 caracteres**, está cortada. Las versiones anteriores de esta guía daban un comando del Llavero que cortaba la clave sin avisar. Guárdala otra vez con los pasos de arriba; si ya no tienes la clave entera, crea una nueva.
- **Si mide mucho menos de 150 caracteres o tiene espacios o comillas**, se copió mal. Crea una clave nueva, cópiala entera y guárdala otra vez en el Llavero.
- **Si la forma es normal**, la clave está caducada, revocada o es de otra instancia. Crea una nueva en la instancia y el equipo con los que usas Bob, y guárdala otra vez.
- **Si entras en Bob por la web de otra región** (como eu-de.bob.ibm.com), díselo a Claude: el bridge tiene que usar el servidor de esa región. La región no suele ser la causa de un 401, pero conviene que coincida.

**Que Bob te funcione en su aplicación no significa que la clave esté bien:** ahí Bob usa tu sesión de siempre. Los encargos del bridge solo usan la clave.

**Cuando caduque o te la cambien**, repite estos mismos pasos con la clave nueva: sustituye a la anterior.

**Si actualizas Bob**, pídele a Claude «comprueba el bridge de Bob con delegate doctor». Te dirá si tu versión de Bob está validada con el bridge. Si no lo está, no lances encargos todavía: avisa a quien te instaló el bridge o pídele a Claude que lo revise.

---

## 9. Git no es GitHub (solo si tienes el bridge)

Para lanzar encargos con el bridge, la carpeta en la que trabaja Bob tiene que ser un **repositorio Git**. Suena técnico y se confunde a menudo con GitHub, pero son cosas distintas:

| | **Git** | **GitHub** |
|---|---|---|
| Qué es | Un **programa** que guarda el historial de versiones de una carpeta | Una **web** para guardar copias de esos historiales en internet y compartirlas |
| Dónde está | En tu Mac, en una carpeta oculta `.git` dentro de tu carpeta | En internet |
| ¿Necesita cuenta? | No | Sí |
| ¿Sube algo a internet? | No | Sí, es para eso |
| ¿Lo necesita el bridge? | **Sí** | **No.** El bridge nunca sube nada |

**Piénsalo como el historial de versiones de un documento**, pero para una carpeta entera. Cada vez que guardas una versión, Git hace una **foto fija** del contenido; esa foto se llama **commit**. Una carpeta está **«limpia»** cuando no has cambiado nada desde la última foto.

**Por qué lo necesita el bridge**

- **Copia aislada:** a partir de la última foto, el bridge le prepara a Bob una copia aparte. Bob trabaja en ella y tu carpeta no se toca.
- **Punto de partida claro:** sabe exactamente desde qué foto empezó Bob.
- **Lo que cambió, en una lista:** al terminar, compara con esa foto y te entrega un **patch**, la lista exacta de cambios. Aplicarlo a tu carpeta lo decides tú.

**Importante: Bob solo ve lo que está en la última foto.** Lo que cambies después, o lo que pongas en la lista de ignorados (un archivo llamado `.gitignore`), Bob no lo recibe. Por eso la carpeta tiene que estar limpia antes de cada encargo.

**No tienes que hacerlo tú.** Antes de lanzar un encargo, Claude comprueba la carpeta. Si no es un repositorio, te lo explica y te ofrece prepararla, **pidiéndote permiso en cada paso**:

1. Activa Git en la carpeta. Tus archivos no cambian; solo aparece la carpeta oculta `.git`.
2. Te enseña la lista de archivos que entrarían en la primera foto y te señala los que **no debería ver Bob**: contraseñas, claves, archivos `.env`, datos personales o archivos enormes. Los que elijas van a la lista de ignorados.
3. Te pregunta un nombre y un correo para **firmar** las fotos. No tienen que ser reales: se quedan en tu Mac, solo para esa carpeta.
4. Hace la primera foto: «Punto de partida antes de Bob».

Si la carpeta ya es un repositorio pero tiene cambios sin guardar, Claude te los enseña y te pregunta si hace una foto nueva con ellos. **Nunca borra ni descarta tus cambios.**

> **¿Me he arrepentido?** Borra la carpeta oculta `.git` (en el Finder, **Cmd + Mayúsculas + .** muestra los archivos ocultos). Tus archivos se quedan como estaban.

> **Sin bridge no hace falta nada de esto.** Si pegas tú el encargo en Bob, cualquier carpeta vale.

---

## 10. Si algo no va bien

| Qué ves | Qué hacer |
|---|---|
| Claude no enseña la tarjeta | Abre una conversación nueva, o añade «usa la skill claude-o-bob» a tu petición. Comprueba que la carpeta está en `~/.claude/skills/claude-o-bob` |
| Dice que un modo no existe | Corrige su nombre en `mi-configuracion.md` (apartado 7) |
| Todo se lo queda Claude | Es normal en dudas, diseño y cambios pequeños. Si esperabas que fuera a Bob, revisa los nombres de tus modos |
| Error de **clave**, **licencia** o **equipo** al enviar a Bob | No reintentes. Si es un 401, sigue «Si Claude dice que Bob rechaza la clave» (apartado 8); si no, renueva la clave o avisa a quien te instaló el bridge |
| El bridge dice que la carpeta **no es un repositorio**, **no tiene commits** o **no está limpia** | Pídele a Claude «prepara la carpeta para Bob». Te guiará como en el apartado 9 |
| El bridge dice que la carpeta **no está registrada** (`allowed_repos`) | Pídele a Claude que la añada a la lista del bridge. Te pedirá permiso antes |
| Bob se paró por el **tope de coste** | El trabajo puede estar casi hecho. Pídele a Claude que revise lo que entregó Bob antes de volver a lanzarlo |
| Quieres quitarlo | Borra la carpeta `claude-o-bob` de `~/.claude/skills` |

---

## 11. Palabras que verás

- **Claude Code:** la pestaña *Code* de la app Claude, donde Claude puede trabajar con tus archivos.
- **IBM Bob:** el asistente de programación de IBM. **Bob IDE** es su aplicación de escritorio.
- **Skill:** un manual de instrucciones que Claude lee para hacer una tarea siempre igual.
- **Modo de Bob:** una especialidad de Bob, por ejemplo documentos, tests o depuración.
- **MCP:** la forma en que un asistente se conecta a sistemas reales, como FileNet o Jira.
- **Tope de coste:** lo máximo que puede gastar Bob en un encargo antes de pararse.
- **Bridge:** el programa opcional que deja a Claude enviar encargos a Bob directamente.
- **API key:** la contraseña larga con la que el bridge se identifica ante Bob. Nunca se comparte.
- **Git:** el programa que guarda en tu Mac el historial de versiones de una carpeta. No sube nada a internet.
- **GitHub:** una web para guardar en internet copias de esos historiales. Ni la skill ni el bridge la necesitan.
- **Repositorio:** una carpeta con Git activado.
- **Commit:** una foto fija del contenido de la carpeta en un momento dado.
- **Patch:** la lista exacta de cambios que hizo Bob, para aplicarla si te convence.

---

*Esta versión aplica las reglas leyéndolas, sin programa: es fácil de instalar, pero menos estricta que la versión con código, que tiene pruebas automáticas.*
