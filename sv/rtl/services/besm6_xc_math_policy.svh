  // -------------------------------------------------------------------------
  // E50..E56 sub-op hardware policy.
  //
  // The supervisor answers "native vector / external service / trap" from the
  // profile and the service-present bitmap.  A faithful native machine wants
  // a finer rule: only the sub-op classes built into besm6_math stay in
  // hardware; every other sub-op is a control transfer to the guest handler
  // 0500+opcode.  This block sits between the supervisor and the FSM and
  // rewrites the route for E50..E56 only.  It never affects hosted service
  // behavior when the mask is all ones (the default).
  //
  // No policy logic is elaborated when math is disabled (the all-off native
  // build), so the area lower bound is unchanged.
  // -------------------------------------------------------------------------
  logic [5:0] math_hw_mask_q;
  int         math_cat;
  logic       math_is_op;
  logic       math_hw_enabled;
  logic       math_force;
  logic       math_block;
  logic [8:0] math_vec;

  function automatic int math_category(input logic [6:0] op,
                                       input logic [14:0] ea);
    if (op == 7'd40) begin  // E50
      case (ea)
        15'd0:                       math_category = besm6_pkg::MATH_HW_SQRT;
        15'd1, 15'd2, 15'd3, 15'd4:  math_category = besm6_pkg::MATH_HW_TRIG;
        15'd5, 15'd6:                math_category = besm6_pkg::MATH_HW_LOGEXP;
        15'd7:                       math_category = besm6_pkg::MATH_HW_VALOPS;
        15'd12, 15'd15,
        15'd54, 15'd137:             math_category = besm6_pkg::MATH_HW_FORMAT;
        15'd55, 15'd28735, 15'd28808,
        15'd28800, 15'd28812:        math_category = besm6_pkg::MATH_HW_RTC;
        default:                     math_category =
            besm6_pkg::math_e50_noop(ea) ? besm6_pkg::MATH_HW_RTC
                                         : besm6_pkg::MATH_HW_FORMAT;
      endcase
    end else if (op == 7'd41) begin  // E51: sin (EA 0) / cos (EA 1)
      math_category = (ea == 15'd0 || ea == 15'd1)
                      ? besm6_pkg::MATH_HW_TRIG : besm6_pkg::MATH_HW_FORMAT;
    end else if (op == 7'd42 || op == 7'd43 || op == 7'd44) begin  // E52..E54
      math_category = (ea == 15'd0)
                      ? besm6_pkg::MATH_HW_TRIG : besm6_pkg::MATH_HW_FORMAT;
    end else if (op == 7'd45 || op == 7'd46) begin  // E55/E56 log/exp
      math_category = (ea == 15'd0)
                      ? besm6_pkg::MATH_HW_LOGEXP : besm6_pkg::MATH_HW_FORMAT;
    end else begin
      math_category = besm6_pkg::MATH_HW_FORMAT;
    end
  endfunction

  generate
    if (MATH_ENABLED) begin : g_math_policy
      always_ff @(posedge clk or posedge rst) begin
        if (rst)
          math_hw_mask_q <= MATH_HW_MASK;
        else if (!clear_i && math_hw_mask_we_i)
          // Runtime software cannot enable an engine that was gated out.
          math_hw_mask_q <= math_hw_mask_i & MATH_HW_MASK;
      end

      assign math_is_op      = (opcode_i >= 7'd40) && (opcode_i <= 7'd46);
      assign math_cat        = math_category(opcode_i, ea_i);
      assign math_hw_enabled = math_hw_mask_q[math_cat];
      // A compiled-in sub-op selects the external math service in either
      // profile, but only if its service-present bit is set (keeps the hosted
      // absent-service trap).  A disabled sub-op is a guest vector.
      assign math_force = math_is_op && math_hw_enabled &&
                          service_present_i[opcode_i[5:0]];
      assign math_block = math_is_op && !math_hw_enabled;
      assign math_vec   = besm6_pkg::EX_VECTOR_BASE + {2'b00, opcode_i};

      assign disp_service      = (disp_service_raw | math_force) & ~math_block;
      assign disp_vector_valid = (disp_vector_valid_raw & ~math_force) |
                                 math_block;
      assign disp_vector       = math_block ? math_vec : disp_vector_raw;
      assign math_hw_mask_o    = math_hw_mask_q;
    end else begin : g_math_policy_off
      assign math_hw_mask_q    = 6'd0;
      assign math_is_op        = 1'b0;
      assign math_cat          = 0;
      assign math_hw_enabled   = 1'b0;
      assign math_force        = 1'b0;
      assign math_block        = 1'b0;
      assign math_vec          = 9'd0;
      assign disp_service      = disp_service_raw;
      assign disp_vector_valid = disp_vector_valid_raw;
      assign disp_vector       = disp_vector_raw;
      assign math_hw_mask_o    = 6'd0;
    end
  endgenerate
