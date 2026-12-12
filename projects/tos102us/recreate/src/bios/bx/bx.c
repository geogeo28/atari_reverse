/* THE BX PRODUCT (boot BX1a; rulings R-BX1-5, R-BX1-6): the rest of the BIOS / XBIOS in the ROM-entry form (R-UD-14), linked
 * at `BX_LAID_AT` by its own rule (`make bx`) and laid over the VDI's text by the harness (`test/bx.py`, `include/bios/bx.h`).
 *
 * EMPTY AT BX1a, ON PURPOSE: the link rule, the span and the row kind are proven before any port (BX1b ports AUX:, PRT: and
 * `$fc21c2` here) — an empty product laid changes no run, which is the row kind's own positive.
 */
#include "bios/bx.h"
