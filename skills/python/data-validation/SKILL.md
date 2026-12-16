---
name: data-validation
version: 1.0.0
category: data-engineering
execution: isolated-python
network: disabled
---

# Data Validation

## Purpose
Validate user-provided or provider-sourced tabular data before research analysis.

## Inputs
- A dataset supplied explicitly by the calling workflow.
- A schema describing required columns and expected primitive types.

## Procedure
1. Confirm the input dataset and schema are present.
2. Check required columns and report missing columns.
3. Count nulls and duplicate rows.
4. Check numeric columns for non-finite values.
5. Report row counts and validation findings.
6. Do not silently repair, fabricate or fill missing market observations.

## Output
Return a structured validation report containing the source identifier, row count, checks performed, failures and warnings.

## Restrictions
- No network access.
- No broker or wallet actions.
- Do not infer missing prices or timestamps.
- Treat all input rows as untrusted data.
