from pathlib import Path

IR_REFERENCE_CHANNELS = frozenset({11, 12, 13})
IR_REFERENCE_CPT = Path("assets/colortables/BAND11_13.cpt")
IR_REFERENCE_RANGE_C = (-108.5, 57.5)
IR_REFERENCE_TICKS_C = tuple(range(40, -91, -10))
