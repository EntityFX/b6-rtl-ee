  function automatic logic is_e50_noop(input logic [14:0] fn);
    case (fn)
      15'd52, 15'd57, 15'd61, 15'd62, 15'd66, 15'd67,
      15'd130, 15'd131, 15'd133, 15'd136, 15'd139,
      15'd28815, 15'd28819, 15'd28830, 15'd29331,
      15'd29824, 15'd29833, 15'd29836, 15'd29838,
      15'd29840, 15'd29841, 15'd29842,
      15'd30848, 15'd31161, 15'd31163, 15'd31872:
        is_e50_noop = 1'b1;
      default:
        is_e50_noop = 1'b0;
    endcase
  endfunction

  function automatic logic is_digit(input logic [7:0] b);
    is_digit = (b >= 8'h30) && (b <= 8'h39);
  endfunction

  function automatic logic is_char(input logic [7:0] b);
    is_char = ((b >= 8'd65) && (b <= 8'd90)) ||
              ((b >= 8'd96) && (b <= 8'd126));
  endfunction

  function automatic logic ident_ok(input logic [7:0] b, input logic star);
    ident_ok = is_char(b) || is_digit(b) ||
               (star && ((b == 8'h2A) || (b == 8'h2F)));
  endfunction

  // M0 is the constant zero; M1..M15 live in m_flat_i (same layout as
  // besm6_arch_regs/besm6_print: (idx-1)*15 +: 15).
  function automatic logic [14:0] m_at(input logic [3:0] idx);
    m_at = (idx == 4'd0) ? 15'd0 : m_flat_i[(idx - 4'd1) * 15 +: 15];
  endfunction
