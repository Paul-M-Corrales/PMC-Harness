# Catálogo

[English](CATALOG.md) (se genera desde las definiciones reales; esta versión en español se mantiene a mano).

## Agentes (7)

| Agente | Qué hace | Cuándo | Entradas | Salidas | Permisos | Límites |
| --- | --- | --- | --- | --- | --- | --- |
| `pmc-backend` | Implementa backend | Lo nombra el coordinador o vos | Tarea con contratos | Cambios e informe | Leer, editar, consola | Ejercitado una vez o ninguna |
| `pmc-frontend` | Implementa interfaz | Igual | Tarea de interfaz | Cambios e informe | Herramientas del cliente salvo Agent | Ejercitado una vez o ninguna |
| `pmc-ux-ui` | Diseña y evalúa flujos | Igual | Flujos o pantallas | Especificación o hallazgos | Leer, buscar, consola, web | No implementa |
| `pmc-qa` | Revisión independiente | Trabajo terminado | Commit, diff o archivos con criterios | Hallazgos por gravedad | Leer, buscar, consola, skills | No demuestra que sea correcto |
| `pmc-security` | Inspección de seguridad de la aplicación | Cambios sensibles | Un cambio | Hallazgos | Leer, buscar | No ejecuta código |
| `pmc-cybersecurity` | Modelado de amenazas, pruebas no destructivas | Entornos propios | Entorno local o de prueba | Informe | Leer, buscar, consola | Nunca producción ni terceros; sin ejercitar |
| `pmc-marketing` | Material de lanzamiento | Después de entregar | Pedido aceptado | Textos, imágenes, guiones | Herramientas del cliente salvo Agent | Nunca publica; sin ejercitar |

## Skills (6)

| Skill | Qué hace | Cómo se activa | Permisos | Dependencias |
| --- | --- | --- | --- | --- |
| `pmc` | Entrada principal: orienta, planifica, implementa, valida, revisa e informa | `/pmc <pedido>` | Los del cliente; no otorga ninguno | Las otras cinco |
| `plan-task` | Convierte un pedido en un ticket | `/plan-task`, `/pmc plan` | Solo lectura | Ninguna |
| `implement-task` | Implementa un ticket definido | `/implement-task` | Edita; sin commit, push ni despliegue sin autorización | Las del proyecto |
| `review-changes` | Revisa cambios de Git | `/review-changes`, `/pmc review` | Solo lectura | Git |
| `qa-browser` | Prueba un flujo web local | `/qa-browser`, `/pmc qa` | Interactúa con la página | Agent Browser |
| `handoff` | Guarda y retoma contexto | `/pmc save`, `/pmc resume` | Escribe solo el resumen | Git recomendado |

El comportamiento con un modelo está ejercitado solo en parte: ver [compatibility.md](compatibility.md).
