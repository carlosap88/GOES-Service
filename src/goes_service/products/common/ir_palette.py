from pathlib import Path

IR_REFERENCE_CHANNELS = frozenset({11, 12, 13})
IR_REFERENCE_CPT = Path("assets/colortables/BAND11_13.cpt")
IR_REFERENCE_RANGE_C = (-108.8, 57.4)
IR_REFERENCE_TICKS_C = tuple(range(40, -91, -10))

# GOES-19 / RAMMB-CIRA SLIDER operational table assignments.
_CIRA_ROOT = Path("assets/colortables")
_VIS_1_3 = (_CIRA_ROOT / "CIRA_lowlight4.cpt", (0.0, 100.0), "%", tuple(range(0, 101, 20)))
_VIS_4_6 = (_CIRA_ROOT / "CIRA_cirrusband.cpt", (0.0, 100.0), "%", tuple(range(0, 101, 20)))
_CIRA_WV = (_CIRA_ROOT / "CIRA_svgawvx.cpt", (-93.0, 6.7), "°C", tuple(range(0, -91, -10)))
_CIRA_IR = (IR_REFERENCE_CPT, IR_REFERENCE_RANGE_C, "°C", IR_REFERENCE_TICKS_C)
CIRA_ABI_PALETTES = {
    **dict.fromkeys((1, 2, 3), _VIS_1_3),
    **dict.fromkeys((4, 5, 6), _VIS_4_6),
    7: (_CIRA_ROOT / "CIRA_svgair2.cpt", (-82.0, 134.0), "°C", (120, 90, *range(60, -81, -10))),
    **dict.fromkeys((8, 9, 10), _CIRA_WV),
    **dict.fromkeys((11, 12, 13, 16), _CIRA_IR),
    14: (_CIRA_ROOT / "CIRA_zehr4a.cpt", IR_REFERENCE_RANGE_C, "°C", IR_REFERENCE_TICKS_C),
    15: (_CIRA_ROOT / "CIRA_svgair.cpt", IR_REFERENCE_RANGE_C, "°C", IR_REFERENCE_TICKS_C),
}
