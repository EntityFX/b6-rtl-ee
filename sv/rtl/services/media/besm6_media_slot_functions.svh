  function automatic logic slot_owned_by_any(
      input logic [31:0] valid,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    integer u;
    begin
      slot_owned_by_any = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1)
        if (valid[u] && (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_owned_by_any = 1'b1;
    end
  endfunction

  function automatic logic slot_writable_by_any(
      input logic [31:0] valid,
      input logic [31:0] writable,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    integer u;
    begin
      slot_writable_by_any = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1)
        if (valid[u] && writable[u] &&
            (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_writable_by_any = 1'b1;
    end
  endfunction

  function automatic logic slot_dirty_by_any(
      input logic [31:0] valid,
      input logic [31:0] writable,
      input logic [31:0] dirty,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    integer u;
    begin
      slot_dirty_by_any = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1)
        if (valid[u] && writable[u] && dirty[u] &&
            (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_dirty_by_any = 1'b1;
    end
  endfunction
