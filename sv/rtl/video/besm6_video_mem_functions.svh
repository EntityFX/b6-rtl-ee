  // True when `col` falls inside the repeated word-field columns.
  function automatic logic mem_word_col(input logic [COL_W-1:0] col);
    mem_word_col = (col >= COL_W'(MEM_WORD0)) &&
                   (col < COL_W'(MEM_WORD0 + MEM_WPR * MEM_WORD_STRIDE));
  endfunction

  // Index of the word field that starts at or before `col`.  This replaces the
  // per-column compare-and-select loop with one small selector.
  function automatic logic [2:0] mem_word_sel(input logic [COL_W-1:0] col);
    automatic int k, sel;
    sel = 0;
    for (k = 0; k < MEM_WPR; k = k + 1)
      if (int'(col) >= (MEM_WORD0 + k * MEM_WORD_STRIDE))
        sel = k;
    mem_word_sel = 3'(sel);
  endfunction

  function automatic logic [7:0] mem_char(input logic [ROW_W-1:0] row,
                                           input logic [COL_W-1:0] col,
                                           input logic [47:0] word,
                                           input logic [16:0] base,
                                           input logic valid);
    automatic logic [7:0] c;
    automatic logic [16:0] row_addr;
    automatic int k;
    c = SPACE;
    row_addr = base + 17'((row - ROW_W'(TEXT_TOP)) * MEM_WPR);

    if (row == 5'd0) begin
      // BESM-6 MEMORY DUMP  BASE <5/6>  PC <5>  EA <5>
      case (col)
        7'd0: c = "B"; 7'd1: c = "E"; 7'd2: c = "S"; 7'd3: c = "M";
        7'd4: c = "-"; 7'd5: c = "6";
        7'd7: c = "M"; 7'd8: c = "E"; 7'd9: c = "M"; 7'd10: c = "O";
        7'd11: c = "R"; 7'd12: c = "Y"; 7'd14: c = "D"; 7'd15: c = "U";
        7'd16: c = "M"; 7'd17: c = "P";
        7'd20: c = "B"; 7'd21: c = "A"; 7'd22: c = "S"; 7'd23: c = "E";
        7'd34: c = "P"; 7'd35: c = "C";
        7'd45: c = "E"; 7'd46: c = "A";
        default: begin
          if (col >= 7'd25 && col < 7'(25 + MEM_ADDR_DIGITS))
            c = oct_addr_char(base, MEM_ADDR_DIGITS, 25, col);
          else if (col >= 7'd37 && col <= 7'd42)
            c = oct_field_char({49'd0, dbg_pc}, 5, 37, col);
          else if (col >= 7'd48 && col <= 7'd53)
            c = oct_field_char({49'd0, dbg_ea}, 5, 48, col);
        end
      endcase
    end else if (row == 5'd1) begin
      // Column header: +k at each of the MEM_WPR word starts.
      case (col)
        7'd0: c = "A"; 7'd1: c = "D"; 7'd2: c = "D"; 7'd3: c = "R";
        default: begin
          if (mem_word_col(col)) begin
            k = int'(mem_word_sel(col));
            if (col == 7'(MEM_WORD0 + k * MEM_WORD_STRIDE))
              c = "+";
            else if (col == 7'(MEM_WORD0 + k * MEM_WORD_STRIDE + 1))
              c = dec_digit(8'(k));
          end
        end
      endcase
    end else if (row >= ROW_W'(TEXT_TOP) && row < ROW_W'(TEXT_TOP + MEM_ROWS)) begin
      if (col < 7'(MEM_ADDR_DIGITS)) begin
        c = oct_addr_char(row_addr, MEM_ADDR_DIGITS, 0, col);
      end else if (valid && mem_word_col(col)) begin
        k = int'(mem_word_sel(col));
        if (col <= 7'(MEM_WORD0 + k * MEM_WORD_STRIDE + 20))
          c = oct_field_char({16'd0, word}, 16,
                             MEM_WORD0 + k * MEM_WORD_STRIDE, col);
      end
    end else if (row == ROW_W'(MEM_LEGEND_ROW)) begin
      // Key legend below the data rows.
      case (col)
        7'd0: c = "K"; 7'd1: c = "E"; 7'd2: c = "Y"; 7'd3: c = "S";
        7'd5: c = "U"; 7'd6: c = "P"; 7'd7: c = "/"; 7'd8: c = "D";
        7'd9: c = "N"; 7'd10: c = "="; 7'd11: c = "R"; 7'd12: c = "O";
        7'd13: c = "W"; 7'd15: c = "P"; 7'd16: c = "G"; 7'd17: c = "U";
        7'd18: c = "P"; 7'd19: c = "/"; 7'd20: c = "P"; 7'd21: c = "G";
        7'd22: c = "D"; 7'd23: c = "N"; 7'd24: c = "="; 7'd25: c = "P";
        7'd26: c = "A"; 7'd27: c = "G"; 7'd28: c = "E";
        7'd30: c = "P"; 7'd31: c = "="; 7'd32: c = "P"; 7'd33: c = "C";
        7'd35: c = "E"; 7'd36: c = "="; 7'd37: c = "E"; 7'd38: c = "A";
        7'd40: c = "N"; 7'd41: c = "="; 7'd42: c = "M"; 7'd43: c = "R";
        7'd44: c = "E"; 7'd45: c = "G";
        7'd47: c = "R"; 7'd48: c = "="; 7'd49: c = "R"; 7'd50: c = "F";
        7'd51: c = "R"; 7'd52: c = "S"; 7'd53: c = "H";
        default: c = SPACE;
      endcase
    end else if (row == ROW_W'(MEM_LEGEND_ROW + 1)) begin
      if (col >= 7'd0 && col <= 7'd30) begin
        case (col)
          7'd0: c = "M"; 7'd1: c = "0"; 7'd2: c = "="; 7'd3: c = "0";
          7'd5: c = "C"; 7'd6: c = "O"; 7'd7: c = "N"; 7'd8: c = "S";
          7'd9: c = "T"; 7'd11: c = "M"; 7'd12: c = "1"; 7'd13: c = "5";
          7'd15: c = "="; 7'd17: c = "S"; 7'd18: c = "T"; 7'd19: c = "A";
          7'd20: c = "C"; 7'd21: c = "K"; 7'd23: c = "P"; 7'd24: c = "T";
          7'd25: c = "R"; 7'd27: c = "D"; 7'd28: c = "E"; 7'd29: c = "C";
          default: c = SPACE;
        endcase
      end
    end else if (row == ROW_W'(MEM_LEGEND_ROW + 2)) begin
      if (col >= 7'd0 && col <= 7'd31) begin
        case (col)
          7'd0: c = "O"; 7'd1: c = "C"; 7'd2: c = "T"; 7'd3: c = "A";
          7'd4: c = "L"; 7'd6: c = "G"; 7'd7: c = "R"; 7'd8: c = "O";
          7'd9: c = "U"; 7'd10: c = "P"; 7'd11: c = "S"; 7'd13: c = "O";
          7'd14: c = "F"; 7'd16: c = "3"; 7'd18: c = "F"; 7'd19: c = "R";
          7'd20: c = "O"; 7'd21: c = "M"; 7'd23: c = "R"; 7'd24: c = "I";
          7'd25: c = "G"; 7'd26: c = "H"; 7'd27: c = "T";
          default: c = SPACE;
        endcase
      end
    end

    mem_char = c;
  endfunction
