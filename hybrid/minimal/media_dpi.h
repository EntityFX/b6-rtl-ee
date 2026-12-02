// Hybrid media DPI-C API.
//
// This is the seam between the full-RTL machine and a host-language media
// model.  `besm6_media_dpi.sv` is a protocol shim: it owns only the service
// handshake and guest-memory port timing.  All media semantics live behind
// these functions.
//
// The default implementation in media_dpi.cpp is a deliberately small model:
//   * E71 terminal output (flags == 4) with KOI-7 bytes and the C# LF suffix;
//   * E57 and E70 are explicit traps (no catalog / no dense storage);
//   * a deterministic sparse media-memory backing store for API completeness.
//
// The hybrid path is a speed harness, NOT full-RTL media signoff.  The RTL
// `besm6_media` on Icarus remains the reference.  A full model can replace
// media_dpi.cpp and implement this same C ABI; see
// docs/hybrid-media-dpi.md.

#ifndef BESM6_HYBRID_MEDIA_DPI_H
#define BESM6_HYBRID_MEDIA_DPI_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Status returned by service_begin/service_word and by service_status after
// service_char has no more bytes.
enum {
    BESM6_MEDIA_STATUS_DONE = 0,  // request complete, call result()
    BESM6_MEDIA_STATUS_TRAP = 1,  // explicit trap/unsupported, call result()
    BESM6_MEDIA_STATUS_READ = 2,  // guest memory read required at service_addr()
    BESM6_MEDIA_STATUS_CHAR = 3   // E71 bytes pending; call service_char()
};

// Reset the service FSM for a new run.  The media backing store is preserved:
// like external media RAM, it is not architectural CPU state.  Call on rst or
// at time zero.
void besm6_media_dpi_reset(void);

// External media image memory (word address, 48-bit word).  The minimal model
// does not use it because E70 traps; it exists so a full model, or a direct
// test, can preload/peek the same map the RTL media port uses.
uint64_t besm6_media_dpi_mem_read(uint32_t addr);
void besm6_media_dpi_mem_write(uint32_t addr, uint64_t data);

// Begin one extracode service request.
//
//   opcode  canonical BESM-6 service opcode (56 = *70, 57 = *71, 47 = *57)
//   ea      15-bit EA
//   a       48-bit A value
//   r       6-bit R value
//   m14     15-bit M14 value
//   m1..m15 CPU M1..M15 (M0 is the constant zero; the shim omits it)
//
// Returns BESM6_MEDIA_STATUS_*.  On STATUS_READ the shim performs one guest
// memory read at service_addr() and calls service_word() with the word.
int besm6_media_dpi_service_begin(
    int opcode, int ea, int64_t a, int r, int m14,
    int m1, int m2, int m3, int m4, int m5,
    int m6, int m7, int m8, int m9, int m10,
    int m11, int m12, int m13, int m14v, int m15);

// Continue after the guest memory word requested by STATUS_READ.
// Returns BESM6_MEDIA_STATUS_*.
int besm6_media_dpi_service_word(int64_t word);

// Next E71 terminal byte (0..255), or -1 when no byte is pending.  After -1,
// poll service_status() to distinguish STATUS_READ (next word), STATUS_DONE
// and STATUS_TRAP.
int besm6_media_dpi_service_char(void);

// Address for the current STATUS_READ request (15-bit guest word address).
int besm6_media_dpi_service_addr(void);

// Current status.  Used after service_char() returns -1.
int besm6_media_dpi_service_status(void);

// Final result for the completed or trapped request.  All pointers are
// required.  `a` is the 48-bit result word (only meaningful when a_we != 0).
void besm6_media_dpi_result(
    int* done, int64_t* a, int* a_we, int* r, int* r_we,
    int* m14, int* m14_we, int* halt, int* trap, int* unsupported);

#ifdef __cplusplus
}
#endif

#endif  // BESM6_HYBRID_MEDIA_DPI_H
