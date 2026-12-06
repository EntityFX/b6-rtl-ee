  function automatic logic [7:0] menu_attr(input logic [5:0] row);
    automatic logic [7:0] slot;
    begin
      menu_attr = ATTR_MENU;
      slot = 8'd0;
      // Only rows 2..9 can carry the reverse-video cursor; rows 23..45 are
      // blank and must not inherit the selected-row attribute.
      if ((row >= 6'd2) && (row <= 6'd9)) begin
        slot = menu_page_i + 8'(row - 6'd2);
        if ((slot < menu_job_count_i) && (slot == menu_selected_i))
          menu_attr = ATTR_MENU_SEL;
      end
    end
  endfunction

  function automatic logic [14:0] m_at(input logic [4:0] idx);
    // `idx` is the packed field index 0..14, which is architectural M1..M15.
    // The BESM-6 M0 is the constant zero and is not stored.  Icarus does not
    // support a variable base part-select on a struct member; a case with
    // constant selects is equivalent and synthesizes to a mux.
    case (idx)
      5'd0:  m_at = dbg_m[0   +: 15];
      5'd1:  m_at = dbg_m[15  +: 15];
      5'd2:  m_at = dbg_m[30  +: 15];
      5'd3:  m_at = dbg_m[45  +: 15];
      5'd4:  m_at = dbg_m[60  +: 15];
      5'd5:  m_at = dbg_m[75  +: 15];
      5'd6:  m_at = dbg_m[90  +: 15];
      5'd7:  m_at = dbg_m[105 +: 15];
      5'd8:  m_at = dbg_m[120 +: 15];
      5'd9:  m_at = dbg_m[135 +: 15];
      5'd10: m_at = dbg_m[150 +: 15];
      5'd11: m_at = dbg_m[165 +: 15];
      5'd12: m_at = dbg_m[180 +: 15];
      5'd13: m_at = dbg_m[195 +: 15];
      5'd14: m_at = dbg_m[210 +: 15];
      default: m_at = 15'd0;
    endcase
  endfunction
