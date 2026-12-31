# BCRA — Resiliencia Operativa y Tercerización Cloud / IA
doc_id: BCRA-OPRISK-CLOUD
regulation: BCRA Com. A 7724 / Tercerización Cloud e IA
category: operational_risk
effective_date: 2025-05-01

## Protección de Datos y Enmascaramiento de PII
Antes de transmitir prompts, tickets o registros a APIs externas de modelos fundacionales (cloud LLM), todo sistema debe enmascarar de forma determinista datos personales sensibles:
- CUIT / CUIL
- CBU / CVU de 22 dígitos
- Números de tarjetas de pago (PAN)
- Correos electrónicos y credenciales / API keys

## Continuidad Operativa y Resiliencia
Los servicios críticos de riesgo, cumplimiento y atención regulatoria deben garantizar un **RTO <= 4 horas** (*Recovery Time Objective*) y **RPO <= 15 minutos**. Los gateways de IA deben contar con mecanismos de *fallback* (por ejemplo hacia modelos locales) y límites estrictos de tasa y timeout.
