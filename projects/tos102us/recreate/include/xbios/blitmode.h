/* xbios/blitmode.h — `blit_mode_get` ($fc4e06, `move.w $2a44,d0 / rts`): the blit mode the Line-A's ten body vectors were
 * last filled for, read in ONE place (boot BX2) by both of the ROM's callers — XBIOS Blitmode ($fc0f02, `src/bios/bx/bx.c`,
 * the ROM-entry form, `image` the machine's own memory at 0) and the VDI's vq_extnd (`src/vdi/inquire.c`, the host core).
 */
#ifndef TOS102US_XBIOS_BLITMODE_H
#define TOS102US_XBIOS_BLITMODE_H

#include <stdint.h>

#include "machine.h"
#include "vdi/linea.h"

static inline uint16_t blit_mode_get(const uint8_t *image)
{
    return be16(image + LINEA_BLIT_MODE);
}

#endif /* TOS102US_XBIOS_BLITMODE_H */
