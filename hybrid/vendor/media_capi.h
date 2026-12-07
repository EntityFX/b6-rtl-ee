// media_dpi.h - small C ABI for the standalone BESM-6 media model.
//
// This header is intentionally C-compatible: a Verilator DPI-C shim (or a
// Python ctypes harness) can include it directly.  All words are 48-bit
// values carried in uint64_t; only the low 48 bits are meaningful.
#ifndef BESM6_MEDIA_DPI_H
#define BESM6_MEDIA_DPI_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct besm6_media_model besm6_media_model;

/* Status values returned by besm6_media_service / configure_unit. */
enum {
  BESM6_MEDIA_DONE = 0,
  BESM6_MEDIA_TRAP = 1,
  BESM6_MEDIA_UNSUPPORTED = 2
};

/* Lifecycle.  volume_slots must be >= 1; 3 matches the RTL default. */
besm6_media_model* besm6_media_create(int volume_slots);
void besm6_media_destroy(besm6_media_model* model);
/* Clears service state/unit mounts/registers/output.  Images, the volume/file
   catalogs and the guest memory buffer are environment-owned and persist,
   matching the external RTL storage. */
void besm6_media_reset(besm6_media_model* model);

/* Guest service memory (15-bit word address, wraps like the RTL). */
uint64_t besm6_media_read_mem(besm6_media_model* model, uint32_t addr);
void besm6_media_write_mem(besm6_media_model* model, uint32_t addr,
                           uint64_t value);

/* M registers: reg 1..15.  M0 is the constant zero. */
void besm6_media_set_m(besm6_media_model* model, int reg, uint16_t value);
uint16_t besm6_media_get_m(besm6_media_model* model, int reg);

/* Service entry.  opcode 47/56/57.  Returns BESM6_MEDIA_*.
   out_a/out_a_write/out_halt may be NULL.  message may be NULL; otherwise it
   receives a NUL-terminated diagnostic (possibly empty) truncated to
   message_capacity bytes. */
int besm6_media_service(besm6_media_model* model, int opcode, int ea,
                        uint64_t a, int r, uint64_t* out_a,
                        int* out_a_write, int* out_halt, char* message,
                        int message_capacity);

/* Dense volume catalog / images. */
int besm6_media_volume_slots(besm6_media_model* model);
void besm6_media_configure_volume(besm6_media_model* model, int slot,
                                  uint64_t id, int present, int writable);
uint64_t besm6_media_volume_id(besm6_media_model* model, int slot);
int besm6_media_volume_present(besm6_media_model* model, int slot);
int besm6_media_volume_writable(besm6_media_model* model, int slot);
uint64_t besm6_media_read_disk_word(besm6_media_model* model, int slot,
                                    uint32_t word);
void besm6_media_write_disk_word(besm6_media_model* model, int slot,
                                 uint32_t word, uint64_t value);
void besm6_media_clear_disk_slot(besm6_media_model* model, int slot,
                                 uint64_t fill);

/* Drums 0..23 and the writable MapDrumToDisk physIo clone. */
uint64_t besm6_media_read_drum_word(besm6_media_model* model, int bank,
                                    uint32_t word);
void besm6_media_write_drum_word(besm6_media_model* model, int bank,
                                 uint32_t word, uint64_t value);
void besm6_media_clear_drum(besm6_media_model* model, int bank, uint64_t fill);
void besm6_media_configure_physio(besm6_media_model* model, int present,
                                  int mapped_drum);
int besm6_media_physio_present(besm6_media_model* model);
void besm6_media_copy_physio_from_slot(besm6_media_model* model, int slot);
uint64_t besm6_media_read_physio_word(besm6_media_model* model, uint32_t word);
void besm6_media_write_physio_word(besm6_media_model* model, uint32_t word,
                                   uint64_t value);

/* Device attachment (media_config_we_i): unit 24..55, present/writable. */
int besm6_media_configure_unit(besm6_media_model* model, int unit,
                               uint64_t tape_id, int present, int writable);

/* Unit inspection.  Out-of-range units report zero/false. */
int besm6_media_unit_valid(besm6_media_model* model, int unit);
int besm6_media_unit_writable(besm6_media_model* model, int unit);
int besm6_media_unit_zero(besm6_media_model* model, int unit);
int besm6_media_unit_findable(besm6_media_model* model, int unit);
int besm6_media_unit_dirty(besm6_media_model* model, int unit);
int besm6_media_unit_indexed(besm6_media_model* model, int unit);
int besm6_media_unit_slot(besm6_media_model* model, int unit);
int besm6_media_unit_zones(besm6_media_model* model, int unit);
uint64_t besm6_media_unit_tape_id(besm6_media_model* model, int unit);
int besm6_media_find_unit(besm6_media_model* model, uint64_t tape_id);
uint32_t besm6_media_valid_mask(besm6_media_model* model);
uint32_t besm6_media_writable_mask(besm6_media_model* model);
uint32_t besm6_media_findable_mask(besm6_media_model* model);
uint32_t besm6_media_indexed_mask(besm6_media_model* model);
uint32_t besm6_media_owned_slot_mask(besm6_media_model* model);

/* Embedded E57 file catalog.  add_file returns the 1-based catalog index. */
void besm6_media_set_file_catalog_enabled(besm6_media_model* model, int on);
int besm6_media_file_catalog_enabled(besm6_media_model* model);
void besm6_media_clear_files(besm6_media_model* model);
int besm6_media_add_file(besm6_media_model* model, uint64_t disc,
                         uint64_t name_word, int slot, int zones);
int besm6_media_file_count(besm6_media_model* model);
int besm6_media_file_index_at(besm6_media_model* model, int position);
int besm6_media_file_slot_at(besm6_media_model* model, int position);
int besm6_media_file_zones_at(besm6_media_model* model, int position);
uint64_t besm6_media_file_disc_at(besm6_media_model* model, int position);
void besm6_media_set_scratch_slot(besm6_media_model* model, int slot);

/* Terminal output.  Returns the next byte 0..255, or -1 when empty. */
int besm6_media_take_char(besm6_media_model* model);
void besm6_media_clear_output(besm6_media_model* model);

/* Terminal input.  The host queues complete UTF-8 lines (without a trailing
   newline); E71 flags==6 consumes one and writes KOI-7 + NUL into guest
   memory.  An empty queue is an immediate failure, never a blocking wait. */
void besm6_media_push_terminal_line(besm6_media_model* model, const char* line);
int besm6_media_terminal_input_pending(besm6_media_model* model);
int besm6_media_terminal_input_ready(besm6_media_model* model);
void besm6_media_set_terminal_input_enabled(besm6_media_model* model, int on);

#ifdef __cplusplus
}
#endif

#endif  /* BESM6_MEDIA_DPI_H */
