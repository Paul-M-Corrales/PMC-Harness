# PMC en Codex: adaptador nativo y despliegue controlado

La instalación personal actual está documentada en [personal-install.md](personal-install.md). Las instrucciones por proyecto de esta guía se conservan como historial.

> La arquitectura y los comandos de instalación vigentes están en
> [dual-engine.md](dual-engine.md). Esta página conserva el historial de los
> pilotos MULTIENGINE-001/002/003; su sección de instalación manual es anterior
> al instalador Codex independiente.

## Estado y arquitectura

PMC conserva un núcleo único: las seis skills de `skills/`, sus referencias y scripts,
el workflow de `skills/pmc/references/workflow.md`, y los siete cuerpos de rol de
`agents/*.md`. Esos Markdown siguen siendo las definiciones nativas de Claude Code.
No se modifican para instalar Codex.

`tools/codex_agents.py` convierte cada agente Claude validado en un archivo TOML de
`codex/agents/`. El nombre, la descripción y el cuerpo del rol salen del Markdown
canónico; la capa agrega una advertencia sobre las diferencias de capacidades entre
motores. No fija modelo ni modifica la configuración o los permisos de una sesión.
`tools/codex_skills.py` prepara en una carpeta temporal las mismas seis skills:
conserva los cuerpos y recursos y elimina del frontmatter las extensiones exclusivas
de Claude. Para `pmc` y `handoff` traduce su invocación explícita a
`agents/openai.yaml`. El instalador existente acepta esa carpeta con
`--source-root`; no se cambia su implementación ni su manifiesto Claude.

| Componente | Claude Code | Codex |
|---|---|---|
| Skills | `.claude/skills/<nombre>/SKILL.md` | `.agents/skills/<nombre>/SKILL.md` preparado desde la misma fuente |
| Especialistas | `.claude/agents/pmc-*.md` | `.codex/agents/pmc-*.toml` |
| Contenido de roles | `agents/*.md` | derivado de `agents/*.md` por `tools/codex_agents.py` |
| Checkpoints y handoffs | `handoff` y `pmc continue` | las mismas skills y reglas |
| Hooks | guard opcional `hooks/pmc_guard.py` | ninguno agregado |

Codex documenta [estas rutas de skills](https://learn.chatgpt.com/docs/build-skills)
y [los TOML de subagentes](https://learn.chatgpt.com/docs/agent-configuration/subagents).
Claude Code documenta [sus agentes Markdown](https://code.claude.com/docs/en/sub-agents).
La documentación confirma el formato y el descubrimiento esperado; las pruebas
locales de este repositorio comprueban estructura, no comportamiento del modelo.

## Verificar la fuente sin instalar

Con Python 3.11 o posterior y las dependencias de `requirements-dev.txt` ya
disponibles:

```text
python -B tools/validate_skills.py skills --agents agents
python -B tools/codex_agents.py
python -B -m unittest discover -s tests -p test_codex_agents.py -q
```

El segundo comando compara cada TOML con el Markdown canónico y verifica sintaxis,
identidad, campos obligatorios y las reducciones de capacidades de `pmc-security`.
`--write` regenera **solo** `codex/agents/` dentro de este repositorio, nunca una
instalación. Después de cambiar un cuerpo de rol de Claude, regenerar y revisar
los TOML antes de preparar una actualización. Las pruebas existentes del instalador
Claude verifican su propio inventario, manifiesto, conflictos y recuperación.
Cuatro `SKILL.md` originales llevan campos Claude que el validador Codex rechaza;
el preparador temporal es necesario y no altera esos originales.

## Instalación futura, por proyecto y por motor

No se realizó ninguna instalación en esta tarea. Cada destino requiere una decisión
explícita. Las instalaciones de Claude existentes usan el instalador sin cambios:
`--target <proyecto>/.claude/skills` y, solo si se solicitan agentes,
`--agents-target <proyecto>/.claude/agents`. No ejecutar estos comandos para preparar
Codex.

Para Codex, cuando se autorice un proyecto concreto:

1. Crear o elegir carpetas de proyecto `.agents/skills/` y `.codex/agents/`. Revisar
   si ya existen archivos `pmc-*`; detenerse ante contenido diferente sin un
   registro claro de propiedad. No usar carpetas personales o globales por defecto.
2. Preparar una carpeta **nueva** bajo la carpeta temporal del sistema con
   `python -B tools/codex_skills.py --output <temporal-nuevo>`. El preparador
   rechaza carpetas existentes y no acepta una instalación como destino. Ejecutar
   la vista previa del instalador de skills, con
   `python -B tools/install_skills.py --source-root <temporal-nuevo> --target <proyecto>/.agents/skills`.
   Revisar estados `new`, `identical`, `update` y `CONFLICT`. Solo después de aprobar
   ese destino, repetir con `--apply` usando **la misma carpeta temporal**. El
   instalador respalda cambios propios y conserva archivos ajenos. Borrar la
   carpeta temporal solo cuando termine la verificación del resultado.
3. Comparar los siete TOML de `codex/agents/` con los de
   `<proyecto>/.codex/agents/`. Copiarlos solo tras autorizar el destino y revisar
   cada diferencia. Antes de sustituir un TOML previamente instalado, guardar una
   copia fuera de `.codex/agents/` y comprobar que nadie lo editó. No copiar
   `.pmc-installer/` de Claude: el instalador actual administra únicamente `.md`.
4. Reiniciar Codex si no detecta los archivos. Comprobar descubrimiento de `$pmc`
   y de los siete nombres `pmc-*`, después una delegación acotada de lectura y una
   prueba de handoff en un repositorio desechable. Registrar versión del cliente,
   modelo, permisos, traza y resultado. No declarar compatibilidad funcional antes
   de esa prueba.

La actualización de skills Codex prepara una nueva fuente temporal, hace la misma
vista previa y `--apply` sobre **su** destino. La actualización de especialistas
regenera la fuente TOML, revisa el diff
y repite el paso 3. Esta primera capa no automatiza la copia de TOML a destinos:
evita introducir un segundo motor de escritura y recuperación paralelo al instalador
existente. Un instalador Codex futuro debería reutilizar sus primitivas de
preflight, conflicto, respaldo y recuperación, con un manifiesto separado; no
reinterpretar el manifiesto Claude.

## Uso previsto en Codex

Invocar `$pmc <pedido>` para el flujo completo, o `$pmc continue <tema>` para
retomar un checkpoint. Las operaciones individuales de `pmc`, `handoff` y las
otras skills siguen las instrucciones de su `SKILL.md`. El coordinador detecta
especialistas nativos, delega únicamente cuando el trabajo tiene una ventaja
concreta, espera los resultados, valida el estado integrado y mantiene un máximo
de dos especialistas activos, sin delegación anidada. Si no están disponibles,
ejecuta como un solo agente y lo informa. Ningún TOML instala ni invoca agentes
por sí solo.

Un handoff se guarda únicamente con autorización para escribir `.handoff/`.
`resume` lee y verifica; `continue` verifica el proyecto, la rama, HEAD, el estado
actual y el objetivo antes de actuar. El resumen histórico no concede permisos.
Un proceso cortado puede dejar trabajo posterior al último checkpoint; antes de
reanudar se comparan archivos y validaciones. Las reglas de tareas delegadas
interrumpidas y `runstate.py` siguen en la sección 5e del workflow; guardar un
registro de tareas requiere una autorización separada. No hay hook automático ni
reanudación automática.

## Compatibilidad y riesgos pendientes

### Pilotos con el cliente instalado (2026-11-11)

Codex CLI 0.163.0 descubrió cuatro skills PMC en el catálogo inicial de un
proyecto temporal. La invocación explícita de `$pmc` devolvió la ayuda. Al pedir
`pmc-security`, el cliente no ofreció al modelo una selección del tipo
personalizado: una prueba inició un agente genérico, y otras dos (incluida una
con `--enable multi_agent_v2` solo para la ejecución) no iniciaron el agente
PMC. La declaración adicional en `.codex/config.toml` del piloto tampoco lo
habilitó. Son observaciones de ese cliente y superficie de herramientas, no una
prueba de que todo Codex carezca de perfiles personalizados. El TOML pasó las
pruebas estructurales; no se demostró que el cliente lo cargara ni delegara en él.
**Estado: NO-GO para instalar especialistas PMC de forma permanente.** No
sustituirlos por un agente genérico ni afirmar que la delegación es nativa.

En el mismo piloto, Claude Code 2.1.318 abrió la skill, pero la política de esa
ejecución rechazó las consultas Git de solo lectura requeridas por `handoff save`.
No se escribió un checkpoint y, por tanto, no hubo transferencia entre motores.
La prueba de handoff con permisos mínimos queda pendiente y no debe presentarse
como validada. Se detuvo el trabajo dependiente al confirmarse el bloqueo de
delegación anterior.

- Los siete TOML parsean y conservan el contenido de roles. Esta es compatibilidad
  **estructural**. No se probó descubrimiento, elección ni ejecución de un
  especialista PMC con un cliente Codex real.
- Codex hereda sandbox y permisos del padre. Sus archivos TOML no expresan las
  allowlists finas de herramientas de Claude. `pmc-security` desactiva las
  capacidades admitidas por el formato Codex que no necesita, incluido shell;
  los demás límites de rol siguen siendo instrucciones, no aislamiento técnico.
- `disable-model-invocation: true` es una extensión Claude en `pmc` y `handoff`.
  El preparador la sustituye por la política documentada de Codex
  `allow_implicit_invocation: false`. La detección efectiva de esa política no
  se probó en un cliente; invocar `$pmc` explícitamente hasta verificarla.
- La copia de agentes Codex todavía es manual. Un diff, un respaldo y una
  autorización por destino son necesarios para actualizar sin pisar cambios
  personales. No hay prueba de instalación ni actualización Codex en un proyecto.
- Un checkpoint no confirma que un subagente interrumpido haya terminado ni que
  sus archivos sean seguros para reasignar. Usar la reconciliación de la sección
  5e y confirmar el estado antes de continuar.
