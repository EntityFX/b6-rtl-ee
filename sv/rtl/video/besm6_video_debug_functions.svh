  function automatic logic [7:0] debug_cpi_char(input logic [6:0] col);
    automatic logic [7:0]  c;
    automatic logic [31:0] core_w;
    automatic logic [15:0] sd_w, fat_w;
    c = SPACE;
    core_w = status_core_text(core_mode_i);
    sd_w   = status_ok_text(sd_ok_i);
    fat_w  = status_ok_text(fat_ok_i);
    if (col == 7'd0) c = "C";
    else if (col == 7'd1) c = "P";
    else if (col == 7'd2) c = "I";
    else if (col == 7'd3) c = "(";
    else if (col == 7'd4) c = "h";
    else if (col == 7'd5) c = ")";
    else if (col >= 7'd7 && col <= 7'd10)
      c = cpi_hex_char(7, col);
    else if (col == 7'd13) c = "C";
    else if (col == 7'd14) c = "O";
    else if (col == 7'd15) c = "R";
    else if (col == 7'd16) c = "E";
    else if (col == 7'd18) c = core_w[31:24];
    else if (col == 7'd19) c = core_w[23:16];
    else if (col == 7'd20) c = core_w[15:8];
    else if (col == 7'd21) c = core_w[7:0];
    else if (col == 7'd24) c = "S";
    else if (col == 7'd25) c = "D";
    else if (col == 7'd27) c = sd_w[15:8];
    else if (col == 7'd28) c = sd_w[7:0];
    else if (col == 7'd31) c = "F";
    else if (col == 7'd32) c = "A";
    else if (col == 7'd33) c = "T";
    else if (col == 7'd35) c = fat_w[15:8];
    else if (col == 7'd36) c = fat_w[7:0];
    debug_cpi_char = c;
  endfunction

  function automatic logic [7:0] debug_halt_char(input logic [6:0] col);
    automatic logic [7:0]  c;
    automatic logic [31:0] page_w;
    c = SPACE;
    page_w = status_page_text(page_sel_i);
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
    else if (col == 7'd21) c = page_w[31:24];
    else if (col == 7'd22) c = page_w[23:16];
    else if (col == 7'd23) c = page_w[15:8];
    else if (col == 7'd24) c = page_w[7:0];
    debug_halt_char = c;
  endfunction

  // C: 15-bit register value plus the apply-C flag.  R: all six bits in two
  // groups of three, with the historical two-digit octal value alongside.
  function automatic logic [7:0] debug_small_char(input logic [ROW_W-1:0] row,
                                                  input logic [COL_W-1:0] col);
    automatic logic [7:0]  c;
    automatic logic [14:0] v;
    c = SPACE;
    // C, K and H share the same 5-digit octal field; select the value once.
    v = (row == ROW_W'(5)) ? dbg_k[14:0] :
        (row == ROW_W'(6)) ? dbg_h[14:0] : dbg_c_o;
    if (row == ROW_W'(3)) begin
      if (col == 7'd0) c = "R";
      else if (col >= 7'd2 && col <= 7'd4)
        c = dbg_r[5'd7 - col] ? "1" : "0";
      else if (col == 7'd5) c = SPACE;
      else if (col >= 7'd6 && col <= 7'd8)
        c = dbg_r[5'd8 - col] ? "1" : "0";
      else if (col == 7'd10) c = "=";
      else if (col >= 7'd12 && col <= 7'd13)
        c = oct_field_char({58'd0, dbg_r}, 2, 12, col);
    end else if (row >= ROW_W'(4) && row <= ROW_W'(6)) begin
      if (col == 7'd0)
        c = (row == ROW_W'(4)) ? "C" : (row == ROW_W'(5)) ? "K" : "H";
      else if (col >= 7'd2 && col <= 7'd7)
        c = oct_field_char({49'd0, v}, 5, 2, col);
      else if (row == ROW_W'(4) && col == 7'd9) c = "A";
      else if (row == ROW_W'(4) && col == 7'd10) c = "C";
      else if (row == ROW_W'(4) && col == 7'd11) c = "T";
      else if (row == ROW_W'(4) && col == 7'd13)
        c = dbg_c_active ? "1" : "0";
    end
    debug_small_char = c;
  endfunction

  function automatic logic [7:0] debug_char(input logic [ROW_W-1:0] row,
                                            input logic [COL_W-1:0] col);
    automatic logic [7:0] c;
    automatic logic [4:0] mi;
    automatic int rcol;
    automatic int fstart;
    c = SPACE;
    rcol = int'(col) - 40;

    // Rows shared by both layouts: title, A/Y, the small registers and
    // M0..M15.  The layout-specific parts below only add the 80-column
    // auxiliary column or the extra 128-column rows.
    if (row == ROW_W'(0)) begin
      c = text_at(TXT_DBG_TITLE, 12, int'(col));
    end else if ((row == ROW_W'(1)) || (row == ROW_W'(2))) begin
      if (col == 7'd0) c = (row == ROW_W'(1)) ? "A" : "Y";
      else if (col >= 7'd2 && col <= 7'd22)
        c = oct_field_char({16'd0, (row == ROW_W'(1)) ? dbg_a : dbg_y},
                           16, 2, col);
    end else if (row >= ROW_W'(3) && row <= ROW_W'(6)) begin
      c = debug_small_char(row, col);
    end else if (row >= ROW_W'(7) && row <= ROW_W'(22)) begin
      mi = 5'(int'(row) - 7);
      if (col == 7'd0) c = "M";
      else if (col == 7'd1) c = (mi >= 5'd10) ? "1" : dec_digit(8'(mi));
      else if (col == 7'd2) c = (mi >= 5'd10) ? dec_digit(8'(mi)) : SPACE;
      else if (col >= 7'd5 && col <= 7'd10)
        c = oct_field_char({49'd0, (mi == 5'd0) ? 15'd0 : m_at(mi - 5'd1)},
                           5, 5, col);
    end

    if (!WIDE128) begin
      // 80-column fallback: main registers left, auxiliary right.  This is a
      // second column, not a second register on the same line: every entry
      // still has its own line in its own column.
      if (col == 7'd38 && row <= ROW_W'(24)) c = "|";

      if (row == ROW_W'(0)) begin
        if (col >= 7'd40 && col <= 7'd48)
          c = text_at(TXT_DBG_AUX, 9, rcol);
      end else if ((row == ROW_W'(1)) || (row == ROW_W'(2))) begin
        if (col == 7'd40) c = (row == ROW_W'(1)) ? "P" : "E";
        else if (col == 7'd41) c = (row == ROW_W'(1)) ? "C" : "A";
        else if (col >= 7'd43 && col <= 7'd48)
          c = oct_field_char({49'd0, (row == ROW_W'(1)) ? dbg_pc : dbg_ea},
                             5, 43, col);
      end else if (row >= ROW_W'(3) && row <= ROW_W'(6)) begin
        if (row != ROW_W'(6)) begin
          if (col == 7'd40) c = (row == ROW_W'(3)) ? "S" :
                                (row == ROW_W'(4)) ? "I" : "M";
          else if (col == 7'd41) c = (row == ROW_W'(3)) ? "T" :
                                     (row == ROW_W'(4)) ? "R" : "M";
          else if (col == 7'd42) c = (row == ROW_W'(3)) ? "G" :
                                     (row == ROW_W'(4)) ? "Q" : "U";
        end
        if (row == ROW_W'(3) && col == 7'd44) c = oct_digit(dbg_stage);
        else if (row == ROW_W'(4) && col >= 7'd44 && col <= 7'd45)
          c = oct_field_char({58'd0, dbg_irq}, 2, 44, col);
        else if (row == ROW_W'(5) && col == 7'd44)
          c = dbg_mmu_fault ? "1" : "0";
        else if (row == ROW_W'(6) && col >= 7'd40 && col <= 7'd61)
          c = text_at(TXT_DBG_HLEG, 22, rcol);
      end else if (row >= ROW_W'(7) && row <= ROW_W'(22)) begin
        if ((row == ROW_W'(7)) || (row == ROW_W'(8))) begin
          if (row == ROW_W'(7)) begin
            if (col == 7'd40) c = "I";
            else if (col == 7'd41) c = "R";
          end else begin
            if (col == 7'd40) c = "P";
            else if (col == 7'd41) c = "T";
            else if (col == 7'd42) c = "E";
          end
          fstart = (row == ROW_W'(7)) ? 43 : 44;
          if (col >= COL_W'(fstart) && col < COL_W'(fstart + 21))
            c = oct_field_char({16'd0, (row == ROW_W'(7)) ? dbg_opcode : dbg_pte},
                               16, fstart, col);
        end else if ((row == ROW_W'(10)) || (row == ROW_W'(11))) begin
          if (col == 7'd40) c = (row == ROW_W'(10)) ? "R" : "C";
          else if (col == 7'd41) c = (row == ROW_W'(10)) ? "E" : "Y";
          else if (col == 7'd42) c = (row == ROW_W'(10)) ? "T" : "C";
          else if (col >= 7'd44 && col <= 7'd72)
            c = status_oct_field(row == ROW_W'(11), 44, col);
        end else if (row == ROW_W'(13) && col >= 7'd40)
          c = debug_cpi_char(7'(rcol));
        else if (row == ROW_W'(14) && col >= 7'd40)
          c = debug_halt_char(7'(rcol));
      end else if (row == ROW_W'(23)) begin
        c = text_at(TXT_DBG_M0LEG, 36, int'(col));
      end else if (row == ROW_W'(24)) begin
        c = text_at(TXT_DBG_CLEG80, 18, int'(col));
      end
    end else begin
      // 128-column single-column layout: one register per line.
      if (row == ROW_W'(23)) begin
        c = text_at(TXT_DBG_SEP, 33, int'(col));
      end else if ((row == ROW_W'(24)) || (row == ROW_W'(25))) begin
        if (col == 7'd0) c = (row == ROW_W'(24)) ? "P" : "E";
        else if (col == 7'd1) c = (row == ROW_W'(24)) ? "C" : "A";
        else if (col >= 7'd3 && col <= 7'd8)
          c = oct_field_char({49'd0, (row == ROW_W'(24)) ? dbg_pc : dbg_ea},
                             5, 3, col);
      end else if (row == ROW_W'(26)) begin
        case (col)
          7'd0: c = "S"; 7'd1: c = "T"; 7'd2: c = "G";
          7'd4: c = oct_digit(dbg_stage);
          default: c = SPACE;
        endcase
      end else if (row == ROW_W'(27)) begin
        if (col == 7'd0) c = "I";
        else if (col == 7'd1) c = "R";
        else if (col == 7'd2) c = "Q";
        else if (col >= 7'd4 && col <= 7'd5)
          c = oct_field_char({58'd0, dbg_irq}, 2, 4, col);
      end else if (row == ROW_W'(28)) begin
        if (col == 7'd0) c = "M";
        else if (col == 7'd1) c = "M";
        else if (col == 7'd2) c = "U";
        else if (col == 7'd4) c = dbg_mmu_fault ? "1" : "0";
      end else if ((row == ROW_W'(29)) || (row == ROW_W'(30))) begin
        if (row == ROW_W'(29)) begin
          if (col == 7'd0) c = "I";
          else if (col == 7'd1) c = "R";
        end else begin
          if (col == 7'd0) c = "P";
          else if (col == 7'd1) c = "T";
          else if (col == 7'd2) c = "E";
        end
        fstart = (row == ROW_W'(29)) ? 3 : 4;
        if (col >= COL_W'(fstart) && col < COL_W'(fstart + 21))
          c = oct_field_char({16'd0, (row == ROW_W'(29)) ? dbg_opcode : dbg_pte},
                             16, fstart, col);
      end else if ((row == ROW_W'(31)) || (row == ROW_W'(32))) begin
        if (col == 7'd0) c = (row == ROW_W'(31)) ? "R" : "C";
        else if (col == 7'd1) c = (row == ROW_W'(31)) ? "E" : "Y";
        else if (col == 7'd2) c = (row == ROW_W'(31)) ? "T" : "C";
        else if (col >= 7'd4 && col <= 7'd32)
          c = status_oct_field(row == ROW_W'(32), 4, col);
      end else if (row == ROW_W'(33)) begin
        c = debug_cpi_char(col);
      end else if (row == ROW_W'(34)) begin
        c = debug_halt_char(col);
      end else if (row == ROW_W'(35)) begin
        c = text_at(TXT_DBG_RLEG, 40, int'(col));
      end else if (row == ROW_W'(36)) begin
        c = text_at(TXT_DBG_CLEG, 44, int'(col));
      end else if (row == ROW_W'(37)) begin
        c = text_at(TXT_DBG_M0LEG, 36, int'(col));
      end
    end

    debug_char = c;
  endfunction
