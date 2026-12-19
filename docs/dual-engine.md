# PMC: Claude Code y Codex

## Estructura

El núcleo compartido permanece en `skills/` (seis skills, workflow, referencias,
checkpoints y scripts), `agents/` (siete cuerpos de rol Markdown) y `tools/`
(validadores, `runstate.py` e instalador Claude). El adaptador Claude usa esos
archivos sin modificación. El único hook propio es un guard opcional para Claude Code (`hooks/pmc_guard.py`); no hay hooks para Codex.

El adaptador Codex genera dos superficies desde la misma fuente:

- Trece skills en `.agents/skills/`: las seis originales con frontmatter válido
  para Codex y siete roles `pmc-*` derivados de los cuerpos de `agents/*.md`.
- Siete perfiles TOML en `.codex/agents/`, conservados para clientes que puedan
  seleccionarlos realmente como subagentes.

`tools/codex_skills.py` prepara las skills y `tools/codex_agents.py` verifica los
TOML. Las pruebas comparan cada cuerpo de rol con el Markdown canónico. La capa
Codex agrega solo instrucciones sobre capacidades del cliente y procedencia de
la ejecución; no mantiene un segundo workflow. `pmc` conserva los criterios de
selección, integración y aceptación del núcleo.

### Nativo y compatible

Un perfil TOML descubierto y delegado por el cliente tiene un contexto propio.
La mera presencia del archivo no demuestra esa ejecución. En Codex CLI 0.163.0
los pilotos no lograron seleccionar `pmc-security`, incluso con una declaración
de proyecto y `multi_agent_v2` habilitado por una ejecución. Por eso la vía
compatible ofrece `$pmc-security` y las otras seis skills de rol: el agente
principal sigue el procedimiento especializado de forma secuencial. Debe
informarlo como ejecución compatible, **nunca** como revisión independiente o
delegación nativa. El cliente conserva su sandbox y sus permisos; el TOML no
reproduce las allowlists finas de Claude.

La documentación oficial describe [skills de
repositorio](https://learn.chatgpt.com/docs/build-skills), [subagentes
personalizados](https://learn.chatgpt.com/docs/agent-configuration/subagents) y
[hooks de Codex](https://learn.chatgpt.com/docs/hooks). No se agregó ningún hook:
no hay una conducta de hook PMC existente que trasladar ni un evento suyo que
validar. Agregarlo en el futuro exige una prueba del evento real y revisión de
confianza del proyecto.

## Handoff entre motores

La misma skill `handoff` guarda `.handoff/<tema>.md` para los dos motores. El
resumen contiene proyecto y raíz, rama, HEAD, estado, trabajo terminado,
pendientes, comprobaciones realmente ejecutadas y autorizaciones históricas.
`resume` es de solo lectura y compara esos datos con Git; `continue` puede
retomar solo después de esa verificación. Un checkpoint no confirma que un
subagente interrumpido haya terminado: usar la reconciliación de la sección 5e
del workflow antes de reasignar sus archivos. Ningún resumen concede permisos.

El piloto MULTIENGINE-002 no completó un handoff Claude→Codex porque la sesión
Claude rechazó consultas Git de solo lectura. No hay aún evidencia de una
transferencia real entre clientes. Probarla en un repositorio desechable con
permisos de sesión acotados para `git status`, `git log`, `git rev-parse` y
`git diff`; no ampliar permisos globales ni usar un proyecto real.

Antes de planificar o delegar, la fase A de PMC compara la raíz efectiva con la
esperada y prueba la lectura de un archivo ordinario con la herramienta que usará
después. `workspace_probe.py` permite comprobar una lectura mediante Python, sin
mostrar el contenido; no demuestra acceso de otros lectores ni diagnostica por sí
solo un rechazo del cliente anterior a su ejecución. Se informa la respuesta
observada si la causa no queda establecida. El rechazo de otro proyecto y la discrepancia
entre sesión y worktree siguen pendientes de una prueba en ese cliente.

## Instalación personal preparada, sin aplicar

El procedimiento vigente de instalación personal para Claude, Codex o ambos está
en [personal-install.md](personal-install.md). El punto de entrada
`tools/install_pmc.py` reutiliza los instaladores existentes y mantiene
manifiestos y respaldos separados. No se aplicó contra el perfil personal.

El procedimiento de proyecto usado en los pilotos anteriores sigue disponible:

Claude Code conserva `tools/install_skills.py`, su manifiesto y su recuperación.
No se ejecuta contra `~/.claude/` durante este trabajo. Codex conserva un instalador
independiente con raíz de proyecto explícita:

```text
python -B tools/install_codex.py --project <raíz>                 # vista previa
python -B tools/install_codex.py --project <raíz> --apply         # aplicar tras revisión
python -B tools/install_codex.py --project <raíz> --recover <id> --apply
```

El instalador Codex administra exactamente trece skills y siete TOML. Su
manifiesto está en `<raíz>/.pmc-codex/manifest.json`; los respaldos permanecen
en `.pmc-codex/backups/<id>/`. Compara hashes antes de actualizar, bloquea
conflictos con archivos personales y exige que el contenido instalado no haya
cambiado para recuperarlo. No escribe en `.claude/`, `~/.claude/` ni
`~/.codex/`. El modo vista previa no escribe nada. La aplicación no se hizo en
esta tarea; las pruebas usan proyectos temporales.

## Comprobaciones

```text
python -B tools/validate_skills.py skills --agents agents
python -B tools/codex_agents.py
python -B -m unittest tests.test_codex_agents tests.test_install_codex -q
```

Una validación estructural no prueba invocación o delegación por un cliente.
**GO para un piloto acotado de skills Codex; NO-GO para afirmar delegación nativa
de los perfiles TOML o transferencia Claude→Codex hasta observar ambas.**
