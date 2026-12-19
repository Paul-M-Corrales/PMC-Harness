![PMC Harness](docs/assets/banner.svg)

# PMC Harness

**Marco de orquestación de agentes de IA y gestión de proyectos.**

[![CI](https://github.com/Paul-M-Corrales/PMC-Harness/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Paul-M-Corrales/PMC-Harness/actions/workflows/ci.yml)

[English](README.md) · [Catálogo](docs/CATALOG.es.md) · [Referencia](docs/reference.es.md) · [PMC Design Harness](https://github.com/Paul-M-Corrales/PMC-Design-Harness)

Creado por **Paúl Matías Corrales**. Licencia MIT.

## Qué es

PMC es un conjunto de [Agent Skills](https://agentskills.io/specification) portables, siete agentes especialistas opcionales, un guard opcional y herramientas pequeñas en Python para Claude Code (con un generador para Codex). Con una orden, `/pmc <pedido>`, un pedido de desarrollo pasa por orientación, plan, implementación, validación, revisión y un informe corto.

Son instrucciones más herramientas deterministas. **No** es un motor de ejecución: nada obliga a un modelo a seguir el texto.

## Problemas que aborda

- Repetir a mano "planificar, implementar, probar y revisar" en cada pedido.
- Agentes que afirman haber terminado sin ejecutar comprobaciones.
- Perder el contexto entre sesiones.
- Instaladores que pisan tus propias skills.

## Para quién es

Para quien desarrolla con Claude Code (o Codex) en proyectos propios, nuevos o existentes, y quiere una forma de trabajo consistente y revisable.

## Estado de las capacidades

| Etiqueta | Capacidad |
| --- | --- |
| Implementada y verificada con pruebas | Instaladores con vista previa, detección de conflictos, respaldos y recuperación; `validate_skills`; `doctor`; evidencia local y registro de corridas; puntuación de evaluaciones; control de desfase del catálogo; reglas del guard |
| Verificada en Claude Code sobre Windows | Las 6 skills y los 7 agentes se descubren desde la carpeta `.claude/` de un proyecto; el guard bloquea la lectura de `.env` |
| Implementada con limitaciones | El flujo `/pmc`, las skills y los agentes. Son instrucciones: se informaron algunas corridas manuales con textos anteriores y el texto actual no está medido. Cuatro roles de agente se ejercitaron una vez; tres, nunca |
| Experimental | Variante para Codex (no verificada); herramientas de comparación |
| Planificada | Ver [Hoja de ruta](#hoja-de-ruta) |
| No disponible | Orquestación forzada, programación de tareas, servidor o interfaz, aprendizaje automático, control automático de costos |

No se afirma superioridad ni ahorro de tiempo o dinero. Ver [docs/compatibility.md](docs/compatibility.md) y [docs/evaluation-results.md](docs/evaluation-results.md).

## Arquitectura

```mermaid
flowchart LR
  U[Vos] -->|/pmc pedido| P[skill pmc]
  P --> PL[plan-task]
  P --> IM[implement-task]
  P --> RV[review-changes]
  P --> QA[qa-browser]
  P --> HO[handoff]
  P -.opcional, como máximo 2 activos.-> A[agentes especialistas]
  G[guard] -.revisa cada llamada.-> CC[herramientas de Claude Code]
  IM --> CC
  A --> CC
```

## Flujo de trabajo

```mermaid
flowchart TD
  R[Pedido] --> O[Orientarse: leer las instrucciones del proyecto]
  O --> PL[Planificar, solo si es complejo]
  PL --> I[Implementar en etapas chicas]
  I --> V[Ejecutar las comprobaciones]
  V --> RV[Revisar el diff]
  RV -->|defecto confirmado, máximo 2 ciclos extra| I
  RV --> D[Informar qué se verificó y qué no]
```

## Skills

| Skill | Propósito |
| --- | --- |
| `pmc` | Entrada principal. También `plan`, `review`, `qa`, `save`, `resume`, `continue`, `doctor`, `init`, `help` |
| `plan-task` | Convierte un pedido en un ticket; solo lectura |
| `implement-task` | Implementa un ticket definido con cambios chicos y comprobaciones |
| `review-changes` | Revisión de cambios de Git, solo lectura |
| `qa-browser` | Prueba un flujo web local; necesita Agent Browser |
| `handoff` | Guarda y retoma contexto en `.handoff/` |

## Comandos

| Comando | Qué hace | Escribe archivos |
| --- | --- | --- |
| `/pmc <pedido>` o `/pmc run <pedido>` | Flujo guiado: orientarse, planificar si hace falta, implementar, comprobar, revisar, informar | Sí, dentro del pedido |
| `/pmc plan <pedido>` | Ticket ejecutable | No |
| `/pmc review [alcance]` | Revisión de cambios de Git | No |
| `/pmc qa <url> <flujo>` | Prueba de una página web local | Capturas; la página puede cambiar datos de la app |
| `/pmc save <tema>` | Guarda un resumen | `.handoff/` |
| `/pmc resume [tema]` | Recupera contexto, no implementa | No |
| `/pmc continue <tema>` | Verifica un punto guardado y retoma su objetivo | Sí, dentro de ese objetivo |
| `/pmc doctor` | Diagnóstico de la colección instalada | No |
| `/pmc init [claude\|codex]` | Prepara `CLAUDE.md` o `AGENTS.md` | Ese archivo |
| `/pmc help` | Ayuda corta | No |

`/plan-task`, `/implement-task`, `/review-changes`, `/qa-browser` y `/handoff` también se pueden llamar directamente.

## Agentes y especialistas

El coordinador es la sesión principal que ejecuta `pmc`. Los especialistas son opcionales.

| Agente | Responsabilidad |
| --- | --- |
| `pmc-ux-ui` | Diseñar y evaluar flujos e interfaces (no implementa) |
| `pmc-frontend` | Implementar tareas de interfaz |
| `pmc-backend` | Implementar tareas de backend |
| `pmc-qa` | Revisión independiente del trabajo terminado |
| `pmc-security` | Inspección de seguridad de la aplicación (solo lee) |
| `pmc-cybersecurity` | Modelado de amenazas y pruebas no destructivas en entornos propios |
| `pmc-marketing` | Material de lanzamiento; nunca publica |

Entradas, salidas, permisos, ejemplos y límites de cada uno: [docs/CATALOG.es.md](docs/CATALOG.es.md).

## Herramientas

| Herramienta | Propósito |
| --- | --- |
| `tools/install_skills.py`, `install_codex.py`, `install_pmc.py` | Instalar, actualizar y recuperar |
| `tools/validate_skills.py` | Control de estructura |
| `tools/doctor.py` | Diagnóstico de solo lectura |
| `tools/evidence.py`, `runstate.py` | Registros locales de una corrida |
| `tools/score.py`, `compare_*.py` | Evaluación |
| `tools/catalog.py` | Regenera el catálogo y detecta desfases |

## Orquestación, memoria y aprendizaje

- **Orquestación:** un solo ejecutor para tareas chicas; como máximo dos especialistas activos y ninguno anidado.
- **Memoria:** archivos que podés leer y borrar. `handoff` escribe resúmenes cortos en `.handoff/` solo con tu autorización. Un resumen es un dato histórico, nunca un permiso. `CLAUDE.md` o `AGENTS.md` guardan las reglas del proyecto (`/pmc init`).
- **Aprendizaje continuo:** **no** hay aprendizaje automático. Las mejoras salen de editar las skills y medir con las herramientas de evaluación.

## Guards, permisos y seguridad

El guard opcional `hooks/pmc_guard.py` corre antes de cada llamada a una herramienta:

- **Bloquea** la lectura de archivos secretos (`.env`, claves, `credentials*.json`, `.ssh`), `rm -rf`, `Remove-Item` recursivo, push forzado, `git reset --hard` y `git clean -f`.
- **Pregunta** antes de `git push`, instalar paquetes (`npm`, `pnpm`, `yarn`, `pip`), `npm publish` y `curl`/`wget`/`Invoke-WebRequest`. Otros comandos de publicación no se detectan.
- El archivo `.claude/guard.json` del proyecto solo puede **agregar** reglas. Si no entiende la entrada, bloquea.

**Un guard que no puede arrancar no bloquea nada.** Después de activarlo, pedile a Claude que lea un `.env` de prueba y confirmá que se rechaza. En Windows, si `python` abre la Microsoft Store, usá `py -3` en la configuración.

Compara patrones: no es un entorno aislado y se puede eludir. Dejá activados los permisos de tu cliente. Perfiles recomendados: solo lectura (revisar, planificar), normal (con preguntas), y nunca omitir permisos en un equipo con datos reales. Detalle: [docs/security.md](docs/security.md) y [SECURITY.md](SECURITY.md).

## Requisitos y dependencias

Git, Python 3.11+, PyYAML 6.0.3 (validación) y Claude Code. Opcionales: Agent Browser para `qa-browser`; Codex.

## Instalación (proyecto nuevo o existente)

```powershell
git clone https://github.com/Paul-M-Corrales/PMC-Harness.git
cd PMC-Harness
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Crear las carpetas en tu proyecto, ver la vista previa y aplicar
mkdir C:\ruta\proyecto\.claude\skills, C:\ruta\proyecto\.claude\agents
.\.venv\Scripts\python.exe tools\install_skills.py --target C:\ruta\proyecto\.claude\skills --agents-target C:\ruta\proyecto\.claude\agents
.\.venv\Scripts\python.exe tools\install_skills.py --target C:\ruta\proyecto\.claude\skills --agents-target C:\ruta\proyecto\.claude\agents --apply
```

En Linux o macOS usá `python3` y `.venv/bin/python` (las herramientas de Python se prueban allí en CI; el uso de Claude Code en esos sistemas no está verificado). Instalación personal para todos los proyectos: [docs/personal-install.es.md](docs/personal-install.es.md).

El instalador muestra una vista previa por defecto, nunca pisa tus cambios y no tiene `--force`.

## Configuración: activar el guard

Copiá `hooks/pmc_guard.py` a `<proyecto>/.claude/hooks/` y agregá el contenido de [hooks/settings.example.json](hooks/settings.example.json) a `<proyecto>/.claude/settings.json`. En Linux o macOS cambiá `python` por `python3`.

## Inicio rápido

Abrí Claude Code en el proyecto:

```text
/pmc doctor
/pmc plan Agregá una opción --dry-run al comando de exportación
/pmc Agregá una opción --dry-run al comando de exportación y comprobá que funcione
```

## Ejemplos y casos de uso

```text
/pmc Corregí el error de paginación de la lista de pedidos
/pmc review
/pmc qa http://127.0.0.1:8765/counter.html hacé clic en Add; el contador debe pasar de 0 a 1
/pmc save export-dry-run
/pmc continue export-dry-run
Usá pmc-security para inspeccionar el último commit
```

- **Proyecto nuevo:** ejecutá `/pmc init claude` para preparar `CLAUDE.md` y después hacé pedidos.
- **Proyecto existente:** instalá en su `.claude/`; tus archivos se conservan y los conflictos se informan.

## Claude Code local y en la nube

| Entorno | Estado |
| --- | --- |
| Local, Windows 11 | Pruebas aprobadas; descubrimiento y guard verificados |
| Herramientas de Python en Windows, Linux y macOS (GitHub Actions, Python 3.11 y 3.13) | Las pruebas pasan |
| Claude Code en Linux o macOS | No verificado |
| Claude Code en la web (Cloud) | No verificado. Una sesión en la nube solo ve los archivos del repositorio: instalá en el `.claude/` del proyecto y versionalo |

## Uso junto con PMC Design Harness

Los dos repositorios son independientes; ninguno importa al otro. Instalá ambos en el mismo proyecto: `/pmc` gestiona el trabajo y `/design-pmc` produce las piezas visuales. Ver [docs/architecture.md](docs/architecture.md#relationship-with-pmc-design-harness).

## Pruebas

```bash
python -m unittest discover -s tests
python tools/validate_skills.py
python tools/catalog.py --check
```

Versión 0.1.1, [GitHub Actions](https://github.com/Paul-M-Corrales/PMC-Harness/actions/workflows/ci.yml): 664 pruebas, 0 fallos en Ubuntu, Windows y macOS con Python 3.11 y 3.13. Las pruebas que dependen de la plataforma se omiten (48 en Ubuntu). Cubren las herramientas, no el comportamiento de un modelo.

## Actualización y vuelta atrás

- **Actualizar:** `git pull`, vista previa y `--apply` de nuevo.
- **Volver atrás:** buscá el ID con `--list-backups` (mismas opciones de destino) y ejecutá `.\.venv\Scripts\python.exe tools/install_skills.py --target <proyecto>/.claude/skills --recover <ID> --apply` (agentes: `--agents-target <proyecto>/.claude/agents --kind agents`). Sin `--apply` solo muestra la vista previa.
- **Desinstalar:** no hay comando; borrá las seis carpetas de skills, los agentes `pmc-*.md`, las carpetas `.pmc-installer/` de al lado, el guard y su entrada en la configuración.

## Solución de problemas

| Síntoma | Qué revisar |
| --- | --- |
| No aparece `/pmc` | Reiniciá Claude Code; los archivos van en `.claude/skills/<nombre>/SKILL.md` |
| `python` abre la Microsoft Store | Usá `py -3` |
| El instalador informa un conflicto | Tenés un archivo distinto con ese nombre; revisalo, no se escribió nada |
| El guard bloquea todo | Bloquea ante dudas: comprobá que `.claude/guard.json` sea JSON válido |
| El guard no bloquea nada | El intérprete de la configuración no se ejecuta |

## Limitaciones

- El comportamiento depende de que el modelo siga las instrucciones.
- La revisión dentro del flujo la hace el mismo agente que escribió el código; para una revisión aparte usá `pmc-qa`.
- Algunos documentos están en un solo idioma, y la [referencia en español](docs/reference.es.md) no coincide sección por sección con la [inglesa](docs/reference.md).
- `qa-browser` se probó solo en Windows con Chrome.
- Los instaladores rechazan un destino que esté debajo de una carpeta enlazada, como `/tmp` o `/var` en macOS. Usá la ruta real.
- `doctor` excluye la carpeta de trabajo de su búsqueda de herramientas comparando las rutas como texto: no reconoce una entrada de `PATH` que llegue a ella por un enlace simbólico.

## Costos externos

El repositorio es gratuito. Claude Code y Codex requieren tu propia suscripción o acceso por API; los especialistas y los flujos largos consumen más. PMC no mide ni limita el gasto. No hace falta ningún servicio pago.

## Hoja de ruta

Verificar el comportamiento de Claude Code en Linux, macOS y la nube; medir el texto actual de las skills; ejercitar los tres agentes sin probar; verificar Codex; un comando de desinstalación. Son intenciones, no compromisos.

## Contribuir, licencias y autoría

[CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [CHANGELOG.md](CHANGELOG.md)

[MIT](LICENSE), Copyright (c) 2026 Paúl Matías Corrales. Avisos de terceros: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
