# HB Module Architecture

## Purpose and status

`HBMethod` connects the framework's shared selectors and an HB data handler to
Vaskify's Hidiroglou-Berthelot method. It reads the selected variable and
period, requests the corresponding data, runs Vaskify on the common HB
DataFrame, and displays the result.

`HBMethod` is experimental. Users opt in with:

```python
from ssb_dash_framework.experimental import HBMethod
```

The class is implemented in
`ssb_dash_framework.experimental.modules.hb`. HB data contracts, Altinn
handling, period utilities, and Vaskify integration are under
`ssb_dash_framework.modules.hb`.

This document records the module's architecture and current behavior. It is
not an implementation checklist or a specification of Vaskify's algorithm.

## Data flow

```mermaid
flowchart LR
    VS[VariableSelector] -->|selected variable and period| HB[HBMethod]
    ALT[Altinn source] --> AH[AltinnHBDataHandler]
    AH -->|HBDataResult: DataFrame and warnings| HB
    HB -->|common HB DataFrame| V[Vaskify]
    V --> N[normalize_hb_result]
    N -->|normalized result| HB
    HB -->|selected unit identifier| VS
    HB --> ALERT[AlertHandler]
```

Runs are started explicitly by the user. The module does not run HB again when
the user selects a result point; it uses the stored result to update the
configured `VariableSelector` output.

## Responsibility boundaries

| Component | Owns | Does not own |
|---|---|---|
| `HBMethod` | UI, callbacks, run state, structural preflight, warning presentation, Vaskify invocation, result display, and selector updates | Source queries, source-specific conversion, or HB calculations |
| `HBDataHandlerMeta` | Contract for returning validated HB input and structured warnings | Dash UI or Vaskify |
| Source handler | Source retrieval and conversion to the common HB DataFrame | Dash callbacks, alerts, Vaskify invocation, or Vaskify result mapping |
| `run_hb_vaskify` | Vaskify input checks, construction, and explicit argument mapping | Source access or UI |
| `normalize_hb_result` | Validation and reconciliation of Vaskify diagnostics with the complete input | UI, source access, or HB calculations |
| Vaskify | HB calculation and method-specific diagnostics | Framework UI or source access |
| `VariableSelector` | Shared selection state and the selected unit output | HB calculation |

The source handler returns an `HBDataResult` containing an HB DataFrame and
structured `HBDataWarning` records. The module sends an aggregate warning
through `AlertHandler`; handlers do not call Dash or present alerts.

The Altinn implementation is `AltinnHBDataHandler`. It uses the configured
framework connection, reads the relevant Altinn tables, selects active
submissions separately for each comparison period, and maps the configured
measure field into the common schema. The exact `feltsti` mapping is
source-specific. Multiple matching measure answers are not selected or
aggregated: the unit-period is retained with a missing value and a warning.
When strata are configured, each unit-period must have exactly one
non-empty answer from the same active submission; missing or ambiguous strata
are blocking errors.

Other sources can implement `HBDataHandlerMeta` and return the same contract.
A prepared DataFrame or deterministic fake handler is suitable for isolated
tests; neither replaces the Altinn adapter in the product implementation.

## Common HB input contract

The handler returns a pandas DataFrame with one row per unit and comparison
period. The required columns are:

| Column | Contract |
|---|---|
| `unit_id` | Non-empty string identifying the same unit across periods |
| `period` | Canonical period string for the configured frequency |
| `value` | Numeric value; missing values are allowed |
| `strata` | Optional grouping value; required when a strata variable is configured |

`unit_id`/`period` pairs must be unique. Additional columns may carry source
context needed by the consuming application. They are preserved during result
normalization but are not HB calculation inputs.

The framework's canonical period formats are:

| Frequency | Format | Example |
|---|---|---|
| Year | `YYYY` | `2025` |
| Half-year | `YYYY-1` or `YYYY-2` | `2025-2` |
| Quarter | `YYYY-Q1` through `YYYY-Q4` | `2025-Q3` |
| Month | `YYYY-MM` | `2025-08` |
| Week | `YYYY-Www` (valid ISO week) | `2025-W01` |
| Day | `YYYY-MM-DD` (valid calendar date) | `2025-08-31` |

Input periods must be canonical and match the configured frequency. The
Vaskify integration requires exactly the requested pair of distinct periods
and rejects mixed-frequency comparisons before calculation.

## Period resolution

The current comparison policy treats the period selected in `VariableSelector`
as `t`, derives `t-1` using the configured framework `TimeUnit`, and passes
`(t-1, t)` to the handler and Vaskify. It does not search for the previous
period that happens to contain data.

HB uses `SelectedTimeUnit` for parsing and date arithmetic where supported.
Small HB-specific helpers preserve canonical quarter and ISO-week strings
where the shared parser or formatter cannot currently round-trip them. The
shared `TimeUnit` implementation is not changed by the HB module.

Canonical half-year periods are valid in the common input contract and period
resolver, but the current Vaskify version rejects `YYYY-1` and `YYYY-2`.
`run_hb_vaskify` therefore rejects half-year runs before invoking Vaskify.

## Vaskify integration and results

`run_hb_vaskify` constructs `Detect` with `unit_id` and calls `hb` with
`value`, `period`, the ordered comparison pair, and `strata` when configured.
It sets the output format, output scope, flag name, and percentiles explicitly.
The UI allows `p_u`, `p_a`, and `p_c` to be overridden together; when left
empty, Vaskify's defaults are used. Custom values are validated before the
call. Per-variable parameter configuration and shared persistence are not
implemented.

The framework validates the integration contract but does not reproduce
Vaskify's eligibility rules, statistics, thresholds, or classifications.
Vaskify only calculates diagnostics for units with positive values in both
periods; `output_scope="all"` does not guarantee a diagnostic row for every
input unit. The framework reconciles diagnostics against the full input so
these states remain distinct:

* **Flagged:** a calculated result with `flag_hb == 1`.
* **Unflagged:** a calculated result with `flag_hb == 0`.
* **Not comparable:** the input unit has no corresponding diagnostics.

An empty Vaskify result is an error, not a successful “no outliers” result.
The result view uses Vaskify's returned ratio, median ratio, limits, and flag;
the framework does not recalculate them. Plot points carry the stable
`unit_id` in `customdata`, which is used for click-to-selector behavior.

Data warnings and run failures go through the shared `AlertHandler`. Logs
contain safe run context only, not row-level source data or exception details.
The HB module displays results; it does not edit or write source data.

## Configuration and API

`HBMethod` requires:

* `hb_data_handler`: an `HBDataHandlerMeta` implementation.
* `hb_variable_selector`: the configured selector title for the measure.
* `configured_hb_time_unit`: the same `TimeUnit` used by the app's period
  selector.

`configured_hb_strata_variable` is optional. `as_type` controls the normal
`ModuleBase` placement. The selected variable and period are callback inputs,
not per-user values stored on the module instance.

The module validates its selector configuration during construction and uses
`self.module_id` to scope component IDs. It must not inspect another module's
components or callbacks; modules share state through `VariableSelector`.

The YAML loader does not construct Python handler or `TimeUnit` instances from
YAML mappings. Applications must create and inject these objects in Python.
The runnable setup and user-facing contract are documented in
`docs/modules/hb/README.rst`.

## Follow-up design questions

These are proposals, not current behavior:

* **Comparison-frequency selector:** Consider a dropdown that defaults to the
  configured period frequency and allows comparison at that or a higher
  frequency where meaningful. For example, a yearly selection would allow
  yearly comparison; a quarterly selection could offer quarterly, half-year,
  or yearly comparison. Before implementation, define how the selected period
  maps to the coarser period, how the handler retrieves the corresponding
  observations, and which frequencies Vaskify supports. This changes the
  current `(t-1, t)` policy and the handler contract.
* **Shared period parsing:** Revisit the HB-specific quarter/week helpers if
  the framework's `TimeUnit` parser and formatter gain reliable support for
  canonical quarter and ISO-week strings. See `issues.md`.
* **Per-variable parameters and persistence:** Define ownership, schema,
  validation, and defaults before making parameter overrides configurable by
  selected variable. See `HB-CONFIG-PERSISTENCE-001` in `issues.md`.
* **Stale results after edits:** Keep execution manual. A future design may
  show when saved data is newer than the data used for the displayed result;
  it needs a reliable saved-edit signal from the Data Editor.

## Related references

* `docs/modules/hb/README.rst` — user-facing setup, behavior, and limitations.
* `src/ssb_dash_framework/modules/hb/data_handler.py` — common handler contract.
* `src/ssb_dash_framework/modules/hb/period_resolution.py` — `(t-1, t)` resolution.
* `src/ssb_dash_framework/modules/hb/vaskify.py` — Vaskify call and result mapping.
* `src/ssb_dash_framework/experimental/modules/hb.py` — experimental Dash module.
* `src/ssb_dash_framework/experimental/modules/plan/issues.md` — open framework
  and HB follow-ups.
