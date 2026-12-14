# Mi configuración

Este es el único archivo que tienes que tocar. Ábrelo con TextEdit (Mac) o el Bloc de notas (Windows), cambia lo que está **después de los dos puntos** y guarda.

Si dejas algo vacío o no lo cambias, se usa el valor que ya aparece.

**No escribas aquí tu API key de Bob.** No hace falta, y este archivo no es un lugar seguro para guardarla.

---

## 1. ¿Cómo se llaman mis modos en Bob?

Los modos los ves en Bob, en el selector de modos. Si alguno no lo tienes, déjalo como está: Claude se quedará esas tareas.

- Modo para extraer texto de documentos: docling
- Modo para consultar sistemas con MCP (solo lectura): ask

Modos para programar, **en orden de preferencia**: Claude usa el primero cuyo tema encaje con la tarea. Puedes cambiar los nombres, borrar líneas o añadir las tuyas con el mismo formato: `nombre-del-modo: de qué trata`.

- dockerfile-generator: Dockerfiles, contenedores, Code Engine, OpenShift
- test-engineer: escribir o ampliar tests, cobertura
- debugger: fallos, errores, excepciones, corregir o arreglar algo
- documentation-writer: documentación, README, docstrings
- api-designer: APIs, endpoints, OpenAPI
- performance-optimizer: rendimiento, lentitud, latencia

Importante: un modo para programar **no debe tener MCP**. Si alguno de tus modos lo tiene, bórralo de esta lista.

## 2. ¿Qué sistemas míos se tocan con MCP?

Escribe los nombres tal como los dirías en una frase, separados por comas. Claude ya conoce FileNet, CP4BA, legal hold y w3.

- Mis sistemas: 

Ejemplo: `Mis sistemas: Jira, Salesforce, la base de datos de clientes`

## 3. Topes de coste

Déjalos así salvo que te digan otra cosa.

- Consulta o respuesta corta: 0,3
- Cálculo sencillo: 1,0
- Encargo normal (corregir, documentar, extraer, programar algo pequeño): 1,5
- Vueltas máximas por encargo: 25

## 4. ¿Tengo el bridge instalado?

El bridge es el programa que permite a Claude lanzar encargos a Bob directamente. Si no sabes qué es, pon **no**: Claude te dará el encargo listo para copiarlo y pegarlo en Bob. Si más adelante lo quieres, pídele a Claude «instala el bridge de Bob»: te guiará paso a paso.

- Tengo el bridge: no
- Carpeta del bridge (solo si has puesto sí): ~/claude-bob/bridge
