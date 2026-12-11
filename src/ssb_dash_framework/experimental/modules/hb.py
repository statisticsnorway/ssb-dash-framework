"""HB methodology application module."""

import logging
import math
from collections.abc import Iterable
from dataclasses import asdict
from io import StringIO
from typing import Any

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input
from dash import Output
from dash import State
from dash import callback
from dash import clientside_callback
from dash import dcc
from dash import html
from dash.exceptions import PreventUpdate
from dash_iconify import DashIconify

from ssb_dash_framework.setup.variableselector import TimeUnit
from ssb_dash_framework.setup.variableselector import VariableSelector
from ssb_dash_framework.utils.alert_handler import AlertHandler
from ssb_dash_framework.utils.base_classes import AsType
from ssb_dash_framework.utils.base_classes import ModuleBase

from ...modules.hb.data_handler import HBDataHandlerMeta
from ...modules.hb.period_resolution import resolve_hb_comparison_periods
from ...modules.hb.vaskify import normalize_hb_result
from ...modules.hb.vaskify import run_hb_vaskify

logger = logging.getLogger(__name__)

def _validate_hb_thresholds(
    p_u: object,
    p_a: object,
    p_c: object,
) -> tuple[float, float, float] | None:
    """Validate and normalize the user-configurable HB thresholds."""
    threshold_values = (p_u, p_a, p_c)
    if all(value is None for value in threshold_values):
        return None
    if any(value is None for value in threshold_values):
        raise ValueError(
            "p_u, p_a, and p_c must all be supplied for custom thresholds."
        )

    validated_thresholds: list[float] = []
    for parameter_name, value in zip(
        ("p_u", "p_a", "p_c"),
        threshold_values,
        strict=True,
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{parameter_name} must be a finite number.")
        try:
            numeric_value = float(value)
        except OverflowError as error:
            raise ValueError(f"{parameter_name} must be a finite number.") from error
        if not math.isfinite(numeric_value):
            raise ValueError(f"{parameter_name} must be a finite number.")
        validated_thresholds.append(numeric_value)

    p_u_value, p_a_value, p_c_value = validated_thresholds
    if not 0 <= p_u_value <= 1:
        raise ValueError("p_u must be between 0 and 1 (inclusive).")
    if not 0 <= p_a_value <= 1:
        raise ValueError("p_a must be between 0 and 1 (inclusive).")
    if p_c_value <= 0:
        raise ValueError("p_c must be greater than 0.")
    return p_u_value, p_a_value, p_c_value


# Start runs only on new manual clicks with valid selections.
# Request IDs let the result callback discard stale responses.
HB_RUN_GATE_CLIENTSIDE_FUNCTION = """
function(
    runButtonClickCount,
    selectedHbVariable,
    selectedPeriodValue,
    pUValue,
    pAValue,
    pCValue,
    runGateState
) {
    const noUpdate = window.dash_clientside.no_update;
    const currentGateState = runGateState || {};
    const lastClickCount = Number(currentGateState.last_click_count || 0);
    const currentClickCount = Number(runButtonClickCount || 0);
    const isNewManualRun = currentClickCount > lastClickCount;
    if (!isNewManualRun) {
        return [noUpdate, noUpdate, ""];
    }

    const hasValidSelections =
        typeof selectedHbVariable === "string" &&
        selectedHbVariable.trim() !== "" &&
        typeof selectedPeriodValue === "string" &&
        selectedPeriodValue.trim() !== "";
    const nextClickState = {
        ...currentGateState,
        last_click_count: currentClickCount
    };
    if (!hasValidSelections) {
        return [nextClickState, noUpdate, ""];
    }

    const hasAnyThreshold =
        pUValue !== null &&
        pUValue !== undefined &&
        pUValue !== "" ||
        pAValue !== null &&
        pAValue !== undefined &&
        pAValue !== "" ||
        pCValue !== null &&
        pCValue !== undefined &&
        pCValue !== "";
    const hasValidThresholds =
        typeof pUValue === "number" &&
        Number.isFinite(pUValue) &&
        pUValue >= 0 &&
        pUValue <= 1 &&
        typeof pAValue === "number" &&
        Number.isFinite(pAValue) &&
        pAValue >= 0 &&
        pAValue <= 1 &&
        typeof pCValue === "number" &&
        Number.isFinite(pCValue) &&
        pCValue > 0;
    if (hasAnyThreshold && !hasValidThresholds) {
        return [
            nextClickState,
            noUpdate,
            "Leave all threshold fields empty for Vaskify defaults, or enter finite p_u and p_a values from 0 to 1 and a finite p_c greater than 0."
        ];
    }

    const requestId = Number(currentGateState.request_id || 0) + 1;
    const nextState = {
        request_id: requestId,
        last_click_count: currentClickCount
    };
    const hbRunRequest = {
        hb_run_request_id: requestId,
        selected_hb_variable: selectedHbVariable,
        selector_period_value: selectedPeriodValue
    };
    if (hasValidThresholds) {
        hbRunRequest.p_u = pUValue;
        hbRunRequest.p_a = pAValue;
        hbRunRequest.p_c = pCValue;
    }
    return [
        nextState,
        hbRunRequest,
        ""
    ];
}
"""


def _extract_hb_unit_id_from_plotly_click_data(
    click_data: dict[str, Any] | None,
) -> str | None:
    """Read the stable unit identifier from a Plotly point's customdata."""
    if click_data is None:
        return None

    clicked_points = click_data.get("points")
    if not isinstance(clicked_points, list) or not clicked_points:
        return None

    clicked_point = clicked_points[0]
    if not isinstance(clicked_point, dict):
        return None

    point_customdata = clicked_point.get("customdata")
    if isinstance(point_customdata, (list, tuple)):
        if not point_customdata:
            return None
        clicked_hb_unit_id = point_customdata[0]
    else:
        clicked_hb_unit_id = point_customdata

    if not isinstance(clicked_hb_unit_id, str) or not clicked_hb_unit_id:
        return None
    return clicked_hb_unit_id


class HBMethod(ModuleBase):
    """Module shell for running and displaying the HB methodology."""

    def __init__(
        self,
        *,
        hb_data_handler: HBDataHandlerMeta,
        hb_variable_selector: str,
        configured_hb_time_unit: TimeUnit,
        configured_hb_strata_variable: str | None = None,
        as_type: AsType | None = None,
    ) -> None:
        """Initialize with the handler and validated selector configuration.

        Args:
            hb_data_handler: Source adapter that returns common HB input data.
            hb_variable_selector: Shared selector title containing the HB variable.
            configured_hb_time_unit: The same time unit used by the app's
                `VariableSelectorConfig`; its name must match the configured period
                selector.
            configured_hb_strata_variable: Optional source grouping variable.
            as_type: Optional ModuleBase placement as a tab or window.
        """
        if not isinstance(hb_variable_selector, str) or not hb_variable_selector.strip():
            raise ValueError("hb_variable_selector must be a non-empty selector title.")
        if not isinstance(configured_hb_time_unit, TimeUnit):
            raise TypeError("configured_hb_time_unit must be a TimeUnit.")
        if configured_hb_strata_variable is not None and (
            not isinstance(configured_hb_strata_variable, str)
            or not configured_hb_strata_variable.strip()
        ):
            raise ValueError(
                "configured_hb_strata_variable must be a non-empty string or None."
            )

        if hb_variable_selector == configured_hb_time_unit.name:
            raise ValueError(
                "hb_variable_selector must differ from the configured period selector."
            )
        selector_period_state = VariableSelector.get_timevar(State)
        self._require_hb_variable_selector(hb_variable_selector)
        configured_period_state = VariableSelector.get_state(
            configured_hb_time_unit.name
        )[0]
        if selector_period_state.component_id != configured_period_state.component_id:
            raise ValueError(
                "configured_hb_time_unit must use the same selector name as the "
                "VariableSelector period configuration."
            )

        self.label = "HB metoden"
        self.icon = DashIconify(icon="keyline-icons:pencil-ruler-sharp-duotone", width=24)
        self.hb_data_handler = hb_data_handler
        self.hb_variable_selector = hb_variable_selector
        self.configured_hb_time_unit = configured_hb_time_unit
        self.configured_hb_strata_variable = configured_hb_strata_variable

        super().__init__(as_type=as_type)

    @staticmethod
    def _require_hb_variable_selector(hb_variable_selector: str) -> None:
        """Fail during initialization if the required selector is not configured."""
        VariableSelector.get_state(hb_variable_selector)

    def layout(self) -> html.Div:
        """Create the HB controls and placeholders for a run's state and result."""
        return html.Div(
            children=[
                dcc.Store(
                    id=f"{self.module_id}-hb_run_gate_state",
                    data=None,
                    storage_type="memory",
                ),
                dcc.Store(id=f"{self.module_id}-hb_run_request", data=None),
                dcc.Store(id=f"{self.module_id}-hb_result_store", data=None),
                html.Div(
                    children=[
                        html.Div(
                            [
                                dbc.Button(
                                    "Kjør HB-metoden",
                                    id=f"{self.module_id}-hb_run_button",
                                    n_clicks=0,
                                    className="ssb-btn primary-btn",
                                ),
                                dbc.Button(
                                    "HB-innstillinger",
                                    id=f"{self.module_id}-hb_thresholds_button",
                                    n_clicks=0,
                                    className="ssb-btn primary-btn",
                                ),
                            ],
                            className="d-flex gap-2",
                        ),
                        dbc.Modal(
                            [
                                dbc.ModalHeader(dbc.ModalTitle("HB-innstillinger")),
                                dbc.ModalBody(
                                    [
                                        html.P(
                                            "Vaskify defaults brukes når feltene "
                                            "står tomme. Fyll ut alle tre feltene "
                                            "for å bruke custom-verdier."
                                        ),
                                        html.P(
                                            "p_u justerer hvor mye forskjeller i "
                                            "enhetenes størrelse påvirker vurderingen. "
                                            "p_a tar hensyn til små forskjeller rundt "
                                            "medianen. p_c bestemmer hvor vide "
                                            "grensene rundt forventet utvikling blir."
                                        ),
                                        dbc.Row(
                                            [
                                                dbc.Col(
                                                    [
                                                        dbc.Label(
                                                            "p_u",
                                                            html_for=(
                                                                f"{self.module_id}-hb_p_u"
                                                            ),
                                                        ),
                                                        dcc.Input(
                                                            id=f"{self.module_id}-hb_p_u",
                                                            type="number",
                                                            value=None,
                                                            min=0,
                                                            max=1,
                                                            step="any",
                                                            className="form-control",
                                                        ),
                                                    ],
                                                    md=4,
                                                ),
                                                dbc.Col(
                                                    [
                                                        dbc.Label(
                                                            "p_a",
                                                            html_for=(
                                                                f"{self.module_id}-hb_p_a"
                                                            ),
                                                        ),
                                                        dcc.Input(
                                                            id=f"{self.module_id}-hb_p_a",
                                                            type="number",
                                                            value=None,
                                                            min=0,
                                                            max=1,
                                                            step="any",
                                                            className="form-control",
                                                        ),
                                                    ],
                                                    md=4,
                                                ),
                                                dbc.Col(
                                                    [
                                                        dbc.Label(
                                                            "p_c",
                                                            html_for=(
                                                                f"{self.module_id}-hb_p_c"
                                                            ),
                                                        ),
                                                        dcc.Input(
                                                            id=f"{self.module_id}-hb_p_c",
                                                            type="number",
                                                            value=None,
                                                            min=0,
                                                            step="any",
                                                            className="form-control",
                                                        ),
                                                    ],
                                                    md=4,
                                                ),
                                            ]
                                        ),
                                    ]
                                ),
                                dbc.ModalFooter(
                                    dbc.Button(
                                        "OK",
                                        id=f"{self.module_id}-hb_thresholds_close",
                                        className="ssb-btn primary-btn",
                                        n_clicks=0,
                                    )
                                ),
                            ],
                            id=f"{self.module_id}-hb_thresholds_modal",
                            is_open=False,
                        ),
                        html.Div(
                            id=f"{self.module_id}-hb_threshold_validation_message",
                            role="alert",
                            className="text-danger small",
                        ),
                        html.Span(
                            DashIconify(
                                icon="mdi:information-outline",
                                width=18,
                            ),
                            id=f"{self.module_id}-hb_info_icon",
                            className="ms-2",
                            title="Informasjon om HB-metoden",
                            tabIndex=0,
                        ),
                        dbc.Tooltip(
                            children=html.Div(
                                [
                                    html.P(
                                        [
                                            html.Strong("Slik tolker du resultatet. "),
                                            (
                                                "Et flagg betyr at enheten er en "
                                                "kandidat for nærmere statistisk "
                                                "kontroll, ikke at verdien "
                                                "nødvendigvis er feil. Et "
                                                "forholdstall over øvre grense viser "
                                                "en uvanlig stor økning fra t-1 til "
                                                "t; under nedre grense viser en "
                                                "uvanlig stor nedgang. Hold pekeren "
                                                "over punktet for verdiene i begge "
                                                "perioder."
                                            ),
                                        ]
                                    ),
                                    html.P(
                                        [
                                            html.Strong("Slik leser du figuren. "),
                                            (
                                                "X-aksen viser verdien i valgt "
                                                "periode (t). Y-aksen viser "
                                                "forholdstallet: verdien i t delt på "
                                                "verdien i t-1. Grensene viser "
                                                "intervallet Vaskify vurderer som "
                                                "forventet."
                                            ),
                                        ]
                                    ),
                                    html.P(
                                        [
                                            html.Strong("Sammenligningsgrunnlag. "),
                                            (
                                                "Vaskify sammenligner enhetenes "
                                                "forholdstall med hverandre. Når en "
                                                "stratifiseringsvariabel er "
                                                "konfigurert, beregnes median og "
                                                "grenser innen hvert stratum. Ellers "
                                                "sammenlignes alle kvalifiserte "
                                                "enheter samlet."
                                            ),
                                        ]
                                    ),
                                    html.P(
                                        [
                                            html.Strong("Hvem kan vurderes? "),
                                            (
                                                "Bare enheter med positive verdier "
                                                "i begge perioder inngår. Enheter "
                                                "med manglende, null eller negativ "
                                                "verdi kan ikke vurderes og får "
                                                "ingen HB-diagnostikk. De er ikke "
                                                "det samme som enheter som er "
                                                "vurdert og ikke flagget."
                                            ),
                                        ]
                                    ),
                                    html.P(
                                        [
                                            html.Strong("Om metoden. "),
                                            (
                                                "Hidiroglou-Berthelot (HB) justerer "
                                                "forholdstallene for enhetsstørrelse "
                                                "og vurderer dem mot median og "
                                                "kvartilspredning i "
                                                "sammenligningsgruppen. Modulen "
                                                "bruker Vaskify sine standardverdier "
                                                "og 25. og 75. persentil. Tersklene "
                                                "kan endres samlet under Advanced "
                                                "HB thresholds. Siste sjekkede "
                                                "Vaskify defaults er: "
                                                "p_u = 0,5, p_a = 0,05, p_c = 20 "
                                            ),
                                        ]
                                    ),
                                ]
                            ),
                            target=f"{self.module_id}-hb_info_icon",
                            style={"--bs-tooltip-max-width": "30rem"},
                        ),
                    ],
                    id=f"{self.module_id}-hb_controls",
                ),
                html.Div(
                    "Kjør HB-metoden for å vise resultater.",
                    id=f"{self.module_id}-hb_empty_state",
                    role="status",
                ),
                html.Div(
                    id=f"{self.module_id}-hb_candidate_state_summary",
                    role="status",
                    style={"display": "none"},
                ),
                dcc.Loading(
                    id=f"{self.module_id}-hb_result_loading",
                    type="default",
                    children=dcc.Graph(
                        id=f"{self.module_id}-hb_result_graph",
                        figure={},
                        style={"display": "none"},
                        config={"displaylogo": False},
                    ),
                ),
            ]
        )

    def _build_hb_result_figure(
        self,
        normalized_hb_result_dataframe: pd.DataFrame,
        *,
        hb_comparison_periods: tuple[str, str],
    ) -> go.Figure:
        """Plot returned HB ratios, thresholds, and candidate states."""
        previous_period_value_column = f"value_{hb_comparison_periods[0]}"
        selected_period_value_column = f"value_{hb_comparison_periods[1]}"
        hb_result_figure = go.Figure()

        hb_strata_groups: Iterable[tuple[object, pd.DataFrame]]
        if self.configured_hb_strata_variable is not None:
            hb_strata_groups = normalized_hb_result_dataframe.groupby(
                "strata",
                dropna=False,
                sort=False,
            )
        else:
            hb_strata_groups = [("All units", normalized_hb_result_dataframe)]

        for hb_strata_value, hb_strata_result_dataframe in hb_strata_groups:
            strata_label = (
                f" — {hb_strata_value}"
                if self.configured_hb_strata_variable is not None
                else ""
            )
            sorted_hb_strata_dataframe = hb_strata_result_dataframe.sort_values(
                selected_period_value_column,
                kind="stable",
                na_position="last",
            )
            for diagnostic_column, diagnostic_label, diagnostic_color in (
                ("median_ratio", "Median ratio", "#f1c40f"),
                ("upper_limit", "Øvre grense", "#e74c3c"),
                ("lower_limit", "Nedre grense", "#e74c3c"),
            ):
                diagnostic_values_dataframe = sorted_hb_strata_dataframe.dropna(
                    subset=[
                        selected_period_value_column,
                        previous_period_value_column,
                        diagnostic_column,
                    ]
                )
                if diagnostic_values_dataframe.empty:
                    continue
                hb_result_figure.add_trace(
                    go.Scatter(
                        x=diagnostic_values_dataframe[selected_period_value_column],
                        y=diagnostic_values_dataframe[diagnostic_column],
                        mode="lines",
                        name=f"{diagnostic_label}{strata_label}",
                        line={"color": diagnostic_color, "dash": "solid"},
                        hoverinfo="skip",
                    )
                )

        for candidate_flag, candidate_label, candidate_color in (
            (1, "Flagget", "#e74c3c"),
            (0, "Ikke flagget", "#3498db"),
        ):
            candidate_result_dataframe = normalized_hb_result_dataframe.loc[
                normalized_hb_result_dataframe["flag_hb"].eq(candidate_flag)
            ].dropna(subset=[selected_period_value_column, "ratio"])
            if candidate_result_dataframe.empty:
                continue
            hb_result_figure.add_trace(
                go.Scatter(
                    x=candidate_result_dataframe[selected_period_value_column],
                    y=candidate_result_dataframe["ratio"],
                    mode="markers",
                    name=candidate_label,
                    marker={"color": candidate_color, "size": 9},
                    customdata=candidate_result_dataframe[
                        [
                            "unit_id",
                            previous_period_value_column,
                            "median_ratio",
                            "lower_limit",
                            "upper_limit",
                        ]
                    ].to_numpy(),
                    hovertemplate=(
                        "Enhet: %{customdata[0]}<br>"
                        f"Verdi i {hb_comparison_periods[1]}: %{{x}}<br>"
                        f"Verdi i {hb_comparison_periods[0]}: "
                        "%{customdata[1]}<br>"
                        "Ratio: %{y}<br>"
                        "Median ratio: %{customdata[2]}<br>"
                        "Nedre grense: %{customdata[3]}<br>"
                        "Øvre grense: %{customdata[4]}<extra>"
                        f"{candidate_label}</extra>"
                    ),
                )
            )

        hb_result_figure.update_layout(
            title="HB-metoden",
            xaxis_title=f"Verdi i {hb_comparison_periods[1]}",
            yaxis_title="Forholdstall (ratio)",
            legend_title="Kandidatstatus",
            height=700,
            hovermode="closest",
        )
        return hb_result_figure

    def _execute_hb_run(
        self,
        *,
        selected_hb_variable: str | None,
        selector_period_value: str | None,
        p_u: object = None,
        p_a: object = None,
        p_c: object = None,
    ) -> dict[str, Any]:
        """Fetch, analyze, and normalize the HB data for one explicit run."""
        if not isinstance(selected_hb_variable, str) or not selected_hb_variable.strip():
            raise ValueError("Select an HB variable before running the HB method.")
        if not isinstance(selector_period_value, str) or not selector_period_value.strip():
            raise ValueError("Select a period before running the HB method.")
        validated_thresholds = _validate_hb_thresholds(p_u, p_a, p_c)

        hb_comparison_periods = resolve_hb_comparison_periods(
            selected_hb_period=selector_period_value,
            configured_hb_time_unit=self.configured_hb_time_unit,
        )
        hb_data_result = self.hb_data_handler.get_validated_hb_data_result(
            selected_hb_variable=selected_hb_variable,
            hb_comparison_periods=hb_comparison_periods,
            configured_hb_strata_variable=self.configured_hb_strata_variable,
            configured_hb_frequency=self.configured_hb_time_unit.frequency,
        )
        hb_vaskify_kwargs: dict[str, float] = {}
        if validated_thresholds is not None:
            p_u_value, p_a_value, p_c_value = validated_thresholds
            hb_vaskify_kwargs = {
                "p_u": p_u_value,
                "p_a": p_a_value,
                "p_c": p_c_value,
            }
        hb_vaskify_result_dataframe = run_hb_vaskify(
            hb_data_result.hb_dataframe,
            hb_comparison_periods=hb_comparison_periods,
            configured_hb_strata_variable=self.configured_hb_strata_variable,
            **hb_vaskify_kwargs,
        )
        normalized_hb_result_dataframe = normalize_hb_result(
            hb_data_result.hb_dataframe,
            hb_vaskify_result_dataframe,
            hb_comparison_periods=hb_comparison_periods,
            configured_hb_strata_variable=self.configured_hb_strata_variable,
        )
        return {
            "hb_comparison_periods": list(hb_comparison_periods),
            "hb_result_dataframe_json": normalized_hb_result_dataframe.to_json(
                orient="split",
                date_format="iso",
            ),
            "hb_warnings": [asdict(hb_warning) for hb_warning in hb_data_result.hb_warnings],
        }

    def module_callbacks(self) -> None:
        """Register callbacks for running HB and displaying the stored result."""
        selected_hb_variable_input = VariableSelector.get_input(
            self.hb_variable_selector
        )[0]
        selector_period_input = VariableSelector.get_timevar(Input)

        clientside_callback(
            HB_RUN_GATE_CLIENTSIDE_FUNCTION,
            Output(f"{self.module_id}-hb_run_gate_state", "data"),
            Output(f"{self.module_id}-hb_run_request", "data"),
            Output(
                f"{self.module_id}-hb_threshold_validation_message",
                "children",
            ),
            Input(f"{self.module_id}-hb_run_button", "n_clicks"),
            selected_hb_variable_input,
            selector_period_input,
            Input(f"{self.module_id}-hb_p_u", "value"),
            Input(f"{self.module_id}-hb_p_a", "value"),
            Input(f"{self.module_id}-hb_p_c", "value"),
            State(f"{self.module_id}-hb_run_gate_state", "data"),
        )

        @callback(
            Output(f"{self.module_id}-hb_result_store", "data"),
            Input(f"{self.module_id}-hb_run_request", "data"),
            prevent_initial_call=True,
        )
        def retrieve_hb_data_for_run(
            hb_run_request: dict[str, Any] | None,
        ) -> dict[str, Any] | None:
            if not isinstance(hb_run_request, dict):
                raise PreventUpdate
            hb_run_request_id = hb_run_request.get("hb_run_request_id")
            if not isinstance(hb_run_request_id, int):
                raise PreventUpdate
            selected_hb_variable = hb_run_request.get("selected_hb_variable")
            selector_period_value = hb_run_request.get("selector_period_value")
            try:
                hb_run_result = self._execute_hb_run(
                    selected_hb_variable=selected_hb_variable,
                    selector_period_value=selector_period_value,
                    p_u=hb_run_request.get("p_u"),
                    p_a=hb_run_request.get("p_a"),
                    p_c=hb_run_request.get("p_c"),
                )
                return {
                    **hb_run_result,
                    "hb_run_request_id": hb_run_request_id,
                }
            except Exception:
                log_message = (
                    "HB run failed (module_id=%s, selected_hb_variable=%r, "
                    "selector_period_value=%r)."
                )
                log_arguments = (
                    self.module_id,
                    selected_hb_variable,
                    selector_period_value,
                )
                if logger.isEnabledFor(logging.DEBUG):
                    logger.exception(log_message, *log_arguments)
                else:
                    logger.error(log_message, *log_arguments)
                return {
                    "hb_run_request_id": hb_run_request_id,
                    "hb_run_error": True,
                }

        # Avoid rendering an old result when a tab remount races with a fresh run.
        @callback(
            Output(f"{self.module_id}-hb_result_graph", "figure"),
            Output(f"{self.module_id}-hb_result_graph", "style"),
            Output(f"{self.module_id}-hb_empty_state", "style"),
            Output(f"{self.module_id}-hb_candidate_state_summary", "children"),
            Output(f"{self.module_id}-hb_candidate_state_summary", "style"),
            Input(f"{self.module_id}-hb_result_store", "data"),
            State(f"{self.module_id}-hb_run_request", "data"),
            prevent_initial_call=True,
        )
        def display_hb_result(
            hb_result_store_data: dict[str, Any] | None,
            latest_hb_run_request: dict[str, Any] | None,
        ) -> tuple[go.Figure | dict[str, Any], dict[str, str], dict[str, str], str, dict[str, str]]:
            if hb_result_store_data is None:
                return {}, {"display": "none"}, {}, "", {"display": "none"}
            if (
                not isinstance(latest_hb_run_request, dict)
                or hb_result_store_data.get("hb_run_request_id")
                != latest_hb_run_request.get("hb_run_request_id")
            ):
                raise PreventUpdate
            if hb_result_store_data.get("hb_run_error"):
                AlertHandler.error(
                    "HB-kjøringen feilet. Kontroller valgt variabel og periode.",
                    ephemeral=True,
                )
                return {}, {"display": "none"}, {}, "", {"display": "none"}

            normalized_hb_result_dataframe = pd.read_json(
                StringIO(hb_result_store_data["hb_result_dataframe_json"]),
                orient="split",
            )
            hb_comparison_periods = tuple(
                hb_result_store_data["hb_comparison_periods"]
            )
            if len(hb_comparison_periods) != 2:
                raise ValueError("HB result must contain exactly two comparison periods.")

            hb_result_figure = self._build_hb_result_figure(
                normalized_hb_result_dataframe,
                hb_comparison_periods=(
                    hb_comparison_periods[0],
                    hb_comparison_periods[1],
                ),
            )
            candidate_flags = normalized_hb_result_dataframe["flag_hb"]
            candidate_state_summary = (
                f"Flagget: {candidate_flags.eq(1).sum()} · "
                f"Ikke flagget: {candidate_flags.eq(0).sum()} · "
                f"Ikke sammenlignbar: {candidate_flags.isna().sum()}"
            )
            hb_warnings = hb_result_store_data.get("hb_warnings", [])
            if hb_warnings:
                AlertHandler.warning(
                    f"HB-data inneholder {len(hb_warnings)} advarsel/advarsler.",
                    ephemeral=True,
                )
            return (
                hb_result_figure,
                {"display": "block"},
                {"display": "none"},
                candidate_state_summary,
                {"display": "block"},
            )

        selector_unit_id_output = VariableSelector.get_ident(Output)

        @callback(
            selector_unit_id_output,
            Input(f"{self.module_id}-hb_result_graph", "clickData"),
            State(f"{self.module_id}-hb_result_store", "data"),
            State(f"{self.module_id}-hb_run_request", "data"),
            prevent_initial_call=True,
        )
        def update_selector_from_hb_graph_click(
            click_data: dict[str, Any] | None,
            hb_result_store_data: dict[str, Any] | None,
            latest_hb_run_request: dict[str, Any] | None,
        ) -> str:
            clicked_hb_unit_id = _extract_hb_unit_id_from_plotly_click_data(
                click_data
            )
            if (
                clicked_hb_unit_id is None
                or hb_result_store_data is None
                or not isinstance(latest_hb_run_request, dict)
                or hb_result_store_data.get("hb_run_request_id")
                != latest_hb_run_request.get("hb_run_request_id")
            ):
                raise PreventUpdate

            normalized_hb_result_dataframe = pd.read_json(
                StringIO(hb_result_store_data["hb_result_dataframe_json"]),
                orient="split",
            )
            if "unit_id" not in normalized_hb_result_dataframe.columns:
                raise ValueError("Stored HB result must contain a unit_id column.")
            if clicked_hb_unit_id not in normalized_hb_result_dataframe["unit_id"].values:
                raise PreventUpdate
            return clicked_hb_unit_id

        @callback(
            Output(f"{self.module_id}-hb_thresholds_modal", "is_open"),
            Input(f"{self.module_id}-hb_thresholds_button", "n_clicks"),
            Input(f"{self.module_id}-hb_thresholds_close", "n_clicks"),
            State(f"{self.module_id}-hb_thresholds_modal", "is_open"),
            prevent_initial_call=True,
        )
        def toggle_hb_thresholds_modal(
            open_clicks: int | None,
            close_clicks: int | None,
            is_open: bool,
        ) -> bool:
            del open_clicks, close_clicks
            return not is_open
