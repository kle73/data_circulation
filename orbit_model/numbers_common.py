"""Constants shared by all model scripts."""
from constellation import C
R_BPS = 80e9               # ISL rate given to the circulation
PKT_BYTES = 1500           # payload per packet (paper, section "Setup")
# Packets per km of ISL at rate R: R / (8 * wire size) / c.  With 1500 B on the wire this is 22.2;
# with the 44 B of headers of the simulator it is 21.6.
WIRE_BYTES = 1544          # 1500 B payload + 44 B headers (simulator)
PKT_PER_KM = R_BPS / (8 * WIRE_BYTES) / C
