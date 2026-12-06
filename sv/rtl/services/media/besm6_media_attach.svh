  always_ff @(posedge clk or posedge rst) begin : p_attach
    integer i;
    if (rst) begin
      // Defined power-on attachment.  With BESM6_SIM_PRELOAD the plusarg
      // values replace these defaults; the guarded time-zero config above
      // applies before the first clock edge.
      unit_valid_q     <= 32'd0;
      unit_writable_q  <= 32'd0;
      unit_slots_q     <= '0;
      unit_zones_q     <= '0;
      unit_zero_q      <= 32'd0;
      unit_findable_q  <= 32'd0;
      unit_tape_ids_q  <= 1536'd0;
      unit_seq_q       <= '0;
      unit_dirty_q     <= 32'd0;
      unit_indexed_q   <= 32'd0;
      mount_seq_q      <= '0;
      disk_unit_q      <= DISK_BASE;
      tape_id_q        <= 48'd0;
      writable_q       <= 1'b1;
      active_slot_q    <= '0;
      physio_present_q <= 1'b0;
      mapped_drum_q    <= MAPPED_DRUM_DEFAULT;
      mapped_valid_q   <= 1'b1;
      attach_pulse_q   <= 1'b0;
      attach_mask_q    <= 48'd0;
      attach_unit_q    <= 6'd0;
      attach_slot_q    <= '0;
      attach_writable_q <= 1'b0;
      attach_kind_q    <= 2'd0;
      attach_zero_q    <= 1'b0;
`ifdef BESM6_SIM_PRELOAD
      if (preload_present) begin
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i == (preload_disk_unit - DISK_BASE)) begin
            unit_valid_q[i]             <= 1'b1;
            unit_writable_q[i]          <= preload_writable;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= '0;
            unit_zones_q[i*9 +: 9]      <= 9'd288;
            unit_zero_q[i]              <= 1'b0;
            unit_findable_q[i]          <= 1'b1;
            unit_tape_ids_q[i*48 +: 48] <= preload_tape_id;
            unit_seq_q[i*SEQ_W +: SEQ_W] <= '0;
            unit_dirty_q[i]             <= 1'b0;
            unit_indexed_q[i]           <= 1'b1;
          end
        end
      end
      disk_unit_q      <= preload_disk_unit;
      tape_id_q        <= preload_tape_id;
      writable_q       <= preload_writable;
      physio_present_q <= preload_present &&
                          (preload_disk_unit == MAPPED_DISK_UNIT);
      mapped_drum_q    <= preload_mapped_drum;
      mapped_valid_q   <= preload_mapped_valid;
`endif
    end else begin
      // Every non-reset cycle defaults the notification to idle; an actual
      // mount below raises it for exactly one cycle.
      attach_pulse_q <= 1'b0;
      if (e70_unit_write_commit)
        // unit 24..55 is already range-checked by e70_unit_write_commit; the
        // low five bits minus 24 give the 32-entry bank index.
        unit_dirty_q[ctrl_q[16:12] - DISK_BASE[4:0]] <= 1'b1;
      if (mount_ev) begin
        // Generic commit for a host configuration write, E57 ASSIGN and the
        // E70 lazy mount.  Slot/attach state commits in this cycle; the
        // indexed mask is corrected afterwards by p_rebuild.
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i[4:0] == ev_idx) begin
            unit_valid_q[i]             <= ev_present;
            unit_writable_q[i]          <= ev_writable;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= ev_slot;
            unit_zones_q[i*9 +: 9]      <= 9'd288;
            unit_zero_q[i]              <= ev_zero;
            unit_findable_q[i]          <= ev_findable;
            unit_tape_ids_q[i*48 +: 48] <= ev_id;
            unit_dirty_q[i]             <= 1'b0;
            if (ev_present)
              unit_seq_q[i*SEQ_W +: SEQ_W] <= mount_seq_q + 8'd1;
          end
        end
        // Immediate index entry for the mounted unit; p_rebuild then clears
        // the other same-id entries and restores the old-id fallback.
        unit_indexed_q[ev_idx] <= ev_present;
        disk_unit_q    <= ev_unit6;
        tape_id_q      <= ev_id;
        writable_q     <= ev_writable;
        active_slot_q  <= ev_slot;
        if (ev_present) begin
          mount_seq_q       <= mount_seq_q + 8'd1;
          attach_pulse_q    <= 1'b1;
          attach_mask_q     <= unit_bit(ev_unit6);
          attach_unit_q     <= ev_unit6;
          attach_slot_q     <= ev_slot;
          attach_writable_q <= ev_writable;
          attach_kind_q     <= (ev_kind == MK_CFG) ? ATT_CONFIG
                             : (ev_kind == MK_ATT) ? ATT_ASSIGN
                             : ATT_LAZY;
          attach_zero_q     <= ev_zero;
          if (ev_kind == MK_CFG && ev_unit6 == MAPPED_DISK_UNIT)
            physio_present_q <= 1'b1;
        end
      end else if (file_open_bind) begin
        // FILE_OPEN: the catalog already resolved the file and nominated the
        // dense slot.  Volume id 0 and findable=0 match TapeMountService's
        // FileMount (_disksByUnit only).
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i[4:0] == file_unit_idx) begin
            unit_valid_q[i]             <= 1'b1;
            unit_writable_q[i]          <= file_write_q;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= file_slot_i;
            unit_zones_q[i*9 +: 9]      <= file_slot_zones_i;
            unit_zero_q[i]              <= 1'b0;
            unit_findable_q[i]          <= 1'b0;
            unit_tape_ids_q[i*48 +: 48] <= 48'd0;
            unit_seq_q[i*SEQ_W +: SEQ_W] <= mount_seq_q + 8'd1;
            unit_dirty_q[i]             <= 1'b0;
            unit_indexed_q[i]           <= 1'b0;
          end
        end
        disk_unit_q   <= file_unit_q;
        tape_id_q     <= 48'd0;
        writable_q    <= file_write_q;
        active_slot_q <= file_slot_i;
        mount_seq_q   <= mount_seq_q + 8'd1;
        attach_pulse_q    <= 1'b1;
        attach_mask_q     <= unit_bit(file_unit_q);
        attach_unit_q     <= file_unit_q;
        attach_slot_q     <= file_slot_i;
        attach_writable_q <= file_write_q;
        attach_kind_q     <= ATT_FILE;
        attach_zero_q     <= 1'b0;
      end else if (file_scratch_bind) begin
        // SCRATCH_OPEN: C# ScratchMount creates a writable image with
        // max(1, zones) pages.  The catalog nominated the zeroed dense slot.
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i[4:0] == file_unit_idx) begin
            unit_valid_q[i]             <= 1'b1;
            unit_writable_q[i]          <= 1'b1;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= file_slot_i;
            // Scratch zone counts are bounded to <= DISK_ZONES by ST_E57_SO_READ,
            // so the stored 9-bit field is exact.
            unit_zones_q[i*9 +: 9]      <= file_zones_q[8:0];
            unit_zero_q[i]              <= 1'b0;
            unit_findable_q[i]          <= 1'b0;
            unit_tape_ids_q[i*48 +: 48] <= 48'd0;
            unit_seq_q[i*SEQ_W +: SEQ_W] <= mount_seq_q + 8'd1;
            unit_dirty_q[i]             <= 1'b0;
            unit_indexed_q[i]           <= 1'b0;
          end
        end
        disk_unit_q   <= file_unit_q;
        tape_id_q     <= 48'd0;
        writable_q    <= 1'b1;
        active_slot_q <= file_slot_i;
        mount_seq_q   <= mount_seq_q + 8'd1;
        attach_pulse_q    <= 1'b1;
        attach_mask_q     <= unit_bit(file_unit_q);
        attach_unit_q     <= file_unit_q;
        attach_slot_q     <= file_slot_i;
        attach_writable_q <= 1'b1;
        attach_kind_q     <= ATT_FILE;
        attach_zero_q     <= 1'b0;
      end else if (state_q == ST_E57_REL) begin
        // C# bitmask release over units 24..55.  The physIo clone is
        // independent and is not cleared.  The sequential engine produced
        // reidx_acc_q in ST_E57_REIDX.
        unit_valid_q    <= unit_valid_q & ~reidx_mask_q;
        unit_findable_q <= unit_findable_q & ~reidx_mask_q;
        unit_zero_q     <= unit_zero_q & ~reidx_mask_q;
        unit_dirty_q    <= unit_dirty_q & ~reidx_mask_q;
        unit_indexed_q  <= reidx_acc_q;
      end
      // Background index rebuild applies after the single-cycle commit.
      if (rb_apply_clear_q)
        unit_indexed_q <= unit_indexed_q & ~rb_clear_mask_q;
      if (rb_apply_set_q)
        unit_indexed_q[rb_set_idx_q] <= 1'b1;
    end
  end
