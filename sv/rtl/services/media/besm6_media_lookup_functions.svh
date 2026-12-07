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

  // ---------------------------------------------------------------------
  // Ranked catalog searches.
  //
  // These scans used to be serial 32-unit loops: every unit's compare
  // depended on the running winner, i.e. a 32-stage compare/select chain.
  // They are now 5-level balanced reductions over packed
  // {found, seq, unit} records, which selects the same unit.
  //
  // A record is {found, seq[SEQ_W-1:0], unit[4:0]}.  Combining two records
  // keeps the wanted sequence extreme; on a sequence tie it keeps the record
  // from the lower-index subtree.  The serial loops only replaced the winner
  // on a strict </> compare, so the first (lowest-index) unit at the extreme
  // sequence won; the tree reproduces that tie-break exactly.
  // ---------------------------------------------------------------------
  function automatic logic [SEQ_W+5:0] older_of(
      input logic [SEQ_W+5:0] a,
      input logic [SEQ_W+5:0] b);
    begin
      if (!a[SEQ_W+5])
        older_of = b;
      else if (!b[SEQ_W+5])
        older_of = a;
      else if (b[SEQ_W+4:5] < a[SEQ_W+4:5])
        older_of = b;
      else
        older_of = a;
    end
  endfunction

  function automatic logic [SEQ_W+5:0] newer_of(
      input logic [SEQ_W+5:0] a,
      input logic [SEQ_W+5:0] b);
    begin
      if (!a[SEQ_W+5])
        newer_of = b;
      else if (!b[SEQ_W+5])
        newer_of = a;
      else if (b[SEQ_W+4:5] > a[SEQ_W+4:5])
        newer_of = b;
      else
        newer_of = a;
    end
  endfunction

  // Highest mount sequence among `cand`; ties keep the lowest unit index.
  // Returns -1 when no candidate is set.
  function automatic integer newest_match_index(
      input logic [31:0] cand,
      input logic [32*SEQ_W-1:0] seqs);
    logic [32*(SEQ_W+6)-1:0] l0;
    logic [16*(SEQ_W+6)-1:0] l1;
    logic [ 8*(SEQ_W+6)-1:0] l2;
    logic [ 4*(SEQ_W+6)-1:0] l3;
    logic [ 2*(SEQ_W+6)-1:0] l4;
    logic [   (SEQ_W+6)-1:0] l5;
    integer i;
    begin
      for (i = 0; i < 32; i = i + 1)
        l0[i*(SEQ_W+6) +: (SEQ_W+6)] =
            {cand[i], seqs[i*SEQ_W +: SEQ_W], 5'(i)};
      for (i = 0; i < 16; i = i + 1)
        l1[i*(SEQ_W+6) +: (SEQ_W+6)] =
            newer_of(l0[(2*i)*(SEQ_W+6) +: (SEQ_W+6)],
                     l0[(2*i+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      for (i = 0; i < 8; i = i + 1)
        l2[i*(SEQ_W+6) +: (SEQ_W+6)] =
            newer_of(l1[(2*i)*(SEQ_W+6) +: (SEQ_W+6)],
                     l1[(2*i+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      for (i = 0; i < 4; i = i + 1)
        l3[i*(SEQ_W+6) +: (SEQ_W+6)] =
            newer_of(l2[(2*i)*(SEQ_W+6) +: (SEQ_W+6)],
                     l2[(2*i+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      for (i = 0; i < 2; i = i + 1)
        l4[i*(SEQ_W+6) +: (SEQ_W+6)] =
            newer_of(l3[(2*i)*(SEQ_W+6) +: (SEQ_W+6)],
                     l3[(2*i+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      l5 = newer_of(l4[0 +: (SEQ_W+6)],
                    l4[(SEQ_W+6) +: (SEQ_W+6)]);
      newest_match_index = -1;
      if (l5[SEQ_W+5])
        newest_match_index = l5[4:0];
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
    integer idx_i;
    integer idx_a;
    begin
      find_unit_mask = 6'd0;
      // The indexed class has priority and the fallback is only consulted
      // when no indexed match exists.  This preserves the two-pass C# order
      // while sharing the id comparison; both reductions are independent.
      idx_i = newest_match_index(valid & findable & match_mask & indexed, seqs);
      idx_a = newest_match_index(valid & findable & match_mask, seqs);
      if (idx_i >= 0)
        find_unit_mask = 6'd24 + 6'(idx_i);
      else if (idx_a >= 0)
        find_unit_mask = 6'd24 + 6'(idx_a);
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
    logic [31:0] cand;
    logic [32*(SEQ_W+6)-1:0] l0;
    logic [16*(SEQ_W+6)-1:0] l1;
    logic [ 8*(SEQ_W+6)-1:0] l2;
    logic [ 4*(SEQ_W+6)-1:0] l3;
    logic [ 2*(SEQ_W+6)-1:0] l4;
    logic [   (SEQ_W+6)-1:0] l5;
    integer j;
    begin
      cand = ~exclude & valid & findable & match_mask;
      for (j = 0; j < 32; j = j + 1)
        l0[j*(SEQ_W+6) +: (SEQ_W+6)] =
            {cand[j], seqs[j*SEQ_W +: SEQ_W], 5'(j)};
      for (j = 0; j < 16; j = j + 1)
        l1[j*(SEQ_W+6) +: (SEQ_W+6)] =
            older_of(l0[(2*j)*(SEQ_W+6) +: (SEQ_W+6)],
                     l0[(2*j+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      for (j = 0; j < 8; j = j + 1)
        l2[j*(SEQ_W+6) +: (SEQ_W+6)] =
            older_of(l1[(2*j)*(SEQ_W+6) +: (SEQ_W+6)],
                     l1[(2*j+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      for (j = 0; j < 4; j = j + 1)
        l3[j*(SEQ_W+6) +: (SEQ_W+6)] =
            older_of(l2[(2*j)*(SEQ_W+6) +: (SEQ_W+6)],
                     l2[(2*j+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      for (j = 0; j < 2; j = j + 1)
        l4[j*(SEQ_W+6) +: (SEQ_W+6)] =
            older_of(l3[(2*j)*(SEQ_W+6) +: (SEQ_W+6)],
                     l3[(2*j+1)*(SEQ_W+6) +: (SEQ_W+6)]);
      l5 = older_of(l4[0 +: (SEQ_W+6)],
                    l4[(SEQ_W+6) +: (SEQ_W+6)]);
      oldest_match_index_mask = -1;
      if (l5[SEQ_W+5])
        oldest_match_index_mask = l5[4:0];
    end
  endfunction

  // Balanced priority pick: `a` wins when it holds a set bit, so combining
  // lower-index subtrees on the left keeps the lowest index.
  function automatic logic [5:0] lower_of(
      input logic [5:0] a,
      input logic [5:0] b);
    begin
      if (a[5])
        lower_of = a;
      else
        lower_of = b;
    end
  endfunction

  // Lowest set bit index of a non-zero mask (priority encoder).  Used by the
  // sequential release engine to walk the released+indexed unit set.  A zero
  // mask returns 0, matching the previous scan's default.
  function automatic logic [4:0] lowest_set(input logic [31:0] v);
    logic [32*6-1:0] l0;
    logic [16*6-1:0] l1;
    logic [ 8*6-1:0] l2;
    logic [ 4*6-1:0] l3;
    logic [ 2*6-1:0] l4;
    logic [     5:0] l5;
    integer i;
    begin
      for (i = 0; i < 32; i = i + 1)
        l0[i*6 +: 6] = {v[i], 5'(i)};
      for (i = 0; i < 16; i = i + 1)
        l1[i*6 +: 6] = lower_of(l0[(2*i)*6 +: 6], l0[(2*i+1)*6 +: 6]);
      for (i = 0; i < 8; i = i + 1)
        l2[i*6 +: 6] = lower_of(l1[(2*i)*6 +: 6], l1[(2*i+1)*6 +: 6]);
      for (i = 0; i < 4; i = i + 1)
        l3[i*6 +: 6] = lower_of(l2[(2*i)*6 +: 6], l2[(2*i+1)*6 +: 6]);
      for (i = 0; i < 2; i = i + 1)
        l4[i*6 +: 6] = lower_of(l3[(2*i)*6 +: 6], l3[(2*i+1)*6 +: 6]);
      l5 = lower_of(l4[0 +: 6], l4[6 +: 6]);
      lowest_set = l5[5] ? l5[4:0] : 5'd0;
    end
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
