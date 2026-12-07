  // Combined owner walk for the three dense-slot masks.
  // bit 0 = owned by any live unit, bit 1 = owned by a writable unit,
  // bit 2 = owned by a dirty writable unit.  One 32-entry walk and one
  // slot comparator serve all three masks; the previous three functions each
  // instantiated their own 32-deep slot equality network.
  function automatic logic [2:0] slot_owner_flags(
      input logic [31:0] valid,
      input logic [31:0] writable,
      input logic [31:0] dirty,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    integer u;
    logic hit;
    begin
      slot_owner_flags = 3'b000;
      for (u = 0; u < DISK_UNITS; u = u + 1) begin
        hit = valid[u] && (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]);
        if (hit) begin
          slot_owner_flags[0] = 1'b1;
          if (writable[u]) begin
            slot_owner_flags[1] = 1'b1;
            if (dirty[u])
              slot_owner_flags[2] = 1'b1;
          end
        end
      end
    end
  endfunction

  // Thin compatibility wrappers around slot_owner_flags.  The RTL uses the
  // combined function directly; these names are the documented helper API and
  // are kept for the source-layout contract and external tooling.
  function automatic logic slot_owned_by_any(
      input logic [31:0] valid,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    logic [2:0] f;
    f = slot_owner_flags(valid, 32'd0, 32'd0, slots, slot);
    slot_owned_by_any = f[0];
  endfunction

  function automatic logic slot_writable_by_any(
      input logic [31:0] valid,
      input logic [31:0] writable,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    logic [2:0] f;
    f = slot_owner_flags(valid, writable, 32'd0, slots, slot);
    slot_writable_by_any = f[1];
  endfunction

  function automatic logic slot_dirty_by_any(
      input logic [31:0] valid,
      input logic [31:0] writable,
      input logic [31:0] dirty,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    logic [2:0] f;
    f = slot_owner_flags(valid, writable, dirty, slots, slot);
    slot_dirty_by_any = f[2];
  endfunction
