import base64
import io
import logging
from typing import Any

import dash_bootstrap_components as dbc
import gcsfs
from dash import ClientsideFunction
from dash import callback
from dash import clientside_callback
from dash import dcc
from dash import html
from dash import no_update
from dash.dependencies import Input
from dash.dependencies import Output
from dash.dependencies import State
from dash.exceptions import PreventUpdate
from dash_iconify import DashIconify
from PIL import Image

from ..setup.variableselector import TimeUnit
from ..setup.variableselector import VariableSelector
from ..utils import DesktopBase

logger = logging.getLogger(__name__)


class Aarsregnskap(DesktopBase):
    """Module for displaying annual financial statements (Årsregnskap).

    Attributes:
        module_number: Sequential ID of the module instance.
        module_name: Name of the module class.
        label: User-visible label of the module, shown as "Årsregnskap".
        icon: Emoji icon representing the module.
        module_layout: The UI layout object returned by ``_create_layout()``.
    """

    def __init__(
        self,
    ) -> None:
        """Initialize the Aarsregnskap component.

        Sets up the label, validates required variables, and initializes the
        layout and callbacks for the module.
        """
        self.label = "Årsregnskap"
        self.icon = DashIconify(icon="feather:file-text", width=24)
        self._is_valid()
        super().__init__(desktop_window=True, multi_window=True)

    def _is_valid(self) -> None:
        """Validates the presence of required variables in VariableSelector.

        Raises:
            ValueError: If required variables ('var-aar' or 'var-foretak') are
                not found in the VariableSelector.
        """
        if (
            "var-foretak"
            not in [  # TODO: Make it possible to define a separate value for fetching årsregnskap? Or keep it locked to foretak?
                x.id for x in VariableSelector._variableselectoroptions
            ]
        ):
            raise ValueError(
                "var-foretak not found in the VariableSelector. Please add 'foretak' to the variableselector-config"
            )

    def layout(self) -> html.Div:
        """Generates the layout for the Årsregnskap module.

        Returns:
            html.Div: A Div element containing input fields for year and
            organization number, and an iframe to display the PDF content.
        """
        layout = html.Div(
            className="aarsregnskap",
            children=[
                dcc.Store(id=f"{self.module_id}-tab-aarsregnskap-zoom-store"),
                dbc.Container(
                    fluid=True,
                    className="aarsregnskap-container",
                    children=[
                        dbc.Row(
                            [
                                dbc.Col(
                                    html.Div(
                                        className="ssb-input",
                                        children=[
                                            html.Label("orgnr"),
                                            html.Div(
                                                className="input-wrapper",
                                                children=[
                                                    dbc.Input(
                                                        id=f"{self.module_id}-tab-aarsregnskap-input-orgnr",
                                                        type="text",
                                                    ),
                                                ],
                                            ),
                                        ],
                                    )
                                ),
                                dbc.Col(
                                    html.Div(
                                        className="ssb-input",
                                        children=[
                                            html.Label("år"),
                                            html.Div(
                                                className="input-wrapper",
                                                children=[
                                                    dbc.Input(
                                                        id=f"{self.module_id}-tab-aarsregnskap-input-aar",
                                                        type="number",
                                                    ),
                                                ],
                                            ),
                                        ],
                                    )
                                ),
                                dbc.Col(
                                    html.A(
                                        dbc.Button(
                                            [
                                                DashIconify(
                                                    icon="feather:external-link",
                                                    width=18,
                                                    className="me-2",
                                                ),
                                                "Åpne i Brønnøysundregisteret",
                                            ],
                                            className="ssb-btn primary-btn d-flex align-items-center",
                                            size="sm",
                                        ),
                                        id=f"{self.module_id}-tab-aarsregnskap-brreg-link",
                                        href="",
                                        target="_blank",
                                    ),
                                ),
                            ],
                            className="aarsregnskap-aar-foretak-row",
                        ),
                        dbc.Row(
                            dbc.Col(
                                [
                                    html.Div(
                                        [
                                            dbc.Button(
                                                "-",
                                                id=f"{self.module_id}-tab-aarsregnskap-zoom-out",
                                                size="sm",
                                            ),
                                            html.Span(
                                                "100%",
                                                id=f"{self.module_id}-tab-aarsregnskap-zoom-label",
                                                style={"margin": "0 8px"},
                                            ),
                                            dbc.Button(
                                                "+",
                                                id=f"{self.module_id}-tab-aarsregnskap-zoom-in",
                                                size="sm",
                                            ),
                                        ],
                                        id=f"{self.module_id}-tab-aarsregnskap-zoom-controls",
                                        style={
                                            "display": "none",
                                            "marginBottom": "8px",
                                        },
                                    ),
                                    html.Iframe(
                                        className="aarsregnskap-pdf-iframe",
                                        id=f"{self.module_id}-tab-aarsregnskap-iframe",
                                    ),
                                    html.Div(
                                        id=f"{self.module_id}-tab-aarsregnskap-img-container",
                                        style={"display": "none"},
                                        className="tab-aarsregnskap-img-container",
                                    ),
                                    html.Div(
                                        id=f"{self.module_id}-tab-aarsregnskap-placeholder",
                                        children=[
                                            DashIconify(
                                                icon="feather:x-square",
                                                width=30,
                                                color="#999",
                                            ),
                                            html.H5(
                                                "Ingen årsregnskap funnet",
                                            ),
                                            html.P(
                                                [
                                                    "Det finnes ingen PDF- eller TIFF-fil for valgt årgang.",
                                                    html.Br(),
                                                    "Sjekk i Brønnøysundregisteret.",
                                                ]
                                            ),
                                        ],
                                        className="aarsregnskap-placeholder",
                                        style={"display": "none"},
                                    ),
                                ],
                                className="aarsregnskap-pdf-col",
                            ),
                            className="aarsregnskap-pdf-row",
                        ),
                    ],
                ),
            ],
        )
        logger.debug("Generated layout")
        return layout

    def module_callbacks(self) -> None:
        """Registers Dash callbacks for the Årsregnskap module."""
        label = self.label

        @callback(
            Output(f"{self.module_id}-tab-aarsregnskap-input-aar", "value"),
            Output(f"{self.module_id}-tab-aarsregnskap-input-orgnr", "value"),
            Input(f"{self.module_id}-window-open-signal", "n_clicks"),
            VariableSelector.get_timevar(State),
            State("var-foretak", "value"),
        )
        def load_unit_on_open(
            n_clicks: int | None,
            period: str | None,
            orgnr: str | None,
        ) -> tuple[int | Any, str | Any]:
            """Populate year and organization number when the window is opened."""
            if not n_clicks:
                raise PreventUpdate

            aar: int | Any = no_update
            frequency = VariableSelector._time_unit
            if frequency is not None and period is not None:
                selected_period = TimeUnit.parse(frequency, period)
                aar = int(selected_period.dt.year)

            return aar, orgnr if orgnr is not None else no_update

        @callback(
            Output(f"{self.module_id}-tab-aarsregnskap-iframe", "src"),
            Output(f"{self.module_id}-tab-aarsregnskap-img-container", "children"),
            Output(f"{self.module_id}-tab-aarsregnskap-iframe", "style"),
            Output(f"{self.module_id}-tab-aarsregnskap-img-container", "style"),
            Output(f"{self.module_id}-tab-aarsregnskap-zoom-controls", "style"),
            Output(f"{self.module_id}-tab-aarsregnskap-zoom-label", "children"),
            Output(f"{self.module_id}-tab-aarsregnskap-brreg-link", "href"),
            Output(f"{self.module_id}-tab-aarsregnskap-placeholder", "style"),
            Output(f"{self.module_id}-window-title", "children"),
            Input(f"{self.module_id}-tab-aarsregnskap-input-aar", "value"),
            Input(f"{self.module_id}-tab-aarsregnskap-input-orgnr", "value"),
            prevent_initial_call="initial_duplicate",
        )
        def update_pdf_source(aar: int, orgnr: str) -> tuple[Any, ...]:
            """Fetch and encode the PDF source based on the year and organization number.

            If PDF cannot be found, it fetches the TIF-file instead (if it exists), and styles it like a PDF.
            Displays a placeholder to the user if neither can be found.

            Args:
                aar: The year input value.
                orgnr: The organization number input value.

            Returns:
                A data URI for the PDF/TIF file, encoded in base64.

            Raises:
                PreventUpdate: If year or organization number is missing.
            """
            show_iframe = {"display": "block"}
            hide_iframe = {"display": "none"}
            show_div = {"display": "block"}
            hide_div = {"display": "none"}
            brreg_link = f"https://virksomhet.brreg.no/nb/oppslag/enheter/{orgnr}"
            show_placeholder = {"display": "flex"}
            hide_placeholder = {"display": "none"}

            if not aar or not orgnr:
                raise PreventUpdate

            window_title = f"{label} - {orgnr} ({aar})"

            fs = gcsfs.GCSFileSystem()
            base_path = f"gs://ssb-skatt-naering-data-delt-naeringspesifikasjon-selskap-prod/bildefil/g{aar}/{orgnr}_{aar}"

            MAX_SIZE = 1_000_000

            # Try PDF first
            try:
                with fs.open(f"{base_path}.pdf", "rb") as f:
                    pdf_bytes = f.read()

                if len(pdf_bytes) > MAX_SIZE:
                    import pymupdf

                    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
                    images = []
                    for page in doc:
                        pix = page.get_pixmap(dpi=72)
                        img = Image.frombytes(
                            "RGB", [pix.width, pix.height], pix.samples
                        )
                        images.append(img)
                    pdf_buffer = io.BytesIO()
                    images[0].save(
                        pdf_buffer,
                        format="PDF",
                        save_all=True,
                        append_images=images[1:],
                    )
                    pdf_buffer.seek(0)
                    pdf_bytes = pdf_buffer.getvalue()
                    logger.info(f"Compressed PDF, new size: {len(pdf_bytes)} bytes")

                encoded = base64.b64encode(pdf_bytes).decode("utf-8")
                logger.info(f"Found PDF file, size: {len(pdf_bytes)} bytes")
                return (
                    f"data:application/pdf;base64,{encoded}",
                    [],
                    show_iframe,
                    hide_div,
                    {"display": "none"},
                    "100%",
                    brreg_link,
                    hide_placeholder,
                    window_title,
                )

            except FileNotFoundError:
                logger.debug("PDF not found, trying TIF")

            # Try TIF - convert each page to PNG
            try:
                with fs.open(f"{base_path}.tif", "rb") as f:
                    tif_bytes = f.read()
                tif_image = Image.open(io.BytesIO(tif_bytes))
                img_elements = []
                try:
                    while True:
                        png_buffer = io.BytesIO()
                        tif_image.copy().convert("RGB").save(png_buffer, format="PNG")
                        png_buffer.seek(0)
                        encoded = base64.b64encode(png_buffer.getvalue()).decode(
                            "utf-8"
                        )
                        img_elements.append(
                            html.Img(
                                src=f"data:image/png;base64,{encoded}",
                                style={
                                    "width": "100%",
                                    "display": "block",
                                    "marginBottom": "4px",
                                },
                            )
                        )
                        tif_image.seek(tif_image.tell() + 1)
                except EOFError:
                    pass
                return (
                    None,
                    img_elements,
                    hide_iframe,
                    show_div,
                    {"display": "block"},
                    "100%",
                    brreg_link,
                    hide_placeholder,
                    window_title,
                )
            except FileNotFoundError:
                logger.debug("TIF not found either")
                return (
                    None,
                    [],
                    hide_iframe,
                    hide_div,
                    {"display": "none"},
                    "100%",
                    brreg_link,
                    show_placeholder,
                    window_title,
                )

        clientside_callback(
            ClientsideFunction(namespace="aarsregnskap", function_name="zoom"),
            Output(f"{self.module_id}-tab-aarsregnskap-zoom-store", "data"),
            Input(f"{self.module_id}-tab-aarsregnskap-zoom-in", "n_clicks"),
            Input(f"{self.module_id}-tab-aarsregnskap-zoom-out", "n_clicks"),
        )
