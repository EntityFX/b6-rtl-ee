  function automatic logic slot_owned_elsewhere(
      input logic [31:0] valid,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot,
      input logic [5:0] excl);
    integer u;
    begin
      slot_owned_elsewhere = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1) begin
        if (({1'b0, u[4:0]} != excl) && valid[u] &&
            (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_owned_elsewhere = 1'b1;
      end
    end
  endfunction

  // E57 FIND: prefer the per-id _disksByTapeId entry (unit_indexed_q).  The
  // fallback scan by highest mount sequence keeps the pre-index behaviour for
  // defensive/initial states.  A zero id only matches a stored zero; it is
  // not a wildcard.  FILE_OPEN/SCRATCH_OPEN mounts are not findable.
  // `match_mask` is precomputed by the one shared id comparator network, so
  // this pass only walks the valid/findable/indexed flags and the mount
  // sequence.  It used to carry its own 32 x 48-bit id comparison.
  function automatic logic [5:0] find_unit_mask(input logic [31:0] valid,
                                                input logic [31:0] findable,
                                                input logic [32*SEQ_W-1:0] seqs,
                                                input logic [31:0] indexed,
                                                input logic [31:0] match_mask);
    integer i;
    logic   found_i;   // an indexed match wins outright
    logic   found_a;   // any findable match (fallback)
    logic [SEQ_W-1:0] best_i, best_a;
    logic [4:0] idx_i, idx_a;
    begin
      find_unit_mask = 6'd0;
      found_i   = 1'b0;
      found_a   = 1'b0;
      best_i    = '0;
      best_a    = '0;
      idx_i     = 5'd0;
      idx_a     = 5'd0;
      // One pass computes both classes; the indexed class has priority and
      // the fallback is only consulted when no indexed match exists.  This
      // preserves the two-pass C# order while sharing the id comparison.
      for (i = 0; i < DISK_UNITS; i = i + 1) begin
        if (valid[i] && findable[i] && match_mask[i]) begin
          if (indexed[i] &&
              (!found_i || (seq_of(seqs, i[4:0]) > best_i))) begin
            idx_i  = i[4:0];
            best_i = seq_of(seqs, i[4:0]);
            found_i = 1'b1;
          end
          if (!found_a || (seq_of(seqs, i[4:0]) > best_a)) begin
            idx_a  = i[4:0];
            best_a = seq_of(seqs, i[4:0]);
            found_a = 1'b1;
          end
        end
      end
      if (found_i)
        find_unit_mask = 6'd24 + {1'b0, idx_i};
      else if (found_a)
        find_unit_mask = 6'd24 + {1'b0, idx_a};
    end
  endfunction

  // C# fallback after releasing the indexed unit: walk the remaining findable
  // units in insertion (mount) order and take the first match.  Returns
  // 0..31 or -1 when no unit with `id` remains.
  function automatic integer oldest_match_index_mask(
      input logic [31:0] valid,
      input logic [31:0] findable,
      input logic [32*SEQ_W-1:0] seqs,
      input logic [31:0] exclude,
      input logic [31:0] match_mask);
    integer j;
    integer best;
    logic   found;
    logic [SEQ_W-1:0] best_seq;
    begin
      best     = -1;
      best_seq = '1;
      found    = 1'b0;
      for (j = 0; j < DISK_UNITS; j = j + 1) begin
        if (!exclude[j] && valid[j] && findable[j] && match_mask[j] &&
            (!found || (seq_of(seqs, j[4:0]) < best_seq))) begin
          best     = j;
          best_seq = seq_of(seqs, j[4:0]);
          found    = 1'b1;
        end
      end
      oldest_match_index_mask = best;
    end
  endfunction

  // Lowest set bit index of a non-zero mask (priority encoder).  Used by the
  // sequential release engine to walk the released+indexed unit set.
  function automatic logic [4:0] lowest_set(input logic [31:0] v);
    lowest_set = 5'd0;
    for (int i = 31; i >= 0; i = i - 1)
      if (v[i]) lowest_set = 5'(i);
  endfunction

  // Bounded read of a small one-bit-per-slot mask.  A size cast keeps the
  // comparison at the 32-bit parameter width; comparing the SLOT_W-bit index
  // directly would truncate a power-of-two VOLUME_SLOTS to zero.
  function automatic logic mask_bit(input logic [VOLUME_SLOTS-1:0] mask,
                                    input logic [SLOT_W-1:0] idx);
    mask_bit = (32'(idx) < VOLUME_SLOTS) ? mask[idx] : 1'b0;
  endfunction

  // External dense-image word address (slot base + word).
  function automatic logic [MEDIA_ADDR_W-1:0] disk_word_addr(
      input logic [SLOT_W-1:0] slot,
      input logic [18:0] word);
    disk_word_addr = DISK_BASE_W
                   + MEDIA_ADDR_W'(slot) * MEDIA_ADDR_W'(DISK_WORDS)
                   + MEDIA_ADDR_W'(word);
  endfunction

  // E57 RELEASE mask: C# bit `47 - diskIndex` for units 24..55.
  function automatic logic [31:0] release_mask(input logic [47:0] a);
    integer i;
    begin
      for (i = 0; i < DISK_UNITS; i = i + 1)
        release_mask[i] = a[47 - i];
    end
  endfunction

  // C# release/attach bit position for one disk unit.
  function automatic logic [47:0] unit_bit(input logic [5:0] unit);
    unit_bit = 48'd1 << (47 - (unit - DISK_BASE));
  endfunction
