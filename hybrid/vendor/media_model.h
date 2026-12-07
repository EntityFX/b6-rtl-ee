// media_model.h - standalone C++ model of the BESM-6 media service.
//
// This is a functional, non-cycle-accurate model of sv/rtl/services/besm6_media.sv
// (*57 / *70 / *71) with the same dense disk/drum storage layout and the same
// external-volume/file-catalog policy used by the RTL and the C# reference
// (Besm6.Runtime HostedStorageService + TapeMountService + TapeImage).
//
// It is intended for two uses:
//   1. deterministic native unit tests (media_cpp/tests), and
//   2. a Verilator DPI shim that replaces the media RTL on the hybrid path.
//
// The media RTL remains the sign-off source of truth.  See README.md for the
// supported / unsupported boundary.  Nothing here claims full C# equivalence.
#ifndef BESM6_MEDIA_MODEL_H
#define BESM6_MEDIA_MODEL_H

#include <array>
#include <cstdint>
#include <deque>
#include <string>
#include <vector>

namespace besm6_media {

constexpr uint64_t kWordMask = 0xFFFFFFFFFFFFull;  // 48 bits
constexpr uint32_t kMemoryWords = 32768;           // guest service memory
constexpr int kDrumBanks = 24;
constexpr int kDrumWords = 32768;
constexpr int kDiskZones = 288;
constexpr int kDiskWords = kDiskZones * 1024;      // 294912
constexpr int kDiskFirstUnit = 24;
constexpr int kDiskLastUnit = 55;
constexpr int kDiskUnitCount = 32;

// Opcode values are decimal, matching the RTL service bus (7'd47/56/57).
enum Opcode : int {
  kOpE57 = 47,  // 0o57 tape/file service
  kOpE70 = 56,  // 0o70 drum/disk transfer
  kOpE71 = 57,  // 0o71 terminal output
};

enum class Status {
  kDone = 0,
  kTrap = 1,
  kUnsupported = 2,
};

struct ServiceResult {
  Status status = Status::kDone;
  uint64_t a = 0;
  bool a_write = false;
  bool done = false;
  bool trap = false;
  bool unsupported = false;
  bool halt = false;
  std::string message;
};

struct UnitInfo {
  bool valid = false;
  bool writable = false;
  bool zero = false;      // logically-zero lazy image (E70 MountTape(0, unit))
  bool findable = false;  // visible to E57 FIND
  bool dirty = false;     // writable image modified since mount
  bool indexed = false;   // carries the per-tape-id FIND index bit
  int slot = 0;           // dense volume slot
  int zones = 0;          // valid 1024-word zones
  uint64_t tape_id = 0;
  int seq = 0;            // 8-bit mount sequence (mod 256), as in the RTL
};

struct VolumeInfo {
  uint64_t id = 0;
  bool present = false;
  bool writable = false;
};

struct FileInfo {
  uint64_t disc = 0;
  std::string name;  // normalized ISO name, lower-case, trailing spaces removed
  int index = 0;
  int slot = -1;     // nominated dense volume slot, -1 = none
  int zones = 0;
};

class MediaModel {
 public:
  explicit MediaModel(int volume_slots = 3);

  // Mirrors the media block reset: FSM/unit table/registers/output are
  // cleared.  Media images, the volume catalog, the file catalog, the guest
  // service memory buffer and the host terminal-input queue are
  // environment-owned and are preserved (the RTL also keeps all of them
  // external).
  void reset();

  // ---- guest service memory (15-bit word addresses) ----------------------
  uint64_t read_word(uint32_t addr) const;
  void write_word(uint32_t addr, uint64_t value);
  const std::vector<uint64_t>& memory() const { return memory_; }
  std::vector<uint64_t>& memory() { return memory_; }

  // ---- M registers (M0 is the constant zero; M1..M15 are writable) ------
  void set_m(int reg, uint16_t value);
  uint16_t m(int reg) const;

  // ---- service entry point ----------------------------------------------
  // opcode: 47 (*57), 56 (*70), 57 (*71).
  // ea: 15-bit effective address (E57/E70 control/argument selection).
  // a: accumulator value.
  // r: common service bus index register, unused by media (kept for API
  //    symmetry with the RTL service bus).
  ServiceResult service(int opcode, int ea, uint64_t a, int r = 0);

  // ---- media images ------------------------------------------------------
  int volume_slots() const { return static_cast<int>(catalog_.size()); }
  bool valid_slot(int slot) const;
  void configure_volume(int slot, uint64_t id, bool present, bool writable);
  VolumeInfo volume(int slot) const;

  uint64_t read_disk_word(int slot, uint32_t word) const;
  void write_disk_word(int slot, uint32_t word, uint64_t value);
  void clear_disk_slot(int slot, uint64_t fill = 0);

  uint64_t read_drum_word(int bank, uint32_t word) const;
  void write_drum_word(int bank, uint32_t word, uint64_t value);
  void clear_drum(int bank, uint64_t fill = 0);

  // Independent writable physIo clone used by MapDrumToDisk(17, 24).
  void configure_physio(bool present, int mapped_drum = 17);
  bool physio_present() const { return physio_present_; }
  void copy_physio_from_slot(int slot);
  uint64_t read_physio_word(uint32_t word) const;
  void write_physio_word(uint32_t word, uint64_t value);

  // ---- device attachment (mirrors media_config_we_i) --------------------
  // present=1 attaches unit 24..55 to dense slot 0 with 288 zones, exactly
  // like a configuration mount in the RTL.  present=0 detaches the unit and
  // raises the same release bookkeeping as an E57 RELEASE of that unit.
  ServiceResult configure_unit(int unit, uint64_t tape_id, bool present,
                               bool writable);

  // ---- unit inspection ---------------------------------------------------
  int unit_index(int unit) const;  // 0..31 or -1
  bool unit_valid(int unit) const;
  UnitInfo unit(int unit) const;
  int find_unit(uint64_t tape_id) const;  // 0 or a unit in 24..55
  uint32_t valid_mask() const;
  uint32_t writable_mask() const;
  uint32_t findable_mask() const;
  uint32_t indexed_mask() const;
  uint32_t owned_slot_mask() const;

  // ---- embedded E57 file catalog ----------------------------------------
  // The RTL queries an external catalog.  This standalone model embeds a
  // small table so directed tests are self-contained.  The DPI shim may
  // populate it, but host file I/O is deliberately not modelled.
  void set_file_catalog_enabled(bool enabled);
  bool file_catalog_enabled() const { return file_catalog_enabled_; }
  void clear_files();
  // Adds one file and returns its 1-based catalog index.  slot is the dense
  // volume image the catalog nominates for FILE_OPEN (may be -1 for none).
  int add_file(uint64_t disc, uint64_t name_word, int slot, int zones);
  int file_count() const { return static_cast<int>(files_.size()); }
  FileInfo file_at(int position) const;
  // -1 means "auto-allocate the lowest catalog-absent, unowned slot" for
  // SCRATCH_OPEN; otherwise the catalog nominates this slot.
  void configure_scratch_slot(int slot) { scratch_slot_ = slot; }

  // ---- terminal output ---------------------------------------------------
  const std::string& output() const { return output_; }
  std::string take_output();
  int take_char();
  void clear_output() { output_.clear(); }

  // ---- terminal input ----------------------------------------------------
  // The host (hybrid/main.cpp or a unit test) queues complete lines.  The
  // model never blocks: E71 flags==6 fails immediately when the queue is empty.
  // The queue is bounded so a stuck host cannot grow it without limit.
  void push_terminal_line(const std::string& line);
  bool terminal_input_ready() const {
    return terminal_input_enabled_ && !terminal_input_.empty();
  }
  std::size_t terminal_input_pending() const { return terminal_input_.size(); }
  // Disabled by default, preserving the old E71 flags==6 unsupported refusal
  // for batch/standalone users that never wire a host line source.
  void set_terminal_input_enabled(bool enabled) {
    terminal_input_enabled_ = enabled;
  }
  bool terminal_input_enabled() const { return terminal_input_enabled_; }

 private:
  struct UnitState {
    bool valid = false;
    bool writable = false;
    bool zero = false;
    bool findable = false;
    bool dirty = false;
    int slot = 0;
    int zones = 0;
    uint64_t tape_id = 0;
    uint8_t seq = 0;
  };

  struct FileEntry {
    uint64_t disc = 0;
    std::string name;
    int index = 0;
    int slot = -1;
    int zones = 0;
  };

  struct AttachInfo {
    bool valid = false;
    int unit = 0;
    int slot = 0;
    bool writable = false;
    bool zero = false;
    int kind = 0;  // 0 config, 1 assign, 2 file, 3 lazy
  };

  // helpers
  ServiceResult ok(uint64_t a = 0, bool a_write = false) const;
  ServiceResult fail(std::string message, bool unsupported) const;
  uint64_t floor_word(uint64_t word) const;

  bool slot_owned(int slot) const;
  bool slot_writable_owned(int slot) const;
  bool slot_dirty(int slot) const;
  bool slot_owned_elsewhere(int slot, int exclude_idx) const;
  int lowest_unowned_slot() const;
  int lowest_absent_unowned_slot() const;

  uint32_t id_match_mask(uint64_t id) const;
  int oldest_match_excluding(uint32_t exclude, uint64_t id) const;
  void release_units(uint32_t release_mask);
  void commit_mount(int idx, uint64_t tape_id, bool writable, int slot, int zones,
                    bool zero, bool findable);
  void detach_config(int idx, uint64_t tape_id, bool writable);
  void copy_slot(int src, int dst);
  void zero_slot(int slot);

  ServiceResult do_e57(uint32_t ea, uint64_t a);
  ServiceResult do_e57_tape(uint32_t ea, uint64_t a);
  ServiceResult do_e57_file(uint64_t a);
  ServiceResult do_e70(uint32_t ea, uint64_t a);
  ServiceResult do_e71(uint32_t ea, uint64_t a);

  ServiceResult e57_assign(uint32_t ea, uint64_t a);
  ServiceResult e57_release(uint32_t ea, uint64_t a);
  ServiceResult e57_find(uint64_t a);
  ServiceResult e57_file_search(uint64_t request);
  ServiceResult e57_file_open(uint64_t request);
  ServiceResult e57_scratch_open(uint64_t request);

  int file_search(uint64_t disc, uint64_t name_word, bool write_mode) const;
  int file_entry_index_by_index(int index) const;
  void bind_file_unit(int idx, int slot, int zones, bool write_mode);

  static std::string iso_name(uint64_t word);
  static bool disc_supported(uint64_t word);
  static bool disc_mask_equal(uint64_t word, uint64_t expected);

  int volume_slots_;
  std::vector<std::vector<uint64_t>> drums_;
  std::vector<std::vector<uint64_t>> disks_;
  std::vector<VolumeInfo> catalog_;
  std::vector<uint64_t> physio_;
  bool physio_present_ = false;
  int mapped_drum_ = 17;
  bool mapped_valid_ = true;

  std::array<UnitState, kDiskUnitCount> units_{};
  uint8_t mount_seq_ = 0;
  uint32_t indexed_mask_ = 0;

  std::array<uint16_t, 16> m_{};  // M[0] is forced to 0
  std::vector<uint64_t> memory_;

  std::vector<FileEntry> files_;
  int next_file_index_ = 1;
  bool file_catalog_enabled_ = true;
  int scratch_slot_ = -1;

  std::string output_;
  std::deque<std::string> terminal_input_;  // bounded host line queue
  bool terminal_input_enabled_ = false;
  AttachInfo last_attach_;
};

}  // namespace besm6_media

#endif  // BESM6_MEDIA_MODEL_H
