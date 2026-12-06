// media_model.cpp - standalone BESM-6 media service model.
//
// Semantics are mirrored from sv/rtl/services/besm6_media.sv and the C# reference
// (HostedStorageService.*.cs, TapeMountService.cs, TapeImage.cs).  The RTL is
// the sign-off reference; ambiguous corners are called out in README.md.
#include "media_model.h"

#include <algorithm>
#include <cctype>
#include <cstring>

namespace besm6_media {
namespace {

constexpr uint64_t kMask41 = (1ull << 41) - 1;
constexpr uint64_t kBit47 = 1ull << 47;
constexpr uint64_t kE57KeyValue = 0xD38EA0800000ull;
constexpr uint64_t kE57KeyMask = 0xFFFFE0F00000ull;
constexpr uint64_t kE57DiscMask = 0xFFFFFFFFF000ull;
constexpr uint64_t kE57DiscLocal = 0xB2F8E1B00000ull;
constexpr uint64_t kE57DiscHome = 0xA2FB65000000ull;
constexpr uint64_t kE57DiscTmp = 0xD2DC00000000ull;
constexpr int kE57FileAddr = 077777;  // octal
constexpr int kFileListMax = 64;      // RTL E57_FS_MAX
constexpr uint64_t kLow29 = (1ull << 29) - 1;

// E57 tape control bits (HostedStorageService.Files.cs).
constexpr uint32_t kE57Write = 1u << 6;   // 0o100
constexpr uint32_t kE57Assign = 1u << 10; // 0o2000
constexpr uint32_t kE57Release = 1u << 11; // 0o4000
constexpr uint32_t kE57Ready = 1u << 5;   // 0o40

int hb41_floor(uint64_t v) {
  int h = -1;
  uint64_t t = v & kMask41;
  if (t != 0) {
    h = 0;
    if ((t & 0x1FF00000000ull) != 0) { h += 32; t >>= 32; }
    if ((t & 0x000FFFF0000ull) != 0) { h += 16; t >>= 16; }
    if ((t & 0x000000FF00ull) != 0) { h += 8; t >>= 8; }
    if ((t & 0x00000000F0ull) != 0) { h += 4; t >>= 4; }
    if ((t & 0x000000000Cull) != 0) { h += 2; t >>= 2; }
    if ((t & 0x0000000002ull) != 0) h += 1;
  }
  return h;
}

uint64_t b6_finish_floor(int er, uint64_t r, bool neg) {
  uint64_t mag = r & kMask41;
  if (mag == 0) return 0;
  if (neg && mag == (1ull << 39)) {
    mag = 1ull << 40;
    er -= 1;
  }
  if (er < 0) return 0;
  if (er > 127) return neg ? 0xFF0000000000ull : 0xFEFFFFFFFFFFull;
  uint64_t out = neg ? ((~mag + 1ull) & kMask41) : mag;
  return (static_cast<uint64_t>(er & 0x7F) << 41) | out;
}

}  // namespace

MediaModel::MediaModel(int volume_slots) {
  if (volume_slots < 1) volume_slots = 1;
  volume_slots_ = volume_slots;
  drums_.assign(kDrumBanks, std::vector<uint64_t>(kDrumWords, 0));
  disks_.assign(volume_slots_, std::vector<uint64_t>(kDiskWords, 0));
  catalog_.assign(volume_slots_, VolumeInfo{});
  physio_.assign(kDiskWords, 0);
  memory_.assign(kMemoryWords, 0);
  reset();
}

void MediaModel::reset() {
  for (auto& u : units_) u = UnitState{};
  mount_seq_ = 0;
  indexed_mask_ = 0;
  m_.fill(0);
  output_.clear();
  last_attach_ = AttachInfo{};
  physio_present_ = false;
  mapped_drum_ = 17;
  mapped_valid_ = true;
}

uint64_t MediaModel::read_word(uint32_t addr) const {
  return memory_[addr & (kMemoryWords - 1)] & kWordMask;
}

void MediaModel::write_word(uint32_t addr, uint64_t value) {
  memory_[addr & (kMemoryWords - 1)] = value & kWordMask;
}

void MediaModel::set_m(int reg, uint16_t value) {
  if (reg <= 0 || reg >= static_cast<int>(m_.size())) return;
  m_[reg] = static_cast<uint16_t>(value & 0x7FFF);
}

uint16_t MediaModel::m(int reg) const {
  if (reg <= 0 || reg >= static_cast<int>(m_.size())) return 0;
  return m_[reg];
}

bool MediaModel::valid_slot(int slot) const {
  return slot >= 0 && slot < volume_slots_;
}

void MediaModel::configure_volume(int slot, uint64_t id, bool present,
                                  bool writable) {
  if (!valid_slot(slot)) return;
  catalog_[slot].id = id & kWordMask;
  catalog_[slot].present = present;
  catalog_[slot].writable = writable;
}

VolumeInfo MediaModel::volume(int slot) const {
  if (!valid_slot(slot)) return VolumeInfo{};
  return catalog_[slot];
}

uint64_t MediaModel::read_disk_word(int slot, uint32_t word) const {
  if (!valid_slot(slot) || word >= static_cast<uint32_t>(kDiskWords)) return 0;
  return disks_[slot][word];
}

void MediaModel::write_disk_word(int slot, uint32_t word, uint64_t value) {
  if (!valid_slot(slot) || word >= static_cast<uint32_t>(kDiskWords)) return;
  disks_[slot][word] = value & kWordMask;
}

void MediaModel::clear_disk_slot(int slot, uint64_t fill) {
  if (!valid_slot(slot)) return;
  std::fill(disks_[slot].begin(), disks_[slot].end(), fill & kWordMask);
}

uint64_t MediaModel::read_drum_word(int bank, uint32_t word) const {
  if (bank < 0 || bank >= kDrumBanks || word >= kDrumWords) return 0;
  return drums_[bank][word];
}

void MediaModel::write_drum_word(int bank, uint32_t word, uint64_t value) {
  if (bank < 0 || bank >= kDrumBanks || word >= kDrumWords) return;
  drums_[bank][word] = value & kWordMask;
}

void MediaModel::clear_drum(int bank, uint64_t fill) {
  if (bank < 0 || bank >= kDrumBanks) return;
  std::fill(drums_[bank].begin(), drums_[bank].end(), fill & kWordMask);
}

void MediaModel::configure_physio(bool present, int mapped_drum) {
  physio_present_ = present;
  if (mapped_drum >= 0 && mapped_drum <= 31) {
    mapped_drum_ = mapped_drum;
    mapped_valid_ = true;
  } else {
    mapped_valid_ = false;
  }
}

void MediaModel::copy_physio_from_slot(int slot) {
  if (!valid_slot(slot)) return;
  physio_ = disks_[slot];
}

uint64_t MediaModel::read_physio_word(uint32_t word) const {
  if (word >= static_cast<uint32_t>(kDiskWords)) return 0;
  return physio_[word];
}

void MediaModel::write_physio_word(uint32_t word, uint64_t value) {
  if (word >= static_cast<uint32_t>(kDiskWords)) return;
  physio_[word] = value & kWordMask;
}

// ---------------------------------------------------------------------------
// Unit table helpers
// ---------------------------------------------------------------------------

int MediaModel::unit_index(int unit) const {
  if (unit < kDiskFirstUnit || unit > kDiskLastUnit) return -1;
  return unit - kDiskFirstUnit;
}

bool MediaModel::unit_valid(int unit) const {
  const int idx = unit_index(unit);
  return idx >= 0 && units_[idx].valid;
}

UnitInfo MediaModel::unit(int unit) const {
  UnitInfo info;
  const int idx = unit_index(unit);
  if (idx < 0) return info;
  const UnitState& u = units_[idx];
  info.valid = u.valid;
  info.writable = u.writable;
  info.zero = u.zero;
  info.findable = u.findable;
  info.dirty = u.dirty;
  info.indexed = (indexed_mask_ & (1u << idx)) != 0;
  info.slot = u.slot;
  info.zones = u.zones;
  info.tape_id = u.tape_id;
  info.seq = u.seq;
  return info;
}

bool MediaModel::slot_owned(int slot) const {
  if (!valid_slot(slot)) return false;
  for (const auto& u : units_)
    if (u.valid && u.slot == slot) return true;
  return false;
}

bool MediaModel::slot_writable_owned(int slot) const {
  if (!valid_slot(slot)) return false;
  for (const auto& u : units_)
    if (u.valid && u.writable && u.slot == slot) return true;
  return false;
}

bool MediaModel::slot_dirty(int slot) const {
  if (!valid_slot(slot)) return false;
  for (const auto& u : units_)
    if (u.valid && u.writable && u.dirty && u.slot == slot) return true;
  return false;
}

bool MediaModel::slot_owned_elsewhere(int slot, int exclude_idx) const {
  for (int i = 0; i < kDiskUnitCount; ++i)
    if (i != exclude_idx && units_[i].valid && units_[i].slot == slot)
      return true;
  return false;
}

int MediaModel::lowest_unowned_slot() const {
  for (int s = 0; s < volume_slots_; ++s)
    if (!slot_owned(s)) return s;
  return -1;
}

int MediaModel::lowest_absent_unowned_slot() const {
  for (int s = 0; s < volume_slots_; ++s)
    if (!catalog_[s].present && !slot_owned(s)) return s;
  return -1;
}

uint32_t MediaModel::id_match_mask(uint64_t id) const {
  uint32_t mask = 0;
  for (int i = 0; i < kDiskUnitCount; ++i)
    if (units_[i].tape_id == id) mask |= (1u << i);
  return mask;
}

int MediaModel::oldest_match_excluding(uint32_t exclude, uint64_t id) const {
  int best = -1;
  int best_seq = 0x7FFFFFFF;
  bool found = false;
  for (int i = 0; i < kDiskUnitCount; ++i) {
    if ((exclude & (1u << i)) != 0) continue;
    const UnitState& u = units_[i];
    if (!u.valid || !u.findable || u.tape_id != id) continue;
    if (!found || static_cast<int>(u.seq) < best_seq) {
      best = i;
      best_seq = u.seq;
      found = true;
    }
  }
  return best;
}

void MediaModel::release_units(uint32_t release_mask) {
  uint32_t new_indexed = indexed_mask_ & ~release_mask;
  for (int i = 0; i < kDiskUnitCount; ++i) {
    if ((release_mask & (1u << i)) == 0) continue;
    if ((indexed_mask_ & (1u << i)) == 0) continue;
    const int best = oldest_match_excluding(release_mask, units_[i].tape_id);
    if (best >= 0) new_indexed |= (1u << best);
  }
  indexed_mask_ = new_indexed;
  for (int i = 0; i < kDiskUnitCount; ++i) {
    if ((release_mask & (1u << i)) == 0) continue;
    units_[i].valid = false;
    units_[i].findable = false;
  }
}

void MediaModel::commit_mount(int idx, uint64_t tape_id, bool writable,
                              int slot, int zones, bool zero, bool findable) {
  const UnitState old = units_[idx];
  const bool old_indexed = (indexed_mask_ & (1u << idx)) != 0;

  if (findable) {
    uint32_t mask = indexed_mask_ & ~id_match_mask(tape_id);
    mask |= (1u << idx);
    if (old_indexed && old.tape_id != tape_id) {
      const int best = oldest_match_excluding(1u << idx, old.tape_id);
      if (best >= 0) mask |= (1u << best);
    }
    indexed_mask_ = mask;
  } else {
    indexed_mask_ &= ~(1u << idx);
  }

  UnitState u;
  u.valid = true;
  u.writable = writable;
  u.zero = zero;
  u.findable = findable;
  u.dirty = false;
  u.slot = slot;
  u.zones = zones;
  u.tape_id = tape_id & kWordMask;
  u.seq = static_cast<uint8_t>(++mount_seq_);
  units_[idx] = u;

  last_attach_ = AttachInfo{};
  last_attach_.valid = true;
  last_attach_.unit = 24 + idx;
  last_attach_.slot = slot;
  last_attach_.writable = writable;
  last_attach_.zero = zero;
}

void MediaModel::detach_config(int idx, uint64_t tape_id, bool writable) {
  uint32_t released = 1u << idx;
  uint32_t new_indexed = indexed_mask_ & ~released;
  if ((indexed_mask_ & released) != 0) {
    const int best = oldest_match_excluding(released, units_[idx].tape_id);
    if (best >= 0) new_indexed |= (1u << best);
  }
  indexed_mask_ = new_indexed;

  UnitState u = units_[idx];
  u.valid = false;
  u.writable = writable;
  u.zero = false;
  u.findable = false;
  u.dirty = false;
  u.slot = 0;
  u.zones = kDiskZones;
  u.tape_id = tape_id & kWordMask;
  units_[idx] = u;
}

void MediaModel::copy_slot(int src, int dst) {
  if (!valid_slot(src) || !valid_slot(dst)) return;
  disks_[dst] = disks_[src];
}

void MediaModel::zero_slot(int slot) {
  if (!valid_slot(slot)) return;
  std::fill(disks_[slot].begin(), disks_[slot].end(), 0);
}

int MediaModel::find_unit(uint64_t tape_id) const {
  int best = -1;
  int best_seq = -1;
  bool found = false;
  // Prefer the "indexed" per-id entry, exactly like find_unit() in the RTL.
  for (int i = 0; i < kDiskUnitCount; ++i) {
    const UnitState& u = units_[i];
    if (!u.valid || !u.findable || (indexed_mask_ & (1u << i)) == 0 ||
        u.tape_id != tape_id)
      continue;
    if (!found || static_cast<int>(u.seq) > best_seq) {
      best = i;
      best_seq = u.seq;
      found = true;
    }
  }
  if (!found) {
    for (int i = 0; i < kDiskUnitCount; ++i) {
      const UnitState& u = units_[i];
      if (!u.valid || !u.findable || u.tape_id != tape_id) continue;
      if (!found || static_cast<int>(u.seq) > best_seq) {
        best = i;
        best_seq = u.seq;
        found = true;
      }
    }
  }
  return best < 0 ? 0 : 24 + best;
}

uint32_t MediaModel::valid_mask() const {
  uint32_t mask = 0;
  for (int i = 0; i < kDiskUnitCount; ++i)
    if (units_[i].valid) mask |= (1u << i);
  return mask;
}

uint32_t MediaModel::writable_mask() const {
  uint32_t mask = 0;
  for (int i = 0; i < kDiskUnitCount; ++i)
    if (units_[i].valid && units_[i].writable) mask |= (1u << i);
  return mask;
}

uint32_t MediaModel::findable_mask() const {
  uint32_t mask = 0;
  for (int i = 0; i < kDiskUnitCount; ++i)
    if (units_[i].valid && units_[i].findable) mask |= (1u << i);
  return mask;
}

uint32_t MediaModel::indexed_mask() const { return indexed_mask_; }

uint32_t MediaModel::owned_slot_mask() const {
  uint32_t mask = 0;
  for (const auto& u : units_)
    if (u.valid && valid_slot(u.slot) && u.slot < 32)
      mask |= (1u << u.slot);
  return mask;
}

ServiceResult MediaModel::configure_unit(int unit, uint64_t tape_id,
                                         bool present, bool writable) {
  const int idx = unit_index(unit);
  if (idx < 0)
    return fail("media configuration: unit outside 24..55", false);

  if (present) {
    commit_mount(idx, tape_id, writable, 0, kDiskZones, false, true);
    // The RTL sets physio_present_q when disk unit 24 is configured present
    // and never clears it on detach.
    if (unit == kDiskFirstUnit) physio_present_ = true;
  } else {
    detach_config(idx, tape_id, writable);
  }
  return ok();
}

// ---------------------------------------------------------------------------
// Service dispatch
// ---------------------------------------------------------------------------

ServiceResult MediaModel::ok(uint64_t a, bool a_write) const {
  ServiceResult r;
  r.status = Status::kDone;
  r.done = true;
  r.a = a & kWordMask;
  r.a_write = a_write;
  return r;
}

ServiceResult MediaModel::fail(std::string message, bool unsupported) const {
  ServiceResult r;
  r.status = unsupported ? Status::kUnsupported : Status::kTrap;
  r.trap = true;
  r.unsupported = unsupported;
  r.message = std::move(message);
  return r;
}

ServiceResult MediaModel::service(int opcode, int ea, uint64_t a, int r) {
  (void)r;  // the media block ignores the common index register
  switch (opcode) {
    case kOpE57:
      return do_e57(static_cast<uint32_t>(ea) & 0x7FFF, a & kWordMask);
    case kOpE70:
      return do_e70(static_cast<uint32_t>(ea) & 0x7FFF, a & kWordMask);
    case kOpE71:
      return do_e71(static_cast<uint32_t>(ea) & 0x7FFF, a & kWordMask);
    default:
      return fail("unsupported media opcode", true);
  }
}

// ---------------------------------------------------------------------------
// E57: floor / delay / forex / tape / file catalog
// ---------------------------------------------------------------------------

uint64_t MediaModel::floor_word(uint64_t word) const {
  int ea = static_cast<int>((word >> 41) & 0x7F);
  uint64_t ra = word & kMask41;
  if (ra == 0) return 0;

  const bool nres = (ra & (1ull << 40)) != 0;
  if (nres) ra = ((~ra + 1ull) & kMask41);
  int h = hb41_floor(ra);
  if (h < 39) {
    ra = (ra << (39 - h)) & kMask41;
    ea -= (39 - h);
  } else if (h > 39) {
    ra = (ra >> (h - 39)) & kMask41;
    ea += (h - 39);
  }

  const int d = ea - 64;
  if (d >= 40) return b6_finish_floor(ea, ra, nres);
  if (d < 0) {
    return nres ? b6_finish_floor(64, (1ull << 40), true) : 0;
  }

  const int sh = 40 - d;
  uint64_t rr = ra >> sh;
  const uint64_t mask = (sh >= 64) ? ~0ull : ((1ull << sh) - 1ull);
  if (nres && (ra & mask) != 0) rr = (rr + 1ull) & kMask41;
  if (rr == 0) return 0;
  h = hb41_floor(rr);
  rr = (rr << (39 - h)) & kMask41;
  return b6_finish_floor(65 + h, rr, nres);
}

ServiceResult MediaModel::do_e57(uint32_t ea, uint64_t a) {
  if (ea == 0) return ok(floor_word(a), true);
  if (ea == 3) return ok(0, false);  // hosted delay no-op
  if (ea == 5) return ok(0, true);   // Forex compatibility: A = 0
  if (ea == static_cast<uint32_t>(kE57FileAddr)) return do_e57_file(a);
  if (ea >= 010) return do_e57_tape(ea, a);
  return fail("E57 control opcode not modelled", true);
}

ServiceResult MediaModel::do_e57_tape(uint32_t ea, uint64_t a) {
  if ((ea & kE57Assign) != 0) return e57_assign(ea, a);
  if ((ea & kE57Release) != 0) {
    if ((ea & kE57Ready) != 0) return ok(0, true);  // ready: no release mask
    return e57_release(ea, a);
  }
  return e57_find(a);
}

ServiceResult MediaModel::e57_assign(uint32_t ea, uint64_t a) {
  const int unit = static_cast<int>(m(13) & 0x7F);
  if (unit < kDiskFirstUnit || unit > kDiskLastUnit)
    return fail("E57 ASSIGN: unit outside 24..55", false);

  const int idx = unit - kDiskFirstUnit;
  if (units_[idx].valid) {
    if (units_[idx].tape_id == a) return ok(static_cast<uint64_t>(unit), true);
    return fail("E57 ASSIGN: unit already mounted with a different volume",
                false);
  }

  const bool write = (ea & kE57Write) != 0;

  for (int s = 0; s < volume_slots_; ++s) {
    if (!catalog_[s].present || catalog_[s].id != a) continue;

    if (write && !catalog_[s].writable)
      return fail("E57 ASSIGN: write request on a read-only volume", false);

    // Read-only mount may safely share a catalog image with no writable owner.
    if (!write && !slot_writable_owned(s)) {
      commit_mount(idx, a, false, s, kDiskZones, false, true);
      last_attach_.kind = 1;
      return ok(static_cast<uint64_t>(unit), true);
    }

    // A writable mount (or a read-only mount that cannot join a writable
    // owner) needs an independent private image.  A dirty source no longer
    // contains pristine catalog bytes, so it cannot be copied honestly.
    if (slot_dirty(s))
      return fail("E57 ASSIGN: source volume was already modified", false);
    const int dst = lowest_absent_unowned_slot();
    if (dst < 0)
      return fail("E57 ASSIGN: no absent free slot for a private image",
                  false);
    copy_slot(s, dst);
    commit_mount(idx, a, write && catalog_[s].writable, dst, kDiskZones,
                 false, true);
    last_attach_.kind = 1;
    return ok(static_cast<uint64_t>(unit), true);
  }

  return fail("E57 ASSIGN: volume id not found in catalog", false);
}

ServiceResult MediaModel::e57_release(uint32_t ea, uint64_t a) {
  (void)ea;
  uint32_t mask = 0;
  for (int i = 0; i < kDiskUnitCount; ++i)
    if ((a & (1ull << (47 - i))) != 0) mask |= (1u << i);
  release_units(mask);
  return ok(0, true);
}

ServiceResult MediaModel::e57_find(uint64_t a) {
  return ok(static_cast<uint64_t>(find_unit(a)), true);
}

// ---------------------------------------------------------------------------
// E57 0o77777 file catalog
// ---------------------------------------------------------------------------

bool MediaModel::disc_mask_equal(uint64_t word, uint64_t expected) {
  return (word & kE57DiscMask) == expected;
}

bool MediaModel::disc_supported(uint64_t word) {
  return disc_mask_equal(word, kE57DiscLocal) ||
         disc_mask_equal(word, kE57DiscHome) ||
         disc_mask_equal(word, kE57DiscTmp);
}

std::string MediaModel::iso_name(uint64_t word) {
  std::string out;
  out.reserve(6);
  for (int shift = 40; shift >= 0; shift -= 8) {
    unsigned char ch = static_cast<unsigned char>((word >> shift) & 0x7F);
    if (ch == 0)
      out.push_back(' ');
    else
      out.push_back(static_cast<char>(std::tolower(ch)));
  }
  while (!out.empty() && out.back() == ' ') out.pop_back();
  return out;
}

void MediaModel::set_file_catalog_enabled(bool enabled) {
  file_catalog_enabled_ = enabled;
}

void MediaModel::clear_files() {
  files_.clear();
  next_file_index_ = 1;
}

int MediaModel::add_file(uint64_t disc, uint64_t name_word, int slot,
                         int zones) {
  if (!valid_slot(slot)) slot = -1;
  FileEntry e;
  e.disc = disc & kWordMask;
  e.name = iso_name(name_word);
  e.index = next_file_index_++;
  e.slot = slot;
  e.zones = zones;
  files_.push_back(e);
  return e.index;
}

FileInfo MediaModel::file_at(int position) const {
  FileInfo info;
  if (position < 0 || position >= static_cast<int>(files_.size())) return info;
  const FileEntry& e = files_[position];
  info.disc = e.disc;
  info.name = e.name;
  info.index = e.index;
  info.slot = e.slot;
  info.zones = e.zones;
  return info;
}

int MediaModel::file_search(uint64_t disc, uint64_t name_word,
                            bool write_mode) const {
  const uint64_t masked = disc & kE57DiscMask;
  const std::string name = iso_name(name_word);
  for (const auto& e : files_) {
    if ((e.disc & kE57DiscMask) != masked) continue;
    if (!write_mode && e.name != name) continue;
    return e.index;
  }
  return 0;
}

int MediaModel::file_entry_index_by_index(int index) const {
  for (int i = 0; i < static_cast<int>(files_.size()); ++i)
    if (files_[i].index == index) return i;
  return -1;
}

void MediaModel::bind_file_unit(int idx, int slot, int zones, bool write_mode) {
  commit_mount(idx, 0, write_mode, slot, zones, false, false);
  last_attach_.kind = 2;
}

ServiceResult MediaModel::do_e57_file(uint64_t a) {
  if ((a & kE57KeyMask) != kE57KeyValue)
    return fail("E57 0o77777: wrong access key", false);

  const uint32_t info = static_cast<uint32_t>(a & 0x7FFF);
  const uint32_t op = static_cast<uint32_t>((a >> 15) & 0x1F);
  switch (op) {
    case 0: {
      const uint64_t word = read_word((info + 1) & 0x7FFF);
      if (disc_supported(word)) return ok(0, true);
      return fail("E57 VOLUME_OPEN: unsupported disc name", false);
    }
    case 2:
      return e57_file_search(a);
    case 3:
      return e57_file_open(a);
    case 4:
      return e57_scratch_open(a);
    default:
      // 1 (release volume), 5 (release file), 6 (release all), 31 (change
      // status) and unknown operations are explicit refusals in the RTL/C#.
      return fail("E57 0o77777: operation not supported", true);
  }
}

ServiceResult MediaModel::e57_file_search(uint64_t request) {
  const uint32_t info = static_cast<uint32_t>(request & 0x7FFF);
  const uint64_t disc = read_word(info);
  uint32_t addr = (info + 1) & 0x7FFF;

  for (int count = 0;; ++count) {
    const uint64_t item = read_word(addr);
    if (item == kBit47) return ok(0, true);
    if (count == kFileListMax - 1)
      return fail("E57 FILE_SEARCH: missing list terminator", false);
    if (!file_catalog_enabled_)
      return fail("E57 FILE_SEARCH: file catalog unavailable", false);

    const uint64_t name = read_word((addr + 1) & 0x7FFF);
    uint64_t reply = read_word((addr + 2) & 0x7FFF);
    const bool write_mode = ((reply >> 29) & 1) != 0;
    const int index = file_search(disc, name, write_mode);
    const uint64_t error = (index == 0) ? (write_mode ? 8ull : 16ull) : 0ull;

    reply &= ~kLow29;
    reply &= ~(0x3Full << 42);
    reply |= static_cast<uint64_t>(index) & kLow29;
    reply |= (error & 0x3F) << 42;
    write_word((addr + 2) & 0x7FFF, reply);

    addr = (addr + 4) & 0x7FFF;
  }
}

ServiceResult MediaModel::e57_file_open(uint64_t request) {
  const uint32_t info = static_cast<uint32_t>(request & 0x7FFF);
  uint32_t addr = (info + 1) & 0x7FFF;

  for (int count = 0;; ++count) {
    uint64_t item = read_word(addr);
    if (item == 0) return ok(0, true);
    if (count == kFileListMax - 1)
      return fail("E57 FILE_OPEN: missing list terminator", false);

    const uint64_t offset = item & kLow29;
    const bool write_mode = ((item >> 29) & 1) != 0;
    const int unit = static_cast<int>((item >> 36) & 0x3F);

    if (unit < kDiskFirstUnit || unit > kDiskLastUnit)
      return fail("E57 FILE_OPEN: unit outside 24..55", true);
    if (!file_catalog_enabled_)
      return fail("E57 FILE_OPEN: file catalog unavailable", false);

    const int idx = unit - kDiskFirstUnit;
    int error = 0;

    if (units_[idx].valid) {
      error = 16;  // disk busy, same C# code
    } else if (offset == 0) {
      error = 8;  // no access
    } else {
      const int pos = file_entry_index_by_index(static_cast<int>(offset));
      if (pos < 0) {
        error = 8;
      } else {
        const FileEntry& e = files_[pos];
        if (e.slot < 0 || e.slot >= volume_slots_ || e.zones <= 0 ||
            e.zones > kDiskZones)
          return fail("E57 FILE_OPEN: catalog success without a usable slot",
                      false);
        if (write_mode && slot_owned(e.slot))
          return fail("E57 FILE_OPEN: unsafe writable slot sharing", false);
        if (!write_mode && slot_writable_owned(e.slot))
          return fail(
              "E57 FILE_OPEN: read-only mount cannot join a writable owner",
              false);
        bind_file_unit(idx, e.slot, e.zones, write_mode);
      }
    }

    item &= ~(0x3Full << 42);
    item |= (static_cast<uint64_t>(error) & 0x3F) << 42;
    write_word(addr, item);

    addr = (addr + 1) & 0x7FFF;
  }
}

ServiceResult MediaModel::e57_scratch_open(uint64_t request) {
  const uint32_t info = static_cast<uint32_t>(request & 0x7FFF);
  uint32_t addr = info;

  for (int count = 0;; ++count) {
    const uint64_t item = read_word(addr);
    if (item == 0) return ok(0, true);
    if (count == kFileListMax - 1)
      return fail("E57 SCRATCH_OPEN: missing list terminator", false);

    const int size = static_cast<int>(item & 0x1F);
    const int unit = static_cast<int>((item >> 36) & 0x3F);
    const int zones = (size == 0) ? 1 : size * 32;

    if (unit < kDiskFirstUnit || unit > kDiskLastUnit)
      return fail("E57 SCRATCH_OPEN: unit outside 24..55", true);
    if (zones > kDiskZones)
      return fail("E57 SCRATCH_OPEN: scratch image exceeds 288 zones", true);
    if (!file_catalog_enabled_)
      return fail("E57 SCRATCH_OPEN: file catalog unavailable", false);

    const int idx = unit - kDiskFirstUnit;
    if (units_[idx].valid)
      return fail("E57 SCRATCH_OPEN: unit already mounted", false);

    int slot;
    if (scratch_slot_ >= 0) {
      if (!valid_slot(scratch_slot_))
        return fail("E57 SCRATCH_OPEN: nominated slot out of range", false);
      if (slot_owned(scratch_slot_))
        return fail("E57 SCRATCH_OPEN: nominated slot already owned", false);
      slot = scratch_slot_;
    } else {
      slot = lowest_absent_unowned_slot();
      if (slot < 0)
        return fail("E57 SCRATCH_OPEN: no free catalog slot", false);
    }

    // The external catalog must materialize a zeroed image in the slot.
    zero_slot(slot);
    bind_file_unit(idx, slot, zones, true);

    addr = (addr + 1) & 0x7FFF;
  }
}

// ---------------------------------------------------------------------------
// E70: drum / disk transfer
// ---------------------------------------------------------------------------

ServiceResult MediaModel::do_e70(uint32_t ea, uint64_t a) {
  const uint64_t ctrl = (ea == 0) ? a : read_word(ea);

  const int unit = static_cast<int>((ctrl >> 12) & 0x3F);
  const bool is_read = ((ctrl >> 39) & 1) != 0;
  const bool phys = ((ctrl >> 38) & 1) != 0;
  const bool sect = ((ctrl >> 47) & 1) != 0;
  const bool raw = ((ctrl >> 35) & 1) != 0;
  const bool seek = ((ctrl >> 40) & 1) != 0;
  int tract = static_cast<int>(ctrl & 0x1F);
  int sector = static_cast<int>((ctrl >> 6) & 0x3);
  const int paragraph = static_cast<int>((ctrl >> 24) & 0x3);
  const int page = static_cast<int>((ctrl >> 30) & 0x1F);
  const uint32_t raw12 = static_cast<uint32_t>(ctrl & 0xFFF);
  if (sect && raw) {
    tract = static_cast<int>((raw12 >> 2) & 0x1F);
    sector = static_cast<int>(raw12 & 0x3);
  }

  if (unit >= kDiskFirstUnit) {
    if (unit > kDiskLastUnit)
      return fail("E70: disk unit outside 24..55", true);
    // Hosted C# treats a disk seek as a non-data no-op before mounting or
    // checking zones; the RTL does the same.
    if (seek) return ok(0, false);

    const int idx = unit - kDiskFirstUnit;
    if (!units_[idx].valid) {
      // C# E70 lazily MountTape(0, unit): empty read-only 288-zone image,
      // bound to the lowest catalog slot not owned by a live unit.
      const int slot = lowest_unowned_slot();
      if (slot < 0)
        return fail("E70: no free slot for lazy mount", false);
      commit_mount(idx, 0, false, slot, kDiskZones, true, true);
      last_attach_.kind = 3;
    }

    const UnitState& u = units_[idx];
    if (u.slot < 0 || u.slot >= volume_slots_ || u.zones <= 0)
      return fail("E70: mounted disk has no usable dense slot", false);

    const int zone = static_cast<int>(ctrl & 0xFFF);
    const int mem_base = (page << 10) & 0x7FFF;

    if (u.zero || zone >= u.zones || zone >= kDiskZones) {
      // TapeImage reads past the image as zero and drops out-of-range writes.
      if (is_read)
        for (int i = 0; i < 1024; ++i)
          write_word(static_cast<uint32_t>(mem_base + i), 0);
      return ok(0, false);
    }

    if (!is_read && !u.writable) return ok(0, false);  // read-only write: drop

    const int off = zone * 1024;
    if (is_read) {
      for (int i = 0; i < 1024; ++i)
        write_word(static_cast<uint32_t>(mem_base + i),
                   disks_[u.slot][off + i]);
    } else {
      for (int i = 0; i < 1024; ++i)
        disks_[u.slot][off + i] =
            memory_[(mem_base + i) & (kMemoryWords - 1)] & kWordMask;
      units_[idx].dirty = true;
    }
    return ok(0, false);
  }

  // Drum path.  C# uses unit & 31 for the controller.
  const int bank = unit & 31;
  const int count = sect ? 256 : 1024;
  int mem_base = (page << 10);
  if (sect) mem_base += (paragraph << 8);
  mem_base &= 0x7FFF;

  const bool mapped = phys && mapped_valid_ && (unit >= mapped_drum_);
  if (mapped) {
    const int zone = tract + (unit - mapped_drum_) * 32;
    if (zone >= kDiskZones)
      return fail("E70: MapDrumToDisk zone outside 288", false);
    if (!physio_present_)
      return fail("E70: physIo disk clone is not attached", true);

    const int base = zone * 1024 + (sect ? sector * 256 : 0);
    if (is_read) {
      for (int i = 0; i < count; ++i)
        write_word(static_cast<uint32_t>(mem_base + i), physio_[base + i]);
    } else {
      for (int i = 0; i < count; ++i)
        physio_[base + i] =
            memory_[(mem_base + i) & (kMemoryWords - 1)] & kWordMask;
    }
    return ok(0, false);
  }

  if (bank < 0 || bank >= kDrumBanks)
    return fail("E70: drum controller not modelled", true);

  const int base = tract * 1024 + (sect ? sector * 256 : 0);
  if (is_read) {
    for (int i = 0; i < count; ++i)
      write_word(static_cast<uint32_t>(mem_base + i), drums_[bank][base + i]);
  } else {
    for (int i = 0; i < count; ++i)
      drums_[bank][base + i] =
          memory_[(mem_base + i) & (kMemoryWords - 1)] & kWordMask;
  }
  return ok(0, false);
}

// ---------------------------------------------------------------------------
// E71: terminal output
// ---------------------------------------------------------------------------

ServiceResult MediaModel::do_e71(uint32_t ea, uint64_t a) {
  (void)a;
  const uint64_t ctrl = read_word(ea);
  const int start_reg = static_cast<int>((ctrl >> 44) & 0xF);
  const int flags = static_cast<int>((ctrl >> 39) & 0x1F);
  const int start_off = static_cast<int>((ctrl >> 24) & 0x7FFF);
  const int end_reg = static_cast<int>((ctrl >> 20) & 0xF);
  const int end_off = static_cast<int>(ctrl & 0x7FFF);

  const int start = (start_off + m(start_reg)) & 0x7FFF;
  const int end = (end_off + m(end_reg)) & 0x7FFF;

  if (flags == 0) return ok(0, false);
  if (flags != 4) return fail("E71: puncher/input mode not modelled", true);

  // The standalone model has no deferred *64 print stream, so the C#
  // _finishPrint() flush is a no-op here.  A hybrid shim must flush E64 before
  // calling E71 to preserve the C# output order (see README).
  int addr = start;
  int words = 0;
  bool stop = false;
  while (!stop && (end == 0 || addr <= end)) {
    if (words >= 4096) return fail("E71: text not terminated", false);
    const uint64_t word = read_word(static_cast<uint32_t>(addr));
    for (int b = 0; b < 6; ++b) {
      const unsigned char ch =
          static_cast<unsigned char>((word >> (40 - b * 8)) & 0xFF);
      if (ch == 0) {
        stop = true;
        break;
      }
      output_.push_back(static_cast<char>(ch));
    }
    addr = (addr + 1) & 0x7FFF;
    ++words;
  }
  output_.push_back('\n');
  return ok(0, false);
}

std::string MediaModel::take_output() {
  std::string out;
  out.swap(output_);
  return out;
}

int MediaModel::take_char() {
  if (output_.empty()) return -1;
  const int ch = static_cast<unsigned char>(output_.front());
  output_.erase(output_.begin());
  return ch;
}

}  // namespace besm6_media
