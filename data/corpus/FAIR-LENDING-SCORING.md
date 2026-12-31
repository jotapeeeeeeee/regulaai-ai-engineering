# Equidad, Explicabilidad y Fair Lending en Scoring Crediticio
doc_id: FAIR-LENDING-SCORING
regulation: Fair Lending & Explainable AI Policy
category: governance
effective_date: 2025-02-01

## Notificación de Acción Adversa (Adverse Action Notice)
Toda denegación o recorte sustancial de línea crediticia asistida por modelos estadísticos o de Machine Learning debe incluir una notificación clara al solicitante detallando los **3 factores principales** (*top-3 features*) que explicaron la decisión adversa, expresados en lenguaje comprensible.

## Métrica de Impacto Dispar
Las auditorías semestrales de sesgo verifican que la tasa de aprobación entre subgrupos protegidos y el grupo de referencia mantenga un **ratio de impacto dispar >= 0.80** (regla de los cuatro quintos). Valores menores a **0.80** obligan a suspender el despliegue automático y ejecutar remediación de dataset y umbrales.
