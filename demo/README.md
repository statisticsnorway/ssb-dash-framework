# Demos

In this folder you can find different demos that can be run to see how apps may look when set up.

They are functional and some can be used as a foundation for creating a custom app.

| Demo  | Description |
|-------|------------|
| hello_world    | A very simple example of how to create a module. |
| getting_started | The finished app from the [getting started guide](../docs/guides/getting_started.md). Runs anywhere, no data access needed. |
| building_blocks | The finished app from the [building blocks guide](../docs/guides/building_blocks.md). FigureDisplay, EditingTable, Canvas and MultiModule on generated Altinn testdata. Runs anywhere, no data access needed. |
| parqueteditor | Copy paste friendly setup for an app containing the ParquetEditor module. Runnable for SSB-employees using the "dapla-felles-developers" access. |
| altinn_app | DataEditor with custom dataviews for two Altinn forms. Runs standalone on the bundled testdata, no database access needed. |
| nspek_app | App for Næringsspesifikasjon (NSPEK) containing Naeringsspesifikasjon, NspekControlView, and NspekDashboard modules. Runs standalone on seeded local testdata, no database access needed. |

## altinn_app

```bash
uv run demo/altinn_app/app.py
```

The app seeds a throwaway SQLite database from `ssb_dash_framework_testdata` on every start,
so it runs anywhere. Pick a unit in the variable selector to load a form:

| Form | ident | periode |
|------|-------|---------|
| RA-0187 (monthly) | `12222222`, `12333333` | `2026-01` .. `2026-12` |
| RA-0745 (yearly) | `ATF2134660`, `ATF2134661`, `ATF2134662` | `2024`, `2025`, `2026` |

The RA-0745 view uses `dynamic-list` components to render the repeating groups in the form.
Their `variable` is a SQL `LIKE` pattern, so wildcards are written as `%` and not `*`.

Note that ident `12111111` in `2026-01` has two submissions and will fail to load; see
[docs/known_bugs.md](../docs/known_bugs.md) for that and other rough edges this demo exposes.

## nspek_app

```bash
uv run demo/nspek_app/app.py
```

This app demonstrates the Næringsspesifikasjon (NSPEK) modules. It automatically builds and seeds a temporary local SQLite database from `ssb_dash_framework_testdata.nspek` on startup.

It includes the following modules:
- **NSPEK (Naeringsspesifikasjon):** To view and edit the Naeringsspesifikasjon for a selected foretak (`ident`).
- **NSPEK Kontroll (NspekControlView):** To run and view validation checks/controls on the data.
- **NSPEK Status (NspekDashboard):** To monitor and view the status of the enterprise.

To try it out, you can use the pre-selected default values:
- **År:** `2024`
- **Foretak / Ident:** `999000002`
- **Tema:** `Resultat` (or `Balanse`)

## For contributors
