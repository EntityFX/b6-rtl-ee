// Hybrid media DPI-C integration ABI.
//
// The SV shim (sv/rtl/services/besm6_media_dpi.sv) owns the service handshake and the
// guest-memory port.  This header is the seam to the full C++ media model in
// hybrid/vendor/ (copied from the standalone b6-rtl-ee-media-cpp worktree).
//
// Protocol for one media service:
//   1. reset() once at time zero / machine reset (service state only);
//   2. set_m() for M1..M15;
//   3. guest_begin();
//   4. upload the control word when needed (guest_write), then call plan()
//      and guest_write() only the returned read ranges;
//   5. optional E71 print flush: e71_flags(ea) == 4 means the shim must wait
//      for the E64 print service before calling service();
//   6. service(opcode, ea, a, r, ...) returns 0=done, 1=trap, 2=unsupported
//      and fills a_out/a_we/halt; it also computes the changed-word list;
//   7. dirty_count()/dirty_addr()/dirty_word() let the shim write back only
//      guest words the model changed;
//   8. take_char() drains E71 terminal bytes (including the model's final LF).
//
// The model is not cycle accurate and not media signoff.  RTL besm6_media on
// Icarus remains the reference.
#ifndef BESM6_HYBRID_MEDIA_DPI_H
#define BESM6_HYBRID_MEDIA_DPI_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Service status values returned by service().
enum {
    BESM6_MEDIA_DPI_STATUS_DONE = 0,
    BESM6_MEDIA_DPI_STATUS_TRAP = 1,
    BESM6_MEDIA_DPI_STATUS_UNSUPPORTED = 2
};

void besm6_media_dpi_reset(void);

// M registers, reg 1..15 (M0 is constant zero in the model).
void besm6_media_dpi_set_m(int reg, int value);

// Guest service-memory upload/download helpers.
void besm6_media_dpi_guest_begin(void);
void besm6_media_dpi_guest_write(int addr, int64_t word);

// Run one service request.  Returns BESM6_MEDIA_DPI_STATUS_*.
int besm6_media_dpi_service(int opcode, int ea, int64_t a, int r,
                            int64_t* a_out, int* a_we, int* halt,
                            int* trap, int* unsupported);

// Changed guest words after service(), for write-back.
int besm6_media_dpi_dirty_count(void);
int besm6_media_dpi_dirty_addr(int index);
int64_t besm6_media_dpi_dirty_word(int index);

// Upload planning.  After the shim has uploaded the control word (if any),
// plan() returns the guest-memory ranges the model will read.  The shim then
// uploads only those ranges instead of all 32768 words.
int besm6_media_dpi_plan(int opcode, int ea, int64_t a);
int besm6_media_dpi_plan_count(void);
int besm6_media_dpi_plan_addr(int index);
int besm6_media_dpi_plan_len(int index);

// Next E71 terminal byte (0..255), or -1 when drained.
int besm6_media_dpi_take_char(void);

// E71 control-word flags at guest address ea, for the pre-service E64 flush.
int besm6_media_dpi_e71_flags(int ea);

// ---- terminal input ------------------------------------------------------
// A host line is UTF-8 without a trailing newline.  input_ready() is false
// while input is disabled or the queue is empty; the SV shim waits in
// S_IN_WAIT instead of calling service(), so eval() never blocks.
void besm6_media_dpi_push_line(const char* utf8);
int besm6_media_dpi_input_ready(void);
int besm6_media_dpi_input_enabled(void);
void besm6_media_dpi_set_input_enabled(int on);
// Sticky one-shot: 1 after service() consumed a queued line; reading clears.
int besm6_media_dpi_input_taken(void);

// Harness-side image/catalog configuration.  The model itself has no host
// file I/O; these loaders read the same $readmemh-style hex images the RTL
// memory model uses.
void besm6_media_dpi_load_drum(int bank, const char* path);
void besm6_media_dpi_load_disk(int slot, const char* path);
void besm6_media_dpi_load_physio(const char* path);
void besm6_media_dpi_copy_physio_from_slot(int slot);
void besm6_media_dpi_configure_physio(int present, int mapped_drum);
void besm6_media_dpi_configure_volume(int slot, int64_t id, int present,
                                      int writable);
int besm6_media_dpi_configure_unit(int unit, int64_t tape_id, int present,
                                   int writable);
void besm6_media_dpi_set_file_catalog(int on);
int besm6_media_dpi_add_file(int64_t disc, int64_t name, int slot, int zones);
void besm6_media_dpi_set_scratch_slot(int slot);

#ifdef __cplusplus
}
#endif

#endif  // BESM6_HYBRID_MEDIA_DPI_H
