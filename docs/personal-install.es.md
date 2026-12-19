# Instalación personal de PMC

[English](personal-install.md)

PMC mantiene `skills/` y `agents/` como fuentes de workflow y roles. `tools/install_skills.py` instala la variante Claude; `tools/install_codex.py` genera la variante Codex desde esas fuentes. `tools/install_pmc.py` ofrece una entrada para elegir `claude`, `codex` o `both`. La vista previa es el comportamiento predeterminado. No hay hooks ni cambios de configuración global.

## Rutas

| Motor | Skills personales | Roles | Manifiesto y respaldos |
| --- | --- | --- | --- |
| Claude Code | `~/.claude/skills/<6 skills>/` | `~/.claude/agents/pmc-*.md` | `.pmc-installer/` separado en las carpetas de skills y agentes |
| Codex | `~/.agents/skills/<13 skills>/` | `~/.codex/agents/pmc-*.toml` | `~/.codex/.pmc-codex/manifest.json` y `backups/<id>/` |

Las rutas Codex personales son las de la [documentación actual de skills](https://learn.chatgpt.com/docs/build-skills) y [subagentes](https://learn.chatgpt.com/docs/agent-configuration/subagents). En Codex CLI 0.163.0 se comprobó que `~/.codex/skills/.system` contiene skills del sistema; el instalador PMC no escribe allí. Ninguna instalación personal se ejecutó durante la preparación de este documento.

## Desde un clon limpio

En PowerShell:

```powershell
git clone https://github.com/Paul-M-Corrales/PMC-Harness.git
cd PMC-Harness
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Elegir claude, codex o both. Primero revisar la vista previa JSON.
.\.venv\Scripts\python.exe -B tools/install_pmc.py --engine codex --home "$env:USERPROFILE"
.\.venv\Scripts\python.exe -B tools/install_pmc.py --engine codex --home "$env:USERPROFILE" --apply
```

En macOS o Linux, usar `python3 -m venv .venv`, `.venv/bin/python` y omitir `--home` para usar `Path.home()`. Python 3.11+ y PyYAML 6.0.3 son necesarios para validar las fuentes; el instalador nunca instala dependencias. Repetir `--apply` después de una nueva vista previa para actualizar desde el mismo clon. Reiniciar Codex si el cliente abierto no muestra skills recién instaladas.

La entrada común comprueba primero todos los destinos seleccionados. Con `--engine both`, un conflicto Claude o Codex bloquea ambos antes de escribir. Si faltan las carpetas Claude, la vista previa las simula en un temporal y las enumera como pendientes de crear; `--apply` las crea antes de llamar al instalador Claude. Codex crea solo sus rutas administradas. Se conservan archivos ajenos y configuraciones como `~/.codex/config.toml`; los archivos distintos sin un hash de propiedad válido son conflictos. No existe `--force`.

Los dos instaladores mantienen manifiestos y respaldos propios. Una instalación `both` no es atómica: si falla el segundo motor después de aplicar el primero, el resultado indica fallo parcial y los IDs de respaldo del primero. Revisar esos IDs y recuperar de forma explícita; no borrar carpetas manualmente. No editar los archivos administrados antes de recuperar: los hashes protegen los cambios posteriores del usuario.

## Recuperación

Desde el clon, sustituir `<ID>` por el ID emitido al aplicar. Cada motor tiene su propio ID. La recuperación Codex usa el mismo `--personal-home` que la instalación:

```powershell
.\.venv\Scripts\python.exe -B tools/install_codex.py --personal-home "$env:USERPROFILE" --recover <ID> --apply
```

Claude permite vista previa de cada recuperación y exige IDs separados para skills y agentes:

```powershell
.\.venv\Scripts\python.exe -B tools/install_skills.py --target "$env:USERPROFILE\.claude\skills" --recover <ID_SKILLS>
.\.venv\Scripts\python.exe -B tools/install_skills.py --target "$env:USERPROFILE\.claude\skills" --recover <ID_SKILLS> --apply
.\.venv\Scripts\python.exe -B tools/install_skills.py --agents-target "$env:USERPROFILE\.claude\agents" --kind agents --recover <ID_AGENTS>
.\.venv\Scripts\python.exe -B tools/install_skills.py --agents-target "$env:USERPROFILE\.claude\agents" --kind agents --recover <ID_AGENTS> --apply
```

Para una instalación de proyecto existente, `tools/install_codex.py --project <raíz>` conserva sus rutas `.agents/skills`, `.codex/agents` y `.pmc-codex`. La instalación personal no mueve, modifica ni adopta esas instalaciones de proyecto.

## Verificación y límites

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_install_codex tests.test_install_pmc tests.test_codex_agents -q
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_install_skills.py
```

La instalación de TOML verifica formato, hashes y ubicaciones. La selección de subagentes PMC personalizados no se demostró en Codex CLI 0.163.0; las siete skills de especialización son la vía compatible en el agente principal y deben declararse así. Tampoco se demostró una transferencia automática Claude→Codex. Un cliente con políticas de lectura más restrictivas puede descubrir skills y aun así bloquear comandos de lectura del proyecto.
