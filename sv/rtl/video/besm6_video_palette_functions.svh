  function automatic logic [15:0] page_pre_cell(
      input logic [ROW_W-1:0] row,
      input logic [COL_W-1:0] col);
    automatic logic [ROW_W-1:0] lr;
    lr = row - ROW_W'(TEXT_TOP);
    if (page_sel_i == 2'd2) begin
      if (mem_view_i)
        page_pre_cell = {ATTR_DBG,
                         mem_char(lr, col, dump_rdata_i, dump_base_i,
                                  dump_valid_i)};
      else
        page_pre_cell = {ATTR_DBG, debug_char(lr, col)};
    end else begin
      page_pre_cell = {menu_attr(lr), menu_char(lr, col)};
    end
  endfunction

  function automatic logic [23:0] palette(input logic [1:0] idx);
    case (idx)
      2'd0: palette = 24'hC0C0C0;
      2'd1: palette = 24'h00FF66;
      2'd2: palette = 24'h00C8FF;
      default: palette = 24'hFFD040;
    endcase
  endfunction
