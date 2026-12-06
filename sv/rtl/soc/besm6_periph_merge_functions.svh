  function automatic logic [47:0] lane_mask(input logic [5:0] be);
    lane_mask = {
      be[5] ? 8'hFF : 8'h00,
      be[4] ? 8'hFF : 8'h00,
      be[3] ? 8'hFF : 8'h00,
      be[2] ? 8'hFF : 8'h00,
      be[1] ? 8'hFF : 8'h00,
      be[0] ? 8'hFF : 8'h00
    };
  endfunction

  function automatic logic [47:0] merge48(
      input logic [47:0] old_v,
      input logic [47:0] new_v,
      input logic [5:0]  be);
    merge48 = {
      be[5] ? new_v[47:40] : old_v[47:40],
      be[4] ? new_v[39:32] : old_v[39:32],
      be[3] ? new_v[31:24] : old_v[31:24],
      be[2] ? new_v[23:16] : old_v[23:16],
      be[1] ? new_v[15:8]  : old_v[15:8],
      be[0] ? new_v[7:0]   : old_v[7:0]
    };
  endfunction

  function automatic logic width_ok(input logic [1:0] size, input logic [5:0] be);
    case (size)
      2'd0: width_ok = (be != 6'd0);                 // word, any lanes
      2'd1: width_ok = (be == 6'b000111) ||          // low 24 bits
                       (be == 6'b111000);            // high 24 bits
      2'd2: width_ok = (be == 6'b000001) ||          // exactly one byte
                       (be == 6'b000010) ||
                       (be == 6'b000100) ||
                       (be == 6'b001000) ||
                       (be == 6'b010000) ||
                       (be == 6'b100000);
      default: width_ok = 1'b0;                      // reserved size
    endcase
  endfunction

  function automatic logic [47:0] fault_entry(
      input logic [3:0]  code,
      input logic [23:0] address,
      input logic [7:0]  seq);
    // [47:44] reserved zero, [43:40] code, [39:16] address,
    // [15:8] reserved zero, [7:0] sequence.
    fault_entry = {4'b0000, code, address, 8'h00, seq};
  endfunction
