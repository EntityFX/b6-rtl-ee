  function automatic logic [7:0] status_oct_field(input logic which,
                                                   input int start,
                                                   input logic [6:0] col);
    automatic int off, loc, lead, n;
    automatic logic [2:0] d;
    begin
      off = int'(col) - start;
      status_oct_field = SPACE;
      if (off >= 0) begin
        lead = STATUS_OCT_DIGITS % 3;
        if (lead == 0)
          lead = 3;
        if (off < lead) begin
          d = which ? cycles_digits_q[off] : retired_digits_q[off];
          status_oct_field = 8'h30 + {5'd0, d};
        end else begin
          loc = off - lead;
          if ((loc % 4) != 0) begin
            n = lead + (loc / 4) * 3 + (loc % 4) - 1;
            if (n < STATUS_OCT_DIGITS) begin
              d = which ? cycles_digits_q[n] : retired_digits_q[n];
              status_oct_field = 8'h30 + {5'd0, d};
            end
          end
        end
      end
    end
  endfunction

  function automatic logic [7:0] status_char(input logic [ROW_W-1:0] row,
                                             input logic [COL_W-1:0] col);
    automatic logic [7:0] c;
    automatic logic [7:0] core_0, core_1, core_2, core_3;
    automatic logic [7:0] st_0, st_1, st_2, st_3;
    automatic logic [7:0] pn_0, pn_1, pn_2, pn_3;
    c = SPACE;

    core_0 = core_mode_i ? "P" : "G";
    core_1 = core_mode_i ? "I" : "O";
    core_2 = core_mode_i ? "P" : "L";
    core_3 = core_mode_i ? "E" : "D";

    if (trap_i) begin
      st_0 = "T"; st_1 = "R"; st_2 = "A"; st_3 = "P";
    end else if (halt_i) begin
      st_0 = "H"; st_1 = "A"; st_2 = "L"; st_3 = "T";
    end else begin
      st_0 = "R"; st_1 = "U"; st_2 = "N"; st_3 = " ";
    end

    case (page_sel_i)
      2'd0: begin pn_0 = "A"; pn_1 = "C"; pn_2 = "P"; pn_3 = "U"; end
      2'd1: begin pn_0 = "T"; pn_1 = "E"; pn_2 = "R"; pn_3 = "M"; end
      2'd2: begin pn_0 = "D"; pn_1 = "B"; pn_2 = "G"; pn_3 = " "; end
      default: begin pn_0 = "M"; pn_1 = "E"; pn_2 = "N"; pn_3 = "U"; end
    endcase

    if (row == 5'd0) begin
      // BESM-6  UP HH:MM:SS  RET <22 octal>  CPI(h) <4 hex>
      case (col)
        7'd0:  c = "B";
        7'd1:  c = "E";
        7'd2:  c = "S";
        7'd3:  c = "M";
        7'd4:  c = "-";
        7'd5:  c = "6";
        7'd7:  c = "U";
        7'd8:  c = "P";
        7'd10: c = 8'h30 + {4'd0, up_h10};
        7'd11: c = 8'h30 + {4'd0, up_h1};
        7'd12: c = ":";
        7'd13: c = 8'h30 + {4'd0, up_m10};
        7'd14: c = 8'h30 + {4'd0, up_m1};
        7'd15: c = ":";
        7'd16: c = 8'h30 + {4'd0, up_s10};
        7'd17: c = 8'h30 + {4'd0, up_s1};
        7'd19: c = "R";
        7'd20: c = "E";
        7'd21: c = "T";
        7'd53: c = "C";
        7'd54: c = "P";
        7'd55: c = "I";
        7'd56: c = "(";
        7'd57: c = "h";
        7'd58: c = ")";
        default: begin
          if (col >= 7'd23 && col <= 7'd51)
            c = status_oct_field(1'b0, 23, col);
          else if (col >= 7'd60 && col <= 7'd63)
            c = hex_at({48'd0, cpi_value}, 60, 4, col);
        end
      endcase
    end else if (row == 5'd1) begin
      // CORE PIPE  SD OK  FAT OK  RUN   PAGE 0 ACPU  CYC <22 octal>
      case (col)
        7'd0: c = "C";
        7'd1: c = "O";
        7'd2: c = "R";
        7'd3: c = "E";
        7'd5: c = core_0;
        7'd6: c = core_1;
        7'd7: c = core_2;
        7'd8: c = core_3;
        7'd10: c = "S";
        7'd11: c = "D";
        7'd13: c = sd_ok_i ? "O" : "N";
        7'd14: c = sd_ok_i ? "K" : "O";
        7'd16: c = "F";
        7'd17: c = "A";
        7'd18: c = "T";
        7'd20: c = fat_ok_i ? "O" : "N";
        7'd21: c = fat_ok_i ? "K" : "O";
        7'd23: c = st_0;
        7'd24: c = st_1;
        7'd25: c = st_2;
        7'd26: c = st_3;
        7'd28: c = "P";
        7'd29: c = "A";
        7'd30: c = "G";
        7'd31: c = "E";
        7'd33: c = 8'h30 + {6'd0, page_sel_i};
        7'd35: c = pn_0;
        7'd36: c = pn_1;
        7'd37: c = pn_2;
        7'd38: c = pn_3;
        7'd40: c = "C";
        7'd41: c = "Y";
        7'd42: c = "C";
        default: begin
          if (col >= 7'd44 && col <= 7'd72)
            c = status_oct_field(1'b1, 44, col);
          else
            c = SPACE;
        end
      endcase
    end

    status_char = c;
  endfunction
