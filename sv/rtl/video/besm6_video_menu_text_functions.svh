  function automatic logic [7:0] text_at(input logic [8*80-1:0] s,
                                         input int len, input int idx);
    if ((idx >= 0) && (idx < len))
      text_at = s[(len - 1 - idx)*8 +: 8];
    else
      text_at = SPACE;
  endfunction

  function automatic logic [7:0] text6(input logic [47:0] s, input int idx);
    if ((idx >= 0) && (idx < 6))
      text6 = s[(5 - idx)*8 +: 8];
    else
      text6 = SPACE;
  endfunction

  // Select the six-byte state word once, then extract the requested column.
  // This is one 48-bit 8:1 mux instead of eight separate byte muxes.
  function automatic logic [47:0] menu_state_text(input logic [2:0] st);
    case (st)
      3'd0: menu_state_text = TXT_IDLE6;
      3'd1: menu_state_text = TXT_SCAN6;
      3'd2: menu_state_text = TXT_MENU6;
      3'd3: menu_state_text = TXT_CALC6;
      3'd4: menu_state_text = TXT_LOAD6;
      3'd5: menu_state_text = TXT_DONE6;
      3'd6: menu_state_text = TXT_ERROR6;
      default: menu_state_text = TXT_CANCEL6;
    endcase
  endfunction

  function automatic logic [7:0] menu_state_char(input logic [2:0] st,
                                                 input int idx);
    menu_state_char = text6(menu_state_text(st), idx);
  endfunction

  function automatic logic [87:0] menu_slot_name(input logic [8*88-1:0] names,
                                                  input logic [2:0] slot);
    menu_slot_name = names[slot*88 +: 88];
  endfunction

  // One 8-bit decimal quotient, exact for 0..255 with a constant multiply.
  // This replaces the /10 and %10 operators the formatter used to expand.
  function automatic logic [7:0] div10_8(input logic [7:0] v);
    div10_8 = (v * 8'd205) >> 11;
  endfunction

  // Three BCD digits of a 0..255 value, computed once per call site.
  function automatic logic [11:0] bcd3(input logic [7:0] v);
    automatic logic [7:0] q10;
    begin
      q10 = div10_8(v);
      bcd3[3:0]  = (v >= 8'd200) ? 4'd2 : (v >= 8'd100) ? 4'd1 : 4'd0;
      bcd3[7:4]  = (q10 >= 8'd20) ? (q10 - 8'd20) :
                   (q10 >= 8'd10) ? (q10 - 8'd10) : q10;
      bcd3[11:8] = v - (q10 << 3) - (q10 << 1);
    end
  endfunction

  // Three-digit decimal field with leading spaces (0..255).
  function automatic logic [7:0] dec_at3(input logic [7:0] v,
                                         input int start,
                                         input logic [6:0] col);
    automatic int idx;
    automatic logic [11:0] d;
    begin
      idx = int'(col) - start;
      d = bcd3(v);
      if (idx == 0)
        dec_at3 = (v >= 8'd100) ? (8'h30 + {4'd0, d[3:0]}) : SPACE;
      else if (idx == 1)
        dec_at3 = (v >= 8'd10) ? (8'h30 + {4'd0, d[7:4]}) : SPACE;
      else if (idx == 2)
        dec_at3 = 8'h30 + {4'd0, d[11:8]};
      else
        dec_at3 = SPACE;
    end
  endfunction

  // Two-digit decimal field with a leading space (0..99).
  function automatic logic [7:0] dec_at2(input logic [7:0] v,
                                         input int start,
                                         input logic [6:0] col);
    automatic int idx;
    automatic logic [7:0] q10;
    begin
      idx = int'(col) - start;
      q10 = div10_8(v);
      if (idx == 0)
        dec_at2 = (v >= 8'd10) ? (8'h30 + q10) : SPACE;
      else if (idx == 1)
        dec_at2 = 8'h30 + (v - (q10 << 3) - (q10 << 1));
      else
        dec_at2 = SPACE;
    end
  endfunction

  // Render a raw 11-byte 8.3 FAT name as "NAME.EXT", trimming the unused
  // spaces of the 8-character base.  col is relative to the name field.
  function automatic logic [7:0] fat_name_char(input logic [87:0] nm,
                                                input logic [6:0] col);
    automatic int last;
    begin
      last = 0;
      if (nm[7:0]   != SPACE) last = 0;
      if (nm[15:8]  != SPACE) last = 1;
      if (nm[23:16] != SPACE) last = 2;
      if (nm[31:24] != SPACE) last = 3;
      if (nm[39:32] != SPACE) last = 4;
      if (nm[47:40] != SPACE) last = 5;
      if (nm[55:48] != SPACE) last = 6;
      if (nm[63:56] != SPACE) last = 7;

      if (col <= last)
        fat_name_char = nm[col*8 +: 8];
      else if (col == (last + 1))
        fat_name_char = ".";
      else if (col == (last + 2))
        fat_name_char = nm[71:64];   // ext[0]
      else if (col == (last + 3))
        fat_name_char = nm[79:72];   // ext[1]
      else if (col == (last + 4))
        fat_name_char = nm[87:80];   // ext[2]
      else
        fat_name_char = SPACE;
    end
  endfunction

  // The row port is six bits (5:0), matching the renderer's ROW_W for the
  // 128x48 geometry.  Do not narrow it to 4:0: text rows 32..45 would
  // truncate to 0..13 and repeat the top of the menu in the lower half.
  function automatic logic [7:0] menu_char(input logic [5:0] row,
                                            input logic [6:0] col);
    automatic logic [7:0] c;
    automatic logic [2:0] off;
    automatic logic [7:0] slot;
    automatic logic [7:0] page_no, total_pages;
    automatic logic [87:0] nm;
    begin
      c = SPACE;
      off = 3'd0;
      slot = 8'd0;
      page_no = (menu_page_i >> 3) + 8'd1;
      total_pages = (menu_job_count_i == 8'd0) ? 8'd1
                    : (((menu_job_count_i - 8'd1) >> 3) + 8'd1);
      nm = 88'd0;
      // WIDE128 has 48 text rows; rows 23..45 must stay blank.  Use explicit
      // six-bit literals and a guard so no case-width/synthesis quirk can
      // re-render the menu list below the footer.
      if (row <= 6'd22) begin
        case (row)
        6'd0: c = text_at(TXT_TITLE, 28, col);
        6'd2, 6'd3, 6'd4, 6'd5, 6'd6, 6'd7, 6'd8, 6'd9: begin
          off  = row - 6'd2;
          slot = menu_page_i + 8'(off);
          if (slot < menu_job_count_i) begin
            nm = menu_slot_name(menu_names_i, off);
            if (col == 7'd0)
              c = (slot == menu_selected_i) ? ">" : SPACE;
            else if ((col >= 7'd2) && (col <= 7'd14))
              c = fat_name_char(nm, col - 7'd2);
          end
        end
        6'd11: begin
          if (col == 7'd0) c = "S";
          else if (col == 7'd1) c = "T";
          else if (col == 7'd2) c = "A";
          else if (col == 7'd3) c = "T";
          else if (col == 7'd4) c = "E";
          else if ((col >= 7'd6) && (col <= 7'd11))
            c = menu_state_char(menu_state_i, col - 7'd6);
          else if (col == 7'd13) c = "F";
          else if (col == 7'd14) c = "I";
          else if (col == 7'd15) c = "L";
          else if (col == 7'd16) c = "E";
          else if (col == 7'd17) c = "S";
          else if (col >= 7'd19 && col <= 7'd21)
            c = dec_at3(menu_job_count_i, 19, col);
          else if (col == 7'd23) c = "S";
          else if (col == 7'd24) c = "E";
          else if (col == 7'd25) c = "L";
          else if (col >= 7'd27 && col <= 7'd29)
            c = (menu_job_count_i == 8'd0) ? SPACE
                : dec_at3(menu_selected_i + 8'd1, 27, col);
          else if (col == 7'd32) c = "P";
          else if (col == 7'd33) c = "A";
          else if (col == 7'd34) c = "G";
          else if (col == 7'd35) c = "E";
          else if (col >= 7'd37 && col <= 7'd38)
            c = dec_at2(page_no, 37, col);
          else if (col == 7'd39) c = "/";
          else if (col >= 7'd40 && col <= 7'd41)
            c = dec_at2(total_pages, 40, col);
        end
        6'd20: c = text_at(TXT_FOOTER, 68, col);
        6'd21: c = text_at(TXT_KEYS, 40, col);
        6'd22: begin
          if (col == 7'd0) c = "S";
          else if (col == 7'd1) c = "D";
          else if (col == 7'd3) c = sd_ok_i ? "O" : "N";
          else if (col == 7'd4) c = sd_ok_i ? "K" : "O";
          else if (col == 7'd6) c = "F";
          else if (col == 7'd7) c = "A";
          else if (col == 7'd8) c = "T";
          else if (col == 7'd10) c = fat_ok_i ? "O" : "N";
          else if (col == 7'd11) c = fat_ok_i ? "K" : "O";
          else if (col == 7'd14) c = "P";
          else if (col == 7'd15) c = "A";
          else if (col == 7'd16) c = "G";
          else if (col == 7'd17) c = "E";
          else if (col == 7'd19) c = "3";
          else if (col == 7'd21) c = "M";
          else if (col == 7'd22) c = "E";
          else if (col == 7'd23) c = "N";
          else if (col == 7'd24) c = "U";
        end
        default: c = SPACE;
        endcase
      end
      menu_char = c;
    end
  endfunction
