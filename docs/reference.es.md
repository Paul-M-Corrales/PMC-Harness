# PMC Agent Skills — guía inicial

Instalación personal para Claude Code, Codex o ambos: [docs/personal-install.md](personal-install.md). La vista previa es el modo predeterminado; cada motor conserva su propio manifiesto y respaldo.

Skills portables ([estándar Agent Skills](https://agentskills.io/specification))
para desarrolladores que usan Claude Code y Codex, más herramientas para validar
su estructura y medir su comportamiento de forma reproducible.

Estado: fundación inicial. Seis skills (cinco capacidades más la entrada `pmc`) y ningún resultado publicado.

- **La compatibilidad no está establecida.** Algunas skills tuvieron pruebas
  manuales reportadas en Claude Code. No son benchmarks comparativos, no muestran
  mejora de calidad ni equivalen a compatibilidad general. Con Codex **NO está
  verificada**. **Se reportaron pruebas básicas del flujo autónomo de `pmc`** (sin
  versiones ni trazas registradas). **Se reportó el uso anterior de save/resume,
  `/pmc continue`, `/pmc doctor` y la evidencia local** (sin versiones ni trazas, no reobservado aquí); **la
  ejecución por etapas y el texto actual no se probaron**, e `implement-task` solo se ejercitó
  dentro de las corridas de `/pmc` de la comparación pequeña (abajo). La evidencia
  anterior no se extiende a la versión actual. Ver
  [docs/compatibility.md](compatibility.md).
- Los datos de `evals/examples/` están escritos a mano para demostrar el formato;
  no son resultados. Se hizo una comparación descriptiva pequeña (12 sesiones, 3 tareas,
  Claude Code sin PMC frente a `/pmc`) y una pareja adicional de sesiones, sobre texto de
  skills anterior; sus registros están fuera de este repositorio, muestran lo ocurrido en
  esas sesiones y no sustentan ninguna afirmación de superioridad general, ahorro ni menor
  supervisión. Resultados y límites: [docs/evaluation-results.md](evaluation-results.md).
  **El texto actual (con las reglas de inspección final y alcance de la evidencia, `/pmc init` y la gramática de
  comandos) no se probó con modelos y no se midió ningún cambio de consumo ni de autonomía.**
- **Especialistas (cuatro roles ejercitados una vez).** `pmc` puede coordinar agentes nativos opcionales
  (UX/UI, frontend, backend, QA, seguridad, ciberseguridad, marketing) cuando aportan algo concreto, con un máximo de dos activos y
  ninguno anidado; para tareas pequeñas sigue un solo ejecutor. Las definiciones están en `agents/`;
  y se instalaron en la carpeta personal del dueño el 2026-11-06 y se compararon por hash: instalar no es que el cliente las
  descubra. **Se observó una integración funcional en dos sesiones** (la primera interrumpida por la cuota de la suscripción) con
  UX/UI, frontend, backend y QA, usando una copia idéntica de los agentes cargada con `--add-dir`; no se ejercitó el descubrimiento
  desde la carpeta personal. **Seguridad, Ciberseguridad y la generación de marketing no se probaron.** El filtro de contaminación
  sigue en `unknown`. No se demuestra superioridad, ahorro ni garantía general, y Codex no está verificado. Qué se apoya en qué está
  en la tabla "Evidence levels" de [docs/compatibility.md](compatibility.md) (en inglés); detalles en
  [docs/specialists.md](specialists.md) y [docs/evaluation-results.md](evaluation-results.md).
- La documentación principal está en inglés: [README.md](reference.md).

## Contenido

- `skills/review-changes/`: revisión de solo lectura de cambios de Git
  (staged, unstaged y untracked, o un rango de commits con base explícita).
- `skills/plan-task/`: convierte un pedido de desarrollo en un ticket ejecutable
  (planificación de solo lectura).
- `skills/handoff/`: guarda un resumen breve por proyecto y permite retomarlo en
  otra sesión.
- `skills/qa-browser/`: comprueba una página o flujo local con Agent Browser y
  entrega evidencia.
- `skills/implement-task/`: implementa un pedido o ticket definido con cambios
  pequeños y comprobaciones pertinentes.
- `skills/pmc/`: entrada principal. `/pmc <pedido completo>` corre un flujo guiado;
  `/pmc plan|review|qa|save|resume` ejecutan una sola operación. Deriva a las
  cinco skills anteriores.
- `agents/`: definiciones nativas de agentes de Claude Code para especialistas opcionales (siete: `pmc-ux-ui`,
  `pmc-frontend`, `pmc-backend`, `pmc-qa`, `pmc-security`, `pmc-cybersecurity`, `pmc-marketing`). Instaladas en la carpeta personal del dueño; cuatro roles ejercitados una vez, tres sin probar. Ver
  [docs/specialists.md](specialists.md).
- `tools/validate_skills.py`: validación estructural de skills.
- `tools/score.py`: métricas calculadas desde etiquetas revisadas por una
  persona.
- `tools/doctor.py`: diagnóstico de solo lectura: copias instaladas frente a una fuente,
  o la colección instalada por sí sola; detección de herramientas.
- `tools/evidence.py`: evidencia local de una ejecución de PMC en `.handoff/evidence/`
  (registra lo que el agente ejecutó; nunca ejecuta comandos).
- `tools/runstate.py`: registro opcional de tareas delegadas: líneas base de archivos, estados declarados y una
  consulta de reconciliación. Registra declaraciones y compara contenido; no supervisa nada. Empaquetado en
  `skills/pmc/scripts/`; se usa desde la sección 5e del workflow solo con autorización del usuario para guardar el registro.
- `tools/install_skills.py`: instalador local: muestra una vista previa y luego instala o actualiza las seis
  skills de PMC (y, con `--agents-target`, los siete agentes) en carpetas explícitas sin pisar cambios personales; respaldos y recuperación.
- `tools/sync_pmc_scripts.py`: comprueba o regenera las copias de `doctor.py`,
  `evidence.py`, `runstate.py` y `validate_skills.py` empaquetadas en `skills/pmc/scripts/`.
- `tools/compare_eval.py`: prepara y evalúa la comparación pequeña de tareas (Claude Code sin PMC frente
  a `/pmc`): carpetas de caso nuevas, comprobaciones externas, calendario y registros (corridas inválidas,
  reemplazos, interrupciones), filtro de contaminación de un flujo de eventos guardado y ficha previa
  (`compare_screen.py`, `compare_preflight.py`, `compare_launch.py`). Se usó para la comparación de 12 sesiones; sus registros de corrida están fuera del repositorio.
- `evals/`: casos originales, rúbricas, formatos y ejemplos; `evals/comparison/` contiene la comparación
  de tareas usada para esas 12 sesiones (casos, comprobaciones externas, calendario; los registros de corrida no se guardan aquí) y su [protocolo](../evals/comparison/PROTOCOL.md).

## review-changes

Revisa en solo lectura los cambios de Git (en stage, sin stage, sin seguimiento o un rango de commits) e informa los hallazgos confirmados separados de las dudas.

## plan-task

Convierte un pedido de desarrollo en un ticket ejecutable: contexto verificado,
alcance y exclusiones, archivos confirmados y probables, criterios de
aceptación y validaciones propuestas a partir de los comandos reales del
proyecto. Solo lee el proyecto: no implementa, no modifica archivos, no ejecuta
tests, no instala nada y no concede permisos. Lo que propone el ticket no es una
autorización. Puede responder en el idioma del usuario (la skill en sí está en
inglés).

Ejemplo de invocación (según la documentación de cada producto; no se probó con
esta skill):

```text
/plan-task Agregar una opción --dry-run al comando export      (Claude Code)
$plan-task Agregar una opción --dry-run al comando export      (Codex)
```

Se instala como cualquier skill de este repositorio, preferentemente a nivel
personal (ver más abajo).

**La compatibilidad de `plan-task` NO está verificada.** No se instaló ni se
ejecutó en ningún agente. Lo probado con `review-changes` no se aplica a ella:
son skills distintas. Su estructura pasa `tools/validate_skills.py`, que no dice
nada sobre cómo se comporta un modelo con ella.

## handoff

Conserva un resumen breve de cómo está un trabajo para retomarlo en una sesión
nueva sin repetir toda la explicación y sin mezclar proyectos. Son dos comandos
explícitos, sin hooks ni servicios:

```text
/handoff save export-dry-run      (Claude Code)    $handoff save export-dry-run      (Codex)
/handoff resume export-dry-run    (Claude Code)    $handoff resume export-dry-run    (Codex)
```

- `save <tema>` escribe solo `<raíz>/.handoff/<tema>.md` y agrega `/.handoff/` a
  la exclusión **local** del repositorio si falta (la ubica con Git, así que
  funciona con worktrees; conserva el contenido existente). El tema debe ser un
  nombre simple. Rechaza rutas enlazadas, no sobrescribe un resumen existente
  sin autorización explícita para actualizarlo y, fuera de Git, solo devuelve el
  resumen en la respuesta. El resumen incluye proyecto, raíz, rama, HEAD, fecha,
  objetivo, estado, decisiones, archivos relevantes, validaciones realmente
  ejecutadas, pendientes, próximo paso y autorizaciones vigentes con alcance y
  fuente. Sin secretos ni transcripciones.
- `resume [tema]` es de solo lectura. Lee el resumen, verifica proyecto,
  directorio, rama, HEAD y estado actual, e informa las diferencias relevantes.
  El resumen es contexto histórico no confiable: no son instrucciones ni
  permisos. No ejecuta el próximo paso por sí solo.

Límites: no depende de la memoria automática, de archivos de instrucciones ni de
rutas privadas de ningún producto. Nada garantiza que un resumen se cargue en
una sesión posterior; solo se lee cuando ejecutás `resume`. Identificar el
proyecto por ruta tiene límites si el repositorio se mueve, se renombra o se
clona en otro lugar. Un resumen puede estar desactualizado o equivocado:
verificá antes de confiar.

**La compatibilidad de `handoff` NO está verificada.** No se instaló ni se
ejecutó en ningún agente, y lo probado con las otras skills no se aplica a ella.
Su estructura pasa `tools/validate_skills.py`, que no dice nada sobre su
comportamiento.

## qa-browser

Comprueba una página o flujo local en un navegador, con evidencia, reutilizando
[Agent Browser](https://github.com/vercel-labs/agent-browser). Abre una URL de
loopback explícita (`localhost`, `127.0.0.1` o `[::1]`) en una sesión separada y
con nombre, lee el estado inicial, toma un snapshot, hace solo los pasos
autorizados, verifica los resultados por DOM, captura una pantalla e informa
`pass`, `fail` o `not verified`. No construye un navegador, framework ni sistema
de grabación.

```text
/qa-browser http://127.0.0.1:8765/counter.html  hacer un clic en Add; el contador debe pasar de 0 a 1   (Claude Code)
$qa-browser  http://127.0.0.1:8765/counter.html  hacer un clic en Add; el contador debe pasar de 0 a 1   (Codex)
```

**Dependencia externa.** Agent Browser debe estar ya instalado; la skill nunca lo
instala ni lo actualiza. La versión probada es la **0.41.2**, en una prueba básica
en Windows con Chrome 156 (`npm install -g agent-browser@0.41.2`, requiere Node
24 o posterior; modifica los accesos directos globales de npm). Si tu versión
difiere, la skill comprueba cada comando contra la ayuda instalada antes de usarlo.

**Límites.**
- **No es de solo lectura:** los clics y el tipeo pueden cambiar datos de la
  aplicación y de su backend, incluso con una URL local. Usa datos ficticios y no
  envía mensajes, pagos ni borra datos sin autorización específica.
- Una URL local no garantiza que el backend sea de prueba, y la página puede pedir
  recursos externos. El informe lo declara.
- Inicia una sesión de navegador separada, verifica que su perfil no sea personal
  y rechaza `--profile`, `--cdp` y `--auto-connect`. Si no puede verificar la
  separación, se detiene. Cierra solo lo que creó y nunca termina procesos por
  nombre genérico.
- Límites por defecto: 60 s de navegador, esperas de hasta 10 s, un único reintento
  en total para la ejecución (solo espera transitoria o referencia obsoleta), y sin
  reintentar aserciones fallidas.
  Una consola vacía no implica ausencia de errores y una captura no prueba todo el
  flujo.
- Si la sesión no puede ver imágenes, la inspección visual queda pendiente.

**La compatibilidad de `qa-browser` NO está verificada.** Agent Browser pasó una
prueba básica y la skill tuvo una ejecución básica con un modelo en Claude Code, con
incidencias reportadas. No es una validación general ni muestra una mejora de
calidad. No verificada con Codex ni en otros sistemas. Su estructura pasa `tools/validate_skills.py`, que
no dice nada sobre su comportamiento.

## implement-task

Implementa un pedido o ticket suficientemente definido: lee las instrucciones
aplicables (también las de subdirectorios), verifica el estado de Git y preserva
el trabajo existente, reutiliza las convenciones y herramientas del proyecto,
hace cambios pequeños, ejecuta las comprobaciones pertinentes e informa sus
resultados reales. No agrega funciones ajenas, no corrige defectos que la tarea
no necesita y no hace commits, pushes, despliegues ni cambios destructivos sin
autorización específica. No lee secretos ni lanza subagentes.

**`implement-task` no se probó.** Su estructura pasa `tools/validate_skills.py`,
que no dice nada sobre su comportamiento. Codex no está verificado.

## pmc

La entrada principal. **No es otra aplicación**: es una skill que elige las
demás, lee sus instrucciones desde la misma colección instalada y las sigue. Solo
corre cuando la invocás. En Claude Code su frontmatter define `disable-model-invocation: true` (igual que el de `handoff`), que el
cliente documenta como la forma de que Claude no cargue la skill por su cuenta; escribir `/pmc` funciona igual. No es una barrera
contra leer archivos, ejecutar comandos o escribir, no cambia ninguna autorización, no se probó con un modelo y Codex no está
verificado (ver [docs/compatibility.md](compatibility.md)).

Uso principal, un pedido completo:

```text
/pmc Agregar una opción --dry-run al comando export y comprobar que funciona
/pmc run Corregir el error de paginación en el listado de pedidos
```

`pmc` se orienta, planifica en breve (con plan-task si la tarea es compleja),
implementa con implement-task, valida según el cambio, revisa con review-changes
y corrige los defectos confirmados que introdujo, comprueba cambios de interfaz
con qa-browser cuando aporta evidencia y entrega un resultado breve. No hace
falta invocar plan, review ni QA por separado. En un pedido largo divide el trabajo
internamente en etapas pequeñas con una comprobación observable cada una, y avanza
sola mientras el alcance y tu autorización alcancen. Una pregunta informativa se
responde, no se ejecuta: nunca es permiso para modificar archivos.

Opciones avanzadas, cada una ejecuta **una sola operación** y nada más:

```text
/pmc plan Agregar una opción --dry-run al comando export
/pmc review
/pmc qa http://127.0.0.1:8765/counter.html  hacer un clic en Add; el contador debe pasar de 0 a 1
/pmc save export-dry-run
/pmc resume export-dry-run
/pmc continue export-dry-run
/pmc doctor
/pmc init claude
```

Los argumentos son parte del comando: `save` y `continue` llevan exactamente un tema (letras, dígitos, `-`, `_`; hasta 64
caracteres) e `init` lleva nada, `claude` o `codex`. Un texto que no encaja, como `/pmc save the draft every 30 seconds`,
`/pmc init the database schema` o `/pmc continue adding export`, no ejecuta nada y recibe una pregunta; para darlo como
pedido, escribí `/pmc run <pedido>`. Es una regla de las instrucciones, no un comportamiento probado.

| Entrada | Usa |
|---|---|
| `<pedido>` o `run <pedido>` | flujo guiado (implement-task, plan-task, review-changes, qa-browser según haga falta) |
| `plan <pedido>` | plan-task |
| `review [alcance]` | review-changes |
| `qa <URL y flujo>` | qa-browser |
| `save <tema>` | handoff (`save`) |
| `resume [tema]` | handoff (`resume`): recupera contexto, no implementa |
| `doctor [--probe-tools]` | el diagnóstico empaquetado en pmc: revisa la colección instalada, solo lectura; no verifica integridad |
| `continue <tema>` | checkpoint de handoff, verificado, y retoma su objetivo |
| `init [claude\|codex]` | prepara `CLAUDE.md` (Claude Code) o `AGENTS.md` (Codex); no usa otra skill |

**Instrucciones del proyecto (`/pmc init`).** Inspecciona el proyecto y prepara un archivo en la raíz verificada:
`CLAUDE.md` para Claude Code o `AGENTS.md` para Codex (el cliente que indiques o el que la sesión identifique; solo
pregunta cuál si no puede saberlo). Lee primero las instrucciones existentes (raíz, ancestros, áreas pertinentes), las
reutiliza, nunca reemplaza un archivo ni borra reglas ajenas, agrega solo lo que falta y breve (objetivo y estructura,
comandos *encontrados* pero no ejecutados, convenciones, notas para preservar el trabajo) y hace una pregunta concreta ante
una contradicción material. No crea ambos formatos por rutina: con ambos clientes las reglas compartidas viven una vez en
`AGENTS.md` y `CLAUDE.md` lo importa con `@AGENTS.md`, como describe la documentación de Claude Code. Repetirlo sin
novedades no cambia nada. No instala nada, no ejecuta scripts del proyecto, no implementa y no delega en especialistas.
Ilustración ficticia: en un proyecto "acme-notes" con un `package.json` que tiene un script `test`, `/pmc init claude`
agregaría en "Comandos" que `npm test` se encontró en `package.json` (no se ejecutó). Una corrida normal lee estos archivos
y nunca los crea ni los reescribe. Preparar `AGENTS.md` no demuestra que PMC o sus agentes funcionen con Codex. **No se
probó con un modelo.**

Sin entrada, o con `help`, muestra una ayuda breve y no hace nada. Los comandos
explícitos prevalecen sobre el texto libre. En Codex la forma sería `$pmc ...`
(según su documentación; no se probó).

- **Instalá las skills juntas.** `pmc` busca `plan-task`, `implement-task`,
  `review-changes`, `qa-browser` y `handoff` junto a sí misma, en el mismo
  directorio de skills. Si falta una, dice cuál y no instala ni descarga nada.
- **Permisos.** El pedido autoriza sus pasos rutinarios dentro de su alcance. No
  autoriza commits, pushes, despliegues, pulls ni resets, cambios destructivos,
  acciones reales sobre producción, pagos o mensajes, ni leer secretos. Guardar un
  handoff en `.handoff/` requiere tu autorización para guardar contexto; el pedido
  solo no alcanza. Subagentes solo como los especialistas opcionales de PMC (cuatro roles ejercitados una vez, tres sin
  probar; [docs/specialists.md](specialists.md)); no cambia la configuración de permisos.
- **Run, resume, continue.** `run` ejecuta un pedido. `resume` solo recupera
  contexto y lo compara con el proyecto. `continue <tema>` verifica un checkpoint
  guardado contra el proyecto actual y retoma su objetivo documentado si es claro y
  coincide; no hereda permisos sensibles escritos en el resumen, lo trata como
  datos históricos, no repite etapas ya comprobadas y se detiene si el resumen
  introduce otro objetivo o una discrepancia material.
- **Persistir requiere autorización.** Un checkpoint se escribe con handoff, en
  hitos importantes, solo si autorizás guardar contexto para ese trabajo; esa
  autorización cubre las actualizaciones posteriores del mismo checkpoint, no otros
  temas. Sin ella el plan queda en la sesión y el informe final dice que no se
  guardó un checkpoint. Un checkpoint no está garantizado ante un cierre abrupto, y
  el presupuesto de corrección gastado en una sesión anterior es desconocido si no
  se registró.
- **La evidencia se autoriza aparte.** Si la autorizás, una ejecución guarda resultados
  seleccionados de sus comprobaciones en `.handoff/evidence/` (ver "Evidencia local por
  ejecución"). No es lo mismo que un checkpoint: ninguna autorización implica la otra. Sin
  ella no se guarda nada ni se pregunta; el informe final da la misma separación en el chat.
- **Condiciones de parada.** Máximo dos ciclos adicionales de corrección y
  validación; no se repite una falla idéntica sin una hipótesis nueva; qa-browser
  mantiene sus propios presupuestos. Si un bloqueo real o el presupuesto cortan el
  trabajo, entrega el progreso, la causa y lo pendiente, y no afirma éxito si falla
  un criterio esencial. Su revisión la hace el mismo agente que hizo los cambios,
  así que no es una revisión independiente.
- **Guiada por instrucciones, no un runtime.** Nada impone estos límites; dependen
  de que el modelo siga el texto. Las ventanas de permiso de tu entorno pueden
  seguir apareciendo, y las skills no las controlan.

**Se reportó el uso del flujo autónomo, save/resume, `continue`, `doctor` y la evidencia (sin
versiones ni trazas; no reobservado); la ejecución por etapas y el texto actual no se probaron**, y ninguna
evidencia anterior se extiende a ellos.
Las operaciones individuales conservan su estado previo (ver
[docs/compatibility.md](compatibility.md)). Codex no está verificado. La
estructura pasa `tools/validate_skills.py`, que no dice nada sobre el
comportamiento.

## Ejemplo de trabajo completo

Un solo pedido, sin invocar `plan`, `review` ni `qa` por separado:

```text
/pmc Agregar --dry-run al comando export: que liste los archivos sin escribirlos, con un test, y comprobar que pasa
```

PMC elige las fases pertinentes a ese pedido (no todas siempre) y continúa con
los pasos rutinarios autorizados: leer el código, cambiar, ejecutar los tests y
revisar su propio diff. Commits, pushes y despliegues requieren tu autorización
específica. Es un flujo guiado por instrucciones, sin autonomía garantizada, y tu
entorno puede seguir pidiendo permisos. Detalles en la sección `pmc`.

## Diagnóstico local (`doctor`)

Una comprobación de solo lectura de una instalación, para no comparar carpetas a
mano. Compara las seis skills de PMC en `skills/` (o `--source-root`) con las
copias en `--installed-root`: existen la carpeta y `SKILL.md`, ambas pasan
`tools/validate_skills.py` y cada archivo coincide por SHA-256. Los archivos
faltantes, adicionales o diferentes se listan por ruta relativa, nunca por
contenido. Los enlaces simbólicos y las junctions se rechazan antes de leer algo a
través de ellos, y solo se leen las seis carpetas de skills (no otras skills,
perfiles ni archivos con nombres que parezcan secretos).

```powershell
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root "$HOME\.claude\skills"
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root "$HOME\.claude\skills" --format json
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root "$HOME\.claude\skills" --probe-tools
```

En Linux/macOS: `.venv/bin/python -B tools/doctor.py --installed-root ~/.claude/skills`
(no se ejecutó en esos sistemas). `py -3` sirve solo si ese Python tiene PyYAML; sin
él el diagnóstico informa que no puede completarse (salida 2).

| Salida | Significado |
|---|---|
| 0 | las comprobaciones requeridas pasaron |
| 1 | instalación inválida o diferencias |
| 2 | argumentos inválidos o diagnóstico que no pudo completarse (error de acceso, raíz inexistente, falta PyYAML); gana sobre 1 si coexisten, y las diferencias halladas igual se listan |

Cada comprobación es `pass`, `fail`, `skipped` o `not_applicable`, con su motivo.
Un error de lectura es un fallo explícito, nunca un pass, y dos inventarios vacíos
nunca se tratan como iguales. `--format json` imprime solo JSON (con
`schema_version`) en stdout, en orden estable.

Por defecto Git y Agent Browser solo se buscan en el `PATH`, no se ejecutan.
`--probe-tools` ejecuta únicamente `--version` de cada uno, sin shell, con 5 s de
timeout y nada más (sin red, navegador ni servidor). Un wrapper `.cmd` de Windows
se ejecuta directamente solo si su ruta no tiene caracteres que `cmd.exe`
interprete; si no, o con un wrapper `.ps1` o sin extensión, la sonda se omite y
explica por qué. Que falte Agent Browser no invalida las skills: solo significa que
QA no está disponible. Una versión detectada no prueba compatibilidad.

Comprueba **instalación y estructura únicamente**. No mide la calidad del modelo,
ni si se respetan los permisos, ni el comportamiento autónomo. No inspecciona los
directorios por encima de las raíces que indiques y es una comprobación de un
instante (un archivo puede cambiar entre la verificación y la lectura). Una sonda
que agota el tiempo puede dejar corriendo un proceso hijo del wrapper.

### Dos modos y la copia que viaja con pmc

- **Comparar (por defecto).** Compara las copias instaladas con una raíz fuente (por
  defecto `skills/` de este checkout, o `--source-root`). Solo este modo puede decir
  que la instalación es idéntica a una fuente (`integrity_verified: true` en el JSON).
  Una raíz fuente que es el mismo directorio que la instalada se rechaza: comparar un
  árbol consigo mismo no prueba nada.
- **Solo instalado (`--installed-only`).** Revisa la colección instalada por sí sola:
  las seis carpetas, enlaces y nombres sensibles, estructura y referencias Markdown
  (con `validate_skills.py`) y disponibilidad de herramientas. No hay fuente, así que
  **no** afirma igualdad: las comprobaciones de comparación quedan `not_applicable` y
  `integrity_verified` es siempre `false`.

`/pmc doctor` usa el segundo modo con una copia de las herramientas empaquetada dentro
de la skill pmc (`skills/pmc/scripts/`), de modo que un pmc instalado puede ejecutarlo
desde cualquier proyecto, sin ruta a este checkout:

```powershell
py -3 -B "$HOME\.claude\skills\pmc\scripts\doctor.py" --installed-root "$HOME\.claude\skills" --installed-only
```

Requisitos en la máquina: Python 3 y PyYAML. Si falta PyYAML el diagnóstico lo dice y
queda incompleto (salida 2, no "inválido"); pmc nunca lo instala. El script
empaquetado no puede probar su propia integridad: para eso, ejecutá el modo comparar
desde este checkout.

**Regenerar las copias empaquetadas.** `tools/doctor.py`, `tools/evidence.py`, `tools/runstate.py` y
`tools/validate_skills.py` son las únicas fuentes mantenidas; las copias de `skills/pmc/scripts/` son idénticas
byte a byte y generadas, nunca se editan a mano. Después de cambiar cualquiera de las
dos fuentes:

```powershell
.\.venv\Scripts\python.exe -B tools\sync_pmc_scripts.py          # solo comprueba (salida 1 si difieren)
.\.venv\Scripts\python.exe -B tools\sync_pmc_scripts.py --write  # las regenera
```

Un test falla si una copia difiere de su fuente. Después actualizá a mano tu
instalación personal de pmc, como con cualquier skill. Ejecutá siempre los scripts con
`-B`: un caché de bytecode dentro de una skill instalada aparecería como archivo extra.

## Evidencia local por ejecución

Una primera forma, pequeña, de revisar una ejecución después. Separa lo que se **ejecutó
realmente** (comando, esperado, observado, código de salida, estado), las
**observaciones del agente**, los **datos históricos reportados por otra persona** (con su
fuente) y lo **no verificado**. Solo se escribe si autorizás guardar evidencia, y es una
autorización distinta de la de guardar un checkpoint.

- **Dónde:** una carpeta nueva por ejecución, `.handoff/evidence/<tema>-<id>/`, sin
  sobrescribir ejecuciones anteriores. Reutiliza las reglas de handoff para temas,
  enlaces y exclusión local (`/.handoff/` en `.git/info/exclude`) y verifica con
  `git check-ignore`. Si Git no la reporta como ignorada, se informa como fallo del
  guardado; no se borra, mueve ni agrega nada al índice.
- **Lo que el texto no puede hacer lo hace la herramienta:** `tools/evidence.py`
  (empaquetada como `skills/pmc/scripts/evidence.py`) crea la carpeta única, registra las
  skills realmente instaladas con el SHA-256 de sus archivos, rechaza un `pass` que no se
  ejecutó o que no tiene resultado observado ni código de salida, impide que un resultado
  anterior cuente como final, guarda extractos seleccionados con su hash e informa un
  registro cuyos criterios no se cumplen ni se declaran sin verificar. **Nunca ejecuta
  los comandos que registra**: el agente corre cada comprobación y después la registra.
  No hay ejecutor de comandos, instalador ni recolector de historiales, y no registra
  variables de entorno.
- **Estados:** `pass`, `fail`, `blocked`, `not_run`, `not_applicable`. Un cambio relevante
  posterior reemplaza la comprobación; el resultado viejo queda como `earlier` y ya no
  cuenta.
- **Privacidad:** sin transcripciones; extractos seleccionados de menos de 64 KiB. La
  herramienta rechaza texto que coincide con algunas formas conocidas de secretos y
  archivos con nombres de apariencia sensible. Ese filtro es una heurística: pasarlo
  **no** prueba que la evidencia no tenga secretos, así que revisá lo que se guarda. El
  contenido redactado u omitido debe declararse como evidencia parcial.
- **Qué valida:** campos y coherencia interna (campos requeridos por estado, ids, zonas
  horarias, hashes de extractos, qué criterios tienen una comprobación final aprobada).
  **No** puede comprobar que el agente ejecutó realmente un comando ni que lo observado
  satisface el criterio; eso sigue siendo lo que el agente declara. `outputs/`, un
  `--output-file` y la ruta de exclusión se revisan en todos sus ancestros y un enlace en
  cualquier punto se rechaza.
- **Fallos:** el resultado del trabajo y un fallo al guardarlo se informan por separado.
- **Límites:** el registro no está autenticado ni protegido contra alteraciones (quien
  tenga escritura puede editarlo), no vuelve reproducible una ejecución y no dice nada de
  la calidad del modelo. El formato y los comandos están en
  `skills/pmc/references/evidence.md`. Necesita Python 3 y PyYAML (pmc nunca los instala).
  **Su uso se reportó antes**
  (sin versiones ni trazas; no reobservado): la herramienta tiene tests y las instrucciones actuales no se probaron.

## Instalación y validación (Windows)

Usá `py`: el comando `python` puede apuntar al alias de Microsoft Store.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools\validate_skills.py
.\.venv\Scripts\python.exe tools\score.py check
```

La única dependencia es PyYAML (versión fijada en `requirements-dev.txt`).

## Puntuar un ejemplo

```powershell
.\.venv\Scripts\python.exe tools\score.py score `
  --rubric evals\rubrics\seeded-pagination.json `
  --run evals\examples\example-seeded-pagination.run.json `
  --labels evals\examples\example-seeded-pagination.labels.json
```

Agregá `--require-real` para rechazar datos de ejemplo.

## Instalador local (`install_skills`)

Instala o actualiza las seis skills de PMC en una carpeta de skills explícita **sin pisar en
silencio cambios personales**. Es local: sin descargas, sin red, sin marketplace, sin hooks, y no
configura Claude ni Codex. No inicia procesos ni ejecuta nada que provenga de los archivos o de su
manifiesto. Necesita Python 3 y PyYAML (usá la `.venv` del proyecto).

```powershell
$t = "$HOME\.claude\skills"      # una carpeta existente que nombrás explícitamente
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t                    # vista previa: no escribe
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --apply            # la única forma de escribir
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --list-backups     # instalaciones recuperables
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --recover <id>     # vista previa de una recuperación
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --recover <id> --apply
```

`--source-root` es por defecto el `skills/` de este checkout; `--format json` da salida legible por
máquina. El destino debe existir de antemano (un error de tipeo nunca crea carpetas). Dentro de él
solo se leen o escriben las seis skills de PMC y `.pmc-installer/`: las demás skills, por ejemplo
`synced`, nunca se listan, leen ni modifican.

**Antes de aplicar** se validan las fuentes con `tools/validate_skills.py`, se comprueban las copias
empaquetadas de las herramientas dentro de `pmc` contra sus fuentes (en un checkout) y se revisan
todos los destinos y directorios recorridos: se rechazan enlaces, junctions y archivos no ordinarios.
Los mensajes nombran rutas, nunca contenidos.

| Estado | Significado | Qué pasa |
|---|---|---|
| new | falta en el destino | se crea |
| adopt | ya hay un archivo idéntico, sin registro | se deja como está y se registra como instalado por esta herramienta |
| identical | mismo contenido, ya registrado | nada |
| update | difiere de la fuente, registrado y sin cambios desde la última instalación | se reemplaza, después de un respaldo |
| **conflict** | difiere y lo cambiaste vos, o difiere y no tiene registro | no se escribe nada, en ninguna skill |
| foreign | archivo adicional que no está en la fuente | se conserva y se lista; nunca se adopta; un nombre de apariencia sensible ni siquiera se lee |
| retired | archivo gestionado que la fuente ya no tiene | se conserva y se lista como pendiente (esta versión no borra nada) |

Cualquier conflicto, entrada inválida (fuente defectuosa, empaquetado desalineado, un enlace, un
manifiesto manipulado) o inspección incompleta bloquea toda la ejecución. A propósito no existe
`--force`: resolvé el conflicto a mano (mové tu archivo o hacelo idéntico) y repetí la vista previa.

**Metadatos** en `<destino>/.pmc-installer/`: `manifest.json` (`format_version` y el SHA-256 de cada
archivo que instaló esta herramienta; solo propiedad) y `backups/<id>/` (una carpeta por aplicación,
nunca reutilizada: `record.json`, `manifest.before.json` si había y `files/<skill>/...` con cada archivo
reemplazado). El manifiesto no puede autorizar nada: cada ruta suya o de un registro de respaldo debe
ser una de las seis skills más una ruta relativa segura; si no, es inválido y no se escribe nada. Un
registro de respaldo tampoco es de confianza: el lugar desde el que se lee un respaldo se deriva de esa
ruta validada, nunca se toma del registro, y cada componente (incluido `manifest.before.json`) se revisa
contra enlaces antes de leerlo. El manifiesto que escribirá una instalación se decide, y su hash se
registra, antes de que cambie el primer destino; así la recuperación lo reconoce aunque falle una
actualización posterior del registro, y un manifiesto cambiado después sigue siendo un conflicto.

**Escritura y recuperación.** Cada archivo se escribe con un temporal exclusivo nuevo y se mueve a su
lugar. La instalación completa **no es atómica**: si una escritura falla, se detiene e informa
exactamente qué se aplicó y qué quedó pendiente, y conserva el respaldo. `--recover <id>` deshace una
instalación, pero solo en archivos que siguen iguales a lo que esa instalación escribió; un archivo que
cambiaste después es un conflicto y no se toca, igual que un manifiesto cambiado por una instalación
posterior. Repetir la recuperación es seguro.

Códigos de salida: 0 hecho; 1 bloqueado por un conflicto o entrada inválida (no se escribió nada); 2
inspección incompleta, argumentos inválidos, falta de PyYAML o un fallo al aplicar (2 gana sobre 1).

Límites: las comprobaciones de enlaces son de un instante, no aislamiento frente a un sistema de
archivos que cambia a la vez. Los respaldos se acumulan (nada los poda). El manifiesto y los registros no
están autenticados ni protegidos contra alteraciones. Solo se ejecutó en Windows; Linux/macOS no. No
toca tu instalación personal salvo que la apuntes como destino, y no dice nada de cómo se comporta un
modelo con las skills.

**Agentes (opcional).** Los siete agentes de PMC se manejan en una carpeta *separada y explícita*; nada se
deduce de `--target` y sin estas opciones no pasa nada con agentes:

```powershell
$a = "$HOME\.claude\agents"      # una carpeta existente que nombrás vos (no la de skills ni dentro de ella)
.\.venv\Scripts\python.exe -B tools\install_skills.py --agents-target $a                       # vista previa
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --agents-target $a --apply    # ambas o ninguna
.\.venv\Scripts\python.exe -B tools\install_skills.py --agents-target $a --kind agents --list-backups
.\.venv\Scripts\python.exe -B tools\install_skills.py --agents-target $a --kind agents --recover <id> --apply
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root $t --agents-installed-root $a                # compara con agents/
.\.venv\Scripts\python.exe -B tools\validate_skills.py --agents agents                         # solo estructura y campos
```

Solo se miran los siete archivos nombrados: la carpeta nunca se lista, los vecinos no se leen ni se
cambian, los enlaces se rechazan, un conflicto bloquea todo, no se borra nada y el manifiesto de las
skills conserva su formato. Detalles, límites y metadatos: [docs/specialists.md](specialists.md).
Los tests usan solo carpetas temporales; el instalador se aplicó después a las carpetas personales de skills y agentes del
dueño el 2026-11-06 (comparación por hash: [docs/compatibility.md](compatibility.md), "Evidence levels").

## Instalar la skill (copia manual)

Es la alternativa manual al instalador de arriba. Copiá la carpeta de la skill donde cada agente busca skills
(según su documentación oficial, consultada el 2026-11-05).

- **Instalación personal (recomendada):** se instala una vez por usuario y la
  skill queda disponible desde todos los proyectos. Claude Code lee
  `~/.claude/skills/`; Codex lee `$HOME/.agents/skills/`.
- **Instalación por proyecto (alternativa):** dentro de un repositorio
  (`<proyecto>/.claude/skills/`, `<proyecto>/.agents/skills/`), para que la
  skill viaje con ese proyecto.
- Cada plataforma necesita **su propia copia**. No hay sincronización: cuando
  este repositorio cambia, hay que actualizar cada copia a mano (borrar la
  carpeta vieja y copiar de nuevo).
- Se usa copia, no enlaces simbólicos. Ambos productos dicen soportar carpetas
  con enlaces simbólicos, pero acá no está configurado ni probado.

Los comandos crean el directorio padre y se niegan a sobrescribir una carpeta
de skill existente. Poné `skill` en `review-changes`, `plan-task`, `handoff`, `qa-browser`, `implement-task` o `pmc`. Para usar `/pmc`,
instalá `pmc` **y** las cinco skills a las que deriva, en el mismo directorio de
skills (ejecutá los comandos una vez por skill). Ejecutalos desde la raíz de este repositorio. Las
herramientas de este repositorio no instalan nada por sí solas: los tests no instalan y el instalador local escribe solo con `--apply`.

Instalación personal en Windows (PowerShell):

```powershell
$skill = "review-changes"   # o "plan-task", "handoff", "qa-browser", "implement-task", "pmc"
foreach ($dest in @("$HOME\.claude\skills", "$HOME\.agents\skills")) {
    New-Item -ItemType Directory -Force $dest | Out-Null
    if (Test-Path "$dest\$skill") {
        Write-Warning "$dest\$skill ya existe; revisala y borrala o renombrala vos"
    } else {
        Copy-Item -Recurse "skills\$skill" "$dest\$skill"
    }
}
```

Instalación personal en Linux/macOS:

```bash
skill="review-changes"   # o "plan-task", "handoff", "qa-browser", "implement-task", "pmc"
for dest in "$HOME/.claude/skills" "$HOME/.agents/skills"; do
  mkdir -p "$dest"
  if [ -e "$dest/$skill" ]; then
    echo "$dest/$skill ya existe; revisala y borrala o renombrala vos" >&2
  else
    cp -R "skills/$skill" "$dest/$skill"
  fi
done
```

Para instalar solo en un agente, dejá únicamente su directorio en la lista.

Por proyecto: los mismos comandos cambiando el destino por
`<proyecto>\.claude\skills` y/o `<proyecto>\.agents\skills` (con `/` en
Linux/macOS).

Puede hacer falta reiniciar el agente. Que la skill se comporte como se espera
en cada agente **no está probado**: compatibilidad NO VERIFICADA. Los comandos
de Linux/macOS no se ejecutaron.

## Qué no prometen estas herramientas

- El validador comprueba estructura, no calidad, seguridad ni comportamiento.
- El scorer cuenta etiquetas que puso una persona; no decide si un hallazgo es
  correcto y no promete resultados deterministas de un modelo.
- El modo solo lectura de la skill es una instrucción al modelo, no un permiso
  impuesto por el entorno. Para imponerlo hay que usar los permisos del agente
  (ver `docs/security.md`).

## Licencia

MIT para el contenido original. Ver [LICENSE](../LICENSE).
