  function automatic logic [7:0] debug_cpi_char(input logic [6:0] col);
    automatic logic [7:0] c;
    c = SPACE;
    if (col == 7'd0) c = "C";
    else if (col == 7'd1) c = "P";
    else if (col == 7'd2) c = "I";
    else if (col == 7'd3) c = "(";
    else if (col == 7'd4) c = "h";
    else if (col == 7'd5) c = ")";
    else if (col >= 7'd7 && col <= 7'd10)
      c = hex_at({48'd0, cpi_value}, 7, 4, col);
    else if (col == 7'd13) c = "C";
    else if (col == 7'd14) c = "O";
    else if (col == 7'd15) c = "R";
    else if (col == 7'd16) c = "E";
    else if (col == 7'd18) c = core_mode_i ? "P" : "G";
    else if (col == 7'd19) c = core_mode_i ? "I" : "O";
    else if (col == 7'd20) c = core_mode_i ? "P" : "L";
    else if (col == 7'd21) c = core_mode_i ? "E" : "D";
    else if (col == 7'd24) c = "S";
    else if (col == 7'd25) c = "D";
    else if (col == 7'd27) c = sd_ok_i ? "O" : "N";
    else if (col == 7'd28) c = sd_ok_i ? "K" : "O";
    else if (col == 7'd31) c = "F";
    else if (col == 7'd32) c = "A";
    else if (col == 7'd33) c = "T";
    else if (col == 7'd35) c = fat_ok_i ? "O" : "N";
    else if (col == 7'd36) c = fat_ok_i ? "K" : "O";
    debug_cpi_char = c;
  endfunction

  function automatic logic [7:0] debug_halt_char(input logic [6:0] col);
    automatic logic [7:0] c;
    c = SPACE;
    if (col == 7'd0) c = "H";
    else if (col == 7'd1) c = "A";
    else if (col == 7'd2) c = "L";
    else if (col == 7'd3) c = "T";
    else if (col == 7'd5) c = halt_i ? "1" : "0";
    else if (col == 7'd7) c = "T";
    else if (col == 7'd8) c = "R";
    else if (col == 7'd9) c = "A";
    else if (col == 7'd10) c = "P";
    else if (col == 7'd12) c = trap_i ? "1" : "0";
    else if (col == 7'd14) c = "P";
    else if (col == 7'd15) c = "A";
    else if (col == 7'd16) c = "G";
    else if (col == 7'd17) c = "E";
    else if (col == 7'd19) c = dec_digit(8'(page_sel_i));
    else if (col == 7'd21) c = (page_sel_i == 2'd0) ? "A" :
                               (page_sel_i == 2'd1) ? "T" :
                               (page_sel_i == 2'd2) ? "D" : "M";
    else if (col == 7'd22) c = (page_sel_i == 2'd0) ? "C" :
                               (page_sel_i == 2'd1) ? "E" :
                               (page_sel_i == 2'd2) ? "B" : "E";
    else if (col == 7'd23) c = (page_sel_i == 2'd0) ? "P" :
                               (page_sel_i == 2'd1) ? "R" :
                               (page_sel_i == 2'd2) ? "G" : "N";
    else if (col == 7'd24) c = (page_sel_i == 2'd0) ? "U" :
                               (page_sel_i == 2'd1) ? "M" :
                               (page_sel_i == 2'd2) ? " " : "U";
    debug_halt_char = c;
  endfunction

  // C: 15-bit register value plus the apply-C flag.  R: all six bits in two
  // groups of three, with the historical two-digit octal value alongside.
  function automatic logic [7:0] debug_small_char(input logic [ROW_W-1:0] row,
                                                  input logic [COL_W-1:0] col);
    automatic logic [7:0] c;
    c = SPACE;
    if (row == 6'd3) begin
      if (col == 7'd0) c = "R";
      else if (col >= 7'd2 && col <= 7'd4)
        c = dbg_r[5'd7 - col] ? "1" : "0";
      else if (col == 7'd5) c = SPACE;
      else if (col >= 7'd6 && col <= 7'd8)
        c = dbg_r[5'd8 - col] ? "1" : "0";
      else if (col == 7'd10) c = "=";
      else if (col >= 7'd12 && col <= 7'd13)
        c = oct_field_char({58'd0, dbg_r}, 2, 12, col);
    end else if (row == 6'd4) begin
      if (col == 7'd0) c = "C";
      else if (col >= 7'd2 && col <= 7'd7)
        c = oct_field_char({49'd0, dbg_c_o}, 5, 2, col);
      else if (col == 7'd9) c = "A";
      else if (col == 7'd10) c = "C";
      else if (col == 7'd11) c = "T";
      else if (col == 7'd13) c = dbg_c_active ? "1" : "0";
    end else if (row == 6'd5) begin
      if (col == 7'd0) c = "K";
      else if (col >= 7'd2 && col <= 7'd7)
        c = oct_field_char({49'd0, dbg_k[14:0]}, 5, 2, col);
    end else if (row == 6'd6) begin
      if (col == 7'd0) c = "H";
      else if (col >= 7'd2 && col <= 7'd7)
        c = oct_field_char({49'd0, dbg_h[14:0]}, 5, 2, col);
    end
    debug_small_char = c;
  endfunction

  function automatic logic [7:0] debug_char(input logic [ROW_W-1:0] row,
                                            input logic [COL_W-1:0] col);
    automatic logic [7:0] c;
    automatic logic [4:0] mi;
    automatic int rcol;
    c = SPACE;
    rcol = int'(col) - 40;

    if (!WIDE128) begin
      // 80-column fallback: main registers left, auxiliary right.  This is a
      // second column, not a second register on the same line: every entry
      // still has its own line in its own column.
      if (col == 7'd38 && row <= 6'd24) c = "|";

      if (row == 6'd0) begin
        if (col <= 7'd11) c = text_at(TXT_DBG_TITLE, 12, int'(col));
        else if (col >= 7'd40 && col <= 7'd48)
          c = text_at(TXT_DBG_AUX, 9, rcol);
      end else if (row == 6'd1) begin
        if (col == 7'd0) c = "A";
        else if (col >= 7'd2 && col <= 7'd22)
          c = oct_field_char({16'd0, dbg_a}, 16, 2, col);
        else if (col == 7'd40) c = "P";
        else if (col == 7'd41) c = "C";
        else if (col >= 7'd43 && col <= 7'd48)
          c = oct_field_char({49'd0, dbg_pc}, 5, 43, col);
      end else if (row == 6'd2) begin
        if (col == 7'd0) c = "Y";
        else if (col >= 7'd2 && col <= 7'd22)
          c = oct_field_char({16'd0, dbg_y}, 16, 2, col);
        else if (col == 7'd40) c = "E";
        else if (col == 7'd41) c = "A";
        else if (col >= 7'd43 && col <= 7'd48)
          c = oct_field_char({49'd0, dbg_ea}, 5, 43, col);
      end else if (row >= 6'd3 && row <= 6'd6) begin
        if (col <= 7'd13) c = debug_small_char(row, col);
        else if (row != 6'd6 && col == 7'd40) c = (row == 6'd3) ? "S" :
                                                  (row == 6'd4) ? "I" : "M";
        else if (row != 6'd6 && col == 7'd41) c = (row == 6'd3) ? "T" :
                                                  (row == 6'd4) ? "R" : "M";
        else if (row != 6'd6 && col == 7'd42) c = (row == 6'd3) ? "G" :
                                                  (row == 6'd4) ? "Q" : "U";
        else if (row == 6'd3 && col == 7'd44) c = oct_digit(dbg_stage);
        else if (row == 6'd4 && col >= 7'd44 && col <= 7'd45)
          c = oct_field_char({58'd0, dbg_irq}, 2, 44, col);
        else if (row == 6'd5 && col == 7'd44)
          c = dbg_mmu_fault ? "1" : "0";
        else if (row == 6'd6 && col >= 7'd40 && col <= 7'd61)
          c = text_at(TXT_DBG_HLEG, 22, rcol);
      end else if (row >= 6'd7 && row <= 6'd22) begin
        mi = 5'(int'(row) - 7);
        if (col == 7'd0) c = "M";
        else if (col == 7'd1) c = (mi >= 5'd10) ? "1" : dec_digit(8'(mi));
        else if (col == 7'd2) c = (mi >= 5'd10) ? dec_digit(8'(mi)) : SPACE;
        else if (col >= 7'd5 && col <= 7'd10)
          c = oct_field_char({49'd0, (mi == 5'd0) ? 15'd0 : m_at(mi - 5'd1)},
                             5, 5, col);
        else if (row == 6'd7 && col == 7'd40) c = "I";
        else if (row == 6'd7 && col == 7'd41) c = "R";
        else if (row == 6'd7 && col >= 7'd43 && col <= 7'd63)
          c = oct_field_char({16'd0, dbg_opcode}, 16, 43, col);
        else if (row == 6'd8 && col == 7'd40) c = "P";
        else if (row == 6'd8 && col == 7'd41) c = "T";
        else if (row == 6'd8 && col == 7'd42) c = "E";
        else if (row == 6'd8 && col >= 7'd44 && col <= 7'd64)
          c = oct_field_char({16'd0, dbg_pte}, 16, 44, col);
        else if (row == 6'd10 && col == 7'd40) c = "R";
        else if (row == 6'd10 && col == 7'd41) c = "E";
        else if (row == 6'd10 && col == 7'd42) c = "T";
        else if (row == 6'd10 && col >= 7'd44 && col <= 7'd72)
          c = status_oct_field(1'b0, 44, col);
        else if (row == 6'd11 && col == 7'd40) c = "C";
        else if (row == 6'd11 && col == 7'd41) c = "Y";
        else if (row == 6'd11 && col == 7'd42) c = "C";
        else if (row == 6'd11 && col >= 7'd44 && col <= 7'd72)
          c = status_oct_field(1'b1, 44, col);
        else if (row == 6'd13 && col >= 7'd40)
          c = debug_cpi_char(7'(rcol));
        else if (row == 6'd14 && col >= 7'd40)
          c = debug_halt_char(7'(rcol));
      end else if (row == 6'd23) begin
        c = text_at(TXT_DBG_M0LEG, 36, int'(col));
      end else if (row == 6'd24) begin
        c = text_at(TXT_DBG_CLEG80, 18, int'(col));
      end
    end

    if (WIDE128) begin
    // 128-column single-column layout: one register per line.
    if (row == 6'd0) begin
      c = text_at(TXT_DBG_TITLE, 12, int'(col));
    end else if (row == 6'd1) begin
      if (col == 7'd0) c = "A";
      else if (col >= 7'd2 && col <= 7'd22)
        c = oct_field_char({16'd0, dbg_a}, 16, 2, col);
    end else if (row == 6'd2) begin
      if (col == 7'd0) c = "Y";
      else if (col >= 7'd2 && col <= 7'd22)
        c = oct_field_char({16'd0, dbg_y}, 16, 2, col);
    end else if (row >= 6'd3 && row <= 6'd6) begin
      if (col <= 7'd13) c = debug_small_char(row, col);
    end else if (row >= 6'd7 && row <= 6'd22) begin
      mi = 5'(int'(row) - 7);
      if (col == 7'd0) c = "M";
      else if (col == 7'd1) c = (mi >= 5'd10) ? "1" : dec_digit(8'(mi));
      else if (col == 7'd2) c = (mi >= 5'd10) ? dec_digit(8'(mi)) : SPACE;
      else if (col >= 7'd5 && col <= 7'd10)
        c = oct_field_char({49'd0, (mi == 5'd0) ? 15'd0 : m_at(mi - 5'd1)},
                           5, 5, col);
    end else if (row == 6'd23) begin
      c = text_at(TXT_DBG_SEP, 33, int'(col));
    end else if (row == 6'd24) begin
      if (col == 7'd0) c = "P";
      else if (col == 7'd1) c = "C";
      else if (col >= 7'd3 && col <= 7'd8)
        c = oct_field_char({49'd0, dbg_pc}, 5, 3, col);
    end else if (row == 6'd25) begin
      if (col == 7'd0) c = "E";
      else if (col == 7'd1) c = "A";
      else if (col >= 7'd3 && col <= 7'd8)
        c = oct_field_char({49'd0, dbg_ea}, 5, 3, col);
    end else if (row == 6'd26) begin
      case (col)
        7'd0: c = "S"; 7'd1: c = "T"; 7'd2: c = "G";
        7'd4: c = oct_digit(dbg_stage);
        default: c = SPACE;
      endcase
    end else if (row == 6'd27) begin
      if (col == 7'd0) c = "I";
      else if (col == 7'd1) c = "R";
      else if (col == 7'd2) c = "Q";
      else if (col >= 7'd4 && col <= 7'd5)
        c = oct_field_char({58'd0, dbg_irq}, 2, 4, col);
    end else if (row == 6'd28) begin
      if (col == 7'd0) c = "M";
      else if (col == 7'd1) c = "M";
      else if (col == 7'd2) c = "U";
      else if (col == 7'd4) c = dbg_mmu_fault ? "1" : "0";
    end else if (row == 6'd29) begin
      if (col == 7'd0) c = "I";
      else if (col == 7'd1) c = "R";
      else if (col >= 7'd3 && col <= 7'd23)
        c = oct_field_char({16'd0, dbg_opcode}, 16, 3, col);
    end else if (row == 6'd30) begin
      if (col == 7'd0) c = "P";
      else if (col == 7'd1) c = "T";
      else if (col == 7'd2) c = "E";
      else if (col >= 7'd4 && col <= 7'd24)
        c = oct_field_char({16'd0, dbg_pte}, 16, 4, col);
    end else if (row == 6'd31) begin
      if (col == 7'd0) c = "R";
      else if (col == 7'd1) c = "E";
      else if (col == 7'd2) c = "T";
      else if (col >= 7'd4 && col <= 7'd32)
        c = status_oct_field(1'b0, 4, col);
    end else if (row == 6'd32) begin
      if (col == 7'd0) c = "C";
      else if (col == 7'd1) c = "Y";
      else if (col == 7'd2) c = "C";
      else if (col >= 7'd4 && col <= 7'd32)
        c = status_oct_field(1'b1, 4, col);
    end else if (row == 6'd33) begin
      c = debug_cpi_char(col);
    end else if (row == 6'd34) begin
      c = debug_halt_char(col);
    end else if (row == 6'd35) begin
      c = text_at(TXT_DBG_RLEG, 40, int'(col));
    end else if (row == 6'd36) begin
      c = text_at(TXT_DBG_CLEG, 44, int'(col));
    end else if (row == 6'd37) begin
      c = text_at(TXT_DBG_M0LEG, 36, int'(col));
    end
    end

    debug_char = c;
  endfunction
