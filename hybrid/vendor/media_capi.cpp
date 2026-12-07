// media_dpi.cpp - C ABI wrapper around besm6_media::MediaModel.
#include "media_capi.h"

#include <cstring>
#include <new>

#include "media_model.h"

struct besm6_media_model {
  besm6_media::MediaModel impl;
  explicit besm6_media_model(int slots) : impl(slots) {}
};

using besm6_media::MediaModel;
using besm6_media::ServiceResult;
using besm6_media::Status;

namespace {

int status_code(Status status) {
  switch (status) {
    case Status::kDone:
      return BESM6_MEDIA_DONE;
    case Status::kTrap:
      return BESM6_MEDIA_TRAP;
    case Status::kUnsupported:
      return BESM6_MEDIA_UNSUPPORTED;
  }
  return BESM6_MEDIA_UNSUPPORTED;
}

MediaModel* model_of(besm6_media_model* handle) {
  return handle == nullptr ? nullptr : &handle->impl;
}

void copy_message(const std::string& message, char* out, int capacity) {
  if (out == nullptr || capacity <= 0) return;
  const size_t n = message.size() < static_cast<size_t>(capacity - 1)
                       ? message.size()
                       : static_cast<size_t>(capacity - 1);
  if (n != 0) std::memcpy(out, message.data(), n);
  out[n] = '\0';
}

}  // namespace

extern "C" {

besm6_media_model* besm6_media_create(int volume_slots) {
  try {
    return new besm6_media_model(volume_slots);
  } catch (const std::bad_alloc&) {
    return nullptr;
  }
}

void besm6_media_destroy(besm6_media_model* model) { delete model; }

void besm6_media_reset(besm6_media_model* model) {
  if (model != nullptr) model->impl.reset();
}

uint64_t besm6_media_read_mem(besm6_media_model* model, uint32_t addr) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->read_word(addr);
}

void besm6_media_write_mem(besm6_media_model* model, uint32_t addr,
                           uint64_t value) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->write_word(addr, value);
}

void besm6_media_set_m(besm6_media_model* model, int reg, uint16_t value) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->set_m(reg, value);
}

uint16_t besm6_media_get_m(besm6_media_model* model, int reg) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->m(reg);
}

int besm6_media_service(besm6_media_model* model, int opcode, int ea,
                        uint64_t a, int r, uint64_t* out_a,
                        int* out_a_write, int* out_halt, char* message,
                        int message_capacity) {
  MediaModel* m = model_of(model);
  if (m == nullptr) {
    copy_message("null media model", message, message_capacity);
    return BESM6_MEDIA_UNSUPPORTED;
  }
  const ServiceResult result = m->service(opcode, ea, a, r);
  if (out_a != nullptr) *out_a = result.a;
  if (out_a_write != nullptr) *out_a_write = result.a_write ? 1 : 0;
  if (out_halt != nullptr) *out_halt = result.halt ? 1 : 0;
  copy_message(result.message, message, message_capacity);
  return status_code(result.status);
}

int besm6_media_volume_slots(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->volume_slots();
}

void besm6_media_configure_volume(besm6_media_model* model, int slot,
                                  uint64_t id, int present, int writable) {
  MediaModel* m = model_of(model);
  if (m != nullptr)
    m->configure_volume(slot, id, present != 0, writable != 0);
}

uint64_t besm6_media_volume_id(besm6_media_model* model, int slot) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->volume(slot).id;
}

int besm6_media_volume_present(besm6_media_model* model, int slot) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->volume(slot).present ? 1 : 0;
}

int besm6_media_volume_writable(besm6_media_model* model, int slot) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->volume(slot).writable ? 1 : 0;
}

uint64_t besm6_media_read_disk_word(besm6_media_model* model, int slot,
                                    uint32_t word) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->read_disk_word(slot, word);
}

void besm6_media_write_disk_word(besm6_media_model* model, int slot,
                                 uint32_t word, uint64_t value) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->write_disk_word(slot, word, value);
}

void besm6_media_clear_disk_slot(besm6_media_model* model, int slot,
                                 uint64_t fill) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->clear_disk_slot(slot, fill);
}

uint64_t besm6_media_read_drum_word(besm6_media_model* model, int bank,
                                    uint32_t word) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->read_drum_word(bank, word);
}

void besm6_media_write_drum_word(besm6_media_model* model, int bank,
                                 uint32_t word, uint64_t value) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->write_drum_word(bank, word, value);
}

void besm6_media_clear_drum(besm6_media_model* model, int bank,
                            uint64_t fill) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->clear_drum(bank, fill);
}

void besm6_media_configure_physio(besm6_media_model* model, int present,
                                  int mapped_drum) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->configure_physio(present != 0, mapped_drum);
}

int besm6_media_physio_present(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->physio_present() ? 1 : 0;
}

void besm6_media_copy_physio_from_slot(besm6_media_model* model, int slot) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->copy_physio_from_slot(slot);
}

uint64_t besm6_media_read_physio_word(besm6_media_model* model, uint32_t word) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->read_physio_word(word);
}

void besm6_media_write_physio_word(besm6_media_model* model, uint32_t word,
                                   uint64_t value) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->write_physio_word(word, value);
}

int besm6_media_configure_unit(besm6_media_model* model, int unit,
                               uint64_t tape_id, int present, int writable) {
  MediaModel* m = model_of(model);
  if (m == nullptr) return BESM6_MEDIA_UNSUPPORTED;
  return status_code(
      m->configure_unit(unit, tape_id, present != 0, writable != 0).status);
}

int besm6_media_unit_valid(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->unit_valid(unit) ? 1 : 0;
}

int besm6_media_unit_writable(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->unit(unit).writable ? 1 : 0;
}

int besm6_media_unit_zero(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->unit(unit).zero ? 1 : 0;
}

int besm6_media_unit_findable(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->unit(unit).findable ? 1 : 0;
}

int besm6_media_unit_dirty(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->unit(unit).dirty ? 1 : 0;
}

int besm6_media_unit_indexed(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->unit(unit).indexed ? 1 : 0;
}

int besm6_media_unit_slot(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->unit(unit).slot;
}

int besm6_media_unit_zones(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->unit(unit).zones;
}

uint64_t besm6_media_unit_tape_id(besm6_media_model* model, int unit) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->unit(unit).tape_id;
}

int besm6_media_find_unit(besm6_media_model* model, uint64_t tape_id) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->find_unit(tape_id);
}

uint32_t besm6_media_valid_mask(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->valid_mask();
}

uint32_t besm6_media_writable_mask(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->writable_mask();
}

uint32_t besm6_media_findable_mask(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->findable_mask();
}

uint32_t besm6_media_indexed_mask(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->indexed_mask();
}

uint32_t besm6_media_owned_slot_mask(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->owned_slot_mask();
}

void besm6_media_set_file_catalog_enabled(besm6_media_model* model, int on) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->set_file_catalog_enabled(on != 0);
}

int besm6_media_file_catalog_enabled(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m != nullptr && m->file_catalog_enabled() ? 1 : 0;
}

void besm6_media_clear_files(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->clear_files();
}

int besm6_media_add_file(besm6_media_model* model, uint64_t disc,
                         uint64_t name_word, int slot, int zones) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->add_file(disc, name_word, slot, zones);
}

int besm6_media_file_count(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->file_count();
}

int besm6_media_file_index_at(besm6_media_model* model, int position) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->file_at(position).index;
}

int besm6_media_file_slot_at(besm6_media_model* model, int position) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->file_at(position).slot;
}

int besm6_media_file_zones_at(besm6_media_model* model, int position) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->file_at(position).zones;
}

uint64_t besm6_media_file_disc_at(besm6_media_model* model, int position) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : m->file_at(position).disc;
}

void besm6_media_set_scratch_slot(besm6_media_model* model, int slot) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->configure_scratch_slot(slot);
}

int besm6_media_take_char(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? -1 : m->take_char();
}

void besm6_media_clear_output(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->clear_output();
}

void besm6_media_push_terminal_line(besm6_media_model* model, const char* line) {
  MediaModel* m = model_of(model);
  if (m == nullptr) return;
  m->push_terminal_line(line == nullptr ? std::string() : std::string(line));
}

int besm6_media_terminal_input_pending(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return m == nullptr ? 0 : static_cast<int>(m->terminal_input_pending());
}

int besm6_media_terminal_input_ready(besm6_media_model* model) {
  MediaModel* m = model_of(model);
  return (m != nullptr && m->terminal_input_ready()) ? 1 : 0;
}

void besm6_media_set_terminal_input_enabled(besm6_media_model* model, int on) {
  MediaModel* m = model_of(model);
  if (m != nullptr) m->set_terminal_input_enabled(on != 0);
}

}  // extern "C"
