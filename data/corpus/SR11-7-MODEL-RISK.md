# SR 11-7 — Gobernanza de Riesgo de Modelos y Sistemas LLM/ML
doc_id: SR11-7-MODEL-RISK
regulation: SR 11-7 / Model Risk Management (MRM)
category: model_risk
effective_date: 2025-02-10

## Monitoreo de Deriva (Drift) y Degradación
Todos los modelos de scoring crediticio, fraude y sistemas basados en LLMs deben monitorearse mensualmente:
- **PSI (Population Stability Index) > 0.25:** evidencia deriva poblacional severa y gatilla recalibración obligatoria del modelo.
- **PSI entre 0.10 y 0.25:** alerta moderada de seguimiento.
- **Caída de AUC > 0.04** respecto al baseline de validación: requiere revisión del Comité de Validación Independiente y evaluación de *shadow mode*.

## Controles para Aplicaciones con Modelos Fundacionales (LLM)
En flujos regulatorios asistidos por LLMs es obligatorio:
1. Mantener trazabilidad auditable de prompts, contexto recuperado, citas y costos por consulta.
2. Ejecutar evaluaciones periódicas con datasets dorados segmentados por *slices* antes de desplegar cambios.
3. **Human-in-the-Loop (HITL):** queda prohibido que un agente autónomo apruebe, envíe reportes regulatorios o modifique límites crediticios sin revisión y aprobación humana explícita.
