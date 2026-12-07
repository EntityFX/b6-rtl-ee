  // -------------------------------------------------------------------------
  // *63 / *65 subcommand tables (hardware/chips/block_io.py _system_extracode).
  // Encoding: [49:48] = 0 invalid, 1 changed (write value), 2 unchanged.
  // -------------------------------------------------------------------------
  `include "services/besm6_xc_sys_functions.svh"

  function automatic logic [49:0] sys65(input logic [14:0] sub);
    if (sub >= 15'd448 && sub < 15'd496) begin
      // 1 << (495 - sub), range 0..47 (fits the 48-bit A register).
      sys65 = {2'd1, 48'd1 << (495 - sub)};
    end else if (sub >= 15'd3072 && sub < 15'd3200) begin
      // Full C# CosyCodec.AllToIso table (128 entries); see alltoiso above.
      sys65 = {2'd1, alltoiso(sub[6:0])};
    end else if (sub >= 15'd1 && sub <= 15'd7) begin
      // 1..7: present but clear A (same changed-zero result).
      sys65 = {2'd1, 48'h000000000000};
    end else if (sub >= 15'd4608 && sub < 15'd4624) begin
      // 4608..4623: present but clear A.
      sys65 = {2'd1, 48'h000000000000};
    end else begin
      case (sub)
        15'd322:  sys65 = {2'd1, 48'h000000000400};  // 1024
        15'd342:  sys65 = {2'd1, 48'h000000000C00};  // 3072
        15'd368:  sys65 = {2'd1, 48'h000000000A00};  // 2560
        15'd372:  sys65 = {2'd1, 48'h000000000200};  // 512
        15'd381:  sys65 = {2'd1, 48'h000000001200};  // 4608
        15'd382:  sys65 = {2'd1, 48'h000000000E00};  // 3584
        15'd496:  sys65 = {2'd1, 48'h000800000600};
        15'd497:  sys65 = {2'd1, 48'h000000000800};  // 2048
        15'd498:  sys65 = {2'd1, 48'h000000001000};  // 4096
        15'd500:  sys65 = {2'd1, 48'h82828F5C28F6};
        15'd502:  sys65 = {2'd1, 48'h4F4320645962};
        15'd514:  sys65 = {2'd1, 48'h000000039003};  // 233475
        15'd1024: sys65 = {2'd1, 48'h000000000000};
        15'd1536: sys65 = {2'd1, 48'h000000000000};
        15'd1537: sys65 = {2'd1, 48'h000000000000};
        15'd1541: sys65 = {2'd1, 48'h000000000000};
        15'd2048: sys65 = {2'd1, 48'h000000000000};
        15'd2561: sys65 = {2'd1, 48'h000000000000};
        default:  sys65 = 50'd0;
      endcase
    end
  endfunction

  function automatic logic [2:0] select_for(input logic [6:0] op);
    if (op >= C_S50 && op <= C_S56)      select_for = SEL_MATH;
    else if (op == C_S64)                select_for = SEL_PRINT;
    else if (op == C_S57 || op == C_S70 ||
             op == C_S71)                select_for = SEL_MEDIA;
    else                                 select_for = SEL_SYS;
  endfunction

