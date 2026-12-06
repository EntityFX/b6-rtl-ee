  // -------------------------------------------------------------------------
  // Wrapper FSM.
  // -------------------------------------------------------------------------
  assign busy_o        = (state_q != W_IDLE);
  assign done_o        = (state_q == W_DONE);
  // E75 intercept arm is requested in the same cycle the *75 store completes.
  // C# HostedSystemService.E75: addr = M16 & 0x7FFF; store if addr > 0; if
  // addr == 16 (020 oct) set Cpu.InterceptCount = 1.  This is a request only:
  // the CPU owns the count and the overflow/div-zero redirect.
  assign intercept_set_o = (state_q == W_MEMREQ) && (op_q == C_S75) &&
                           mem_ready_i && ((ea_q & 15'h7FFF) == 15'd16);
  assign a_o           = d_a_q;
  assign a_we_o        = d_a_we_q;
  assign r_o           = d_r_q;
  assign r_we_o        = d_r_we_q;
  assign halt_o        = d_halt_q;
  assign trap_o        = d_trap_q;
  assign unsupported_o = d_unsup_q;

  // Pure combinational table lookups for the latched system subcommand.
  logic [49:0] s63_val, s65_val;
  assign s63_val = sys63(ea_q & 15'h7FFF);
  assign s65_val = sys65(ea_q & 15'h7FFF);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q   <= W_IDLE;
      sel_q     <= SEL_NONE;
      op_q      <= 7'd0;
      ea_q      <= 15'd0;
      m14_q     <= 15'd0;
      a_q       <= 48'd0;
      r_q       <= 6'd0;
      mmio_addr_q <= 24'd0;
      d_a_q     <= 48'd0;
      d_a_we_q  <= 1'b0;
      d_r_q     <= 6'd0;
      d_r_we_q  <= 1'b0;
      d_halt_q  <= 1'b0;
      d_trap_q  <= 1'b0;
      d_unsup_q <= 1'b0;
      d_arm_valid_q <= 1'b0;
      d_arm_xfer_q  <= 15'd0;
      d_arm_print_q <= 1'b0;
      d_arm_mode_q  <= 2'd0;
      d_arm_watch_q <= 15'd0;
      d_arm_cont_q  <= 15'd0;
      d_vec_valid_q <= 1'b0;
      d_vec_addr_q  <= 9'd0;
      d_service_q   <= 1'b0;
    end else if (clear_i) begin
      state_q   <= W_IDLE;
      sel_q     <= SEL_NONE;
      mmio_addr_q <= 24'd0;
      d_a_we_q  <= 1'b0;
      d_r_we_q  <= 1'b0;
      d_halt_q  <= 1'b0;
      d_trap_q  <= 1'b0;
      d_unsup_q <= 1'b0;
      d_arm_valid_q <= 1'b0;
      d_arm_xfer_q  <= 15'd0;
      d_arm_print_q <= 1'b0;
      d_arm_mode_q  <= 2'd0;
      d_arm_watch_q <= 15'd0;
      d_arm_cont_q  <= 15'd0;
      d_vec_valid_q <= 1'b0;
      d_vec_addr_q  <= 9'd0;
      d_service_q   <= 1'b0;
    end else begin
      case (state_q)
        W_IDLE: begin
          if (req_i) begin
            op_q  <= opcode_i;
            ea_q  <= ea_i;
            m14_q <= m14_i;
            a_q   <= a_i;
            r_q   <= r_i;
            d_a_q     <= 48'd0;
            d_a_we_q  <= 1'b0;
            d_r_q     <= 6'd0;
            d_r_we_q  <= 1'b0;
            d_halt_q  <= 1'b0;
            d_trap_q  <= 1'b0;
            d_unsup_q <= 1'b0;
            d_arm_valid_q <= 1'b0;
            d_arm_xfer_q  <= 15'd0;
            d_arm_print_q <= 1'b0;
            d_arm_mode_q  <= 2'd0;
            d_arm_watch_q <= 15'd0;
            d_arm_cont_q  <= 15'd0;
            d_vec_valid_q <= 1'b0;
            d_vec_addr_q  <= 9'd0;
            d_service_q   <= 1'b0;
            sel_q         <= SEL_NONE;

            // The supervisor boundary decides the route before any service
            // state is entered: guest vector, external service, or trap.
            if (disp_service) begin
              sel_q        <= select_for(opcode_i);
              d_service_q  <= 1'b1;
              if ((opcode_i >= C_S50 && opcode_i <= C_S56) ||
                  opcode_i == C_S57 || opcode_i == C_S64 ||
                  opcode_i == C_S70 || opcode_i == C_S71) begin
                state_q <= W_START;
              end else if (opcode_i == C_S67) begin
                state_q <= W_MEMREQ;
              end else if (opcode_i == C_S75 &&
                           (ea_i & 15'h7FFF) != 15'd0) begin
                state_q <= W_MEMREQ;
              end else if (opcode_i == C_S77) begin
                // Guest/supervisor MMIO service window (24-bit address is
                // latched by an earlier *77 MMIO_SET_ADDR call).
                state_q <= W_MMIO;
              end else begin
                state_q <= W_SYS;
              end
            end else if (disp_vector_valid) begin
              // Native profile, *20/*21, or a supervisor-boundary opcode:
              // enter the guest handler.  No hosted service is started.
              d_vec_valid_q <= 1'b1;
              d_vec_addr_q  <= disp_vector;
              state_q       <= W_DONE;
            end else begin
              // Hosted absent-service bit or an unknown opcode.  This is an
              // explicit trap, never a silent successful done or fallback.
              d_trap_q  <= 1'b1;
              d_unsup_q <= (opcode_i > C_S77);
              state_q   <= W_DONE;
            end
          end
        end

        W_START: begin
          state_q <= W_WAIT;
        end

        W_WAIT: begin
          if (svc_term) begin
            if (svc_trap_t || svc_unsup_t) begin
              d_a_q     <= 48'd0;
              d_a_we_q  <= 1'b0;
              d_r_q     <= 6'd0;
              d_r_we_q  <= 1'b0;
            end else begin
              d_a_q     <= svc_a;
              d_a_we_q  <= svc_a_we;
              // Hosted *57/*64/*70/*71 are logical-mode services; C# leaves
              // R_LOG in R while preserving NormDisable/RoundDisable/OvfDisable.
              // Keep math/system results as returned by their owner.
              if (op_q == C_S57 || op_q == C_S64 ||
                  op_q == C_S70 || op_q == C_S71) begin
                d_r_q    <= (r_q & 6'b100011) | 6'b000100;
                d_r_we_q <= 1'b1;
              end else begin
                d_r_q    <= svc_r;
                d_r_we_q <= svc_r_we;
              end
            end
            d_halt_q  <= svc_halt_t;
            d_trap_q  <= svc_trap_t | svc_unsup_t;
            d_unsup_q <= svc_unsup_t;
            state_q   <= W_DONE;
          end
        end

        W_SYS: begin
          // Default: successful no-op service completion.
          d_a_q     <= 48'd0;
          d_a_we_q  <= 1'b0;
          d_r_q     <= 6'd0;
          d_r_we_q  <= 1'b0;
          d_halt_q  <= 1'b0;
          d_trap_q  <= 1'b0;
          d_unsup_q <= 1'b0;

          case (op_q)
            C_S61: begin
              // C# HostedTerminalService.E61: non-077777 forms reset A.
              if ((ea_q & 15'h7FFF) == 15'h7FFF) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;  // plotter output is not ported
              end else begin
                d_a_q    <= 48'd0;
                d_a_we_q <= 1'b1;
              end
            end
            C_S63: begin
              if (s63_val[49:48] == 2'd1) begin
                d_a_q    <= s63_val[47:0];
                d_a_we_q <= 1'b1;
              end else if (s63_val[49:48] != 2'd2) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S65: begin
              if (s65_val[49:48] == 2'd1) begin
                d_a_q    <= s65_val[47:0];
                d_a_we_q <= 1'b1;
              end else if (s65_val[49:48] != 2'd2) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S72: begin
              // C# HostedSystemService.E72: subcommand 4 and >= 8 are no-ops.
              if (!((ea_q & 15'h7FFF) == 15'd4 ||
                    (ea_q & 15'h7FFF) >= 15'd8)) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S73: begin
              // C# ExtracodeHandler.E73: ITM/ASS no-op.
            end
            C_S76: begin
              // C# HostedSystemService.E76: 0, 1 and >= 10 are no-ops.
              if (!((ea_q & 15'h7FFF) == 15'd0 ||
                    (ea_q & 15'h7FFF) == 15'd1 ||
                    (ea_q & 15'h7FFF) >= 15'd10)) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S75: begin
              // EA == 0: C# stores nothing when M14 is zero.  EA == 16 is the
              // arithmetic-intercept arm; the store itself already completed
              // in W_MEMREQ and intercept_set_o was raised there.  Every E75
              // form still ends with SetLogical(R).
              d_r_q    <= (r_q & 6'b100011) | 6'b000100;
              d_r_we_q <= 1'b1;
            end
            C_S60, C_S62, C_S66: begin
              // Reserved extracodes: explicit trap, never a silent success.
              d_trap_q <= 1'b1;
            end
            C_S74: begin
              d_halt_q <= 1'b1;
            end
            C_S67: begin
              // Unreachable (routes through W_MEMREQ); defensive trap.
              d_trap_q  <= 1'b1;
              d_unsup_q <= 1'b1;
            end
            default: begin
              // Includes *20/*21, which are CPU-owned vector boundaries, and
              // any unknown/reserved code.  Refuse explicitly.
              d_trap_q  <= 1'b1;
              d_unsup_q <= 1'b1;
            end
          endcase
          state_q <= W_DONE;
        end

        W_MEMREQ: begin
          if (mem_ready_i) begin
            d_halt_q  <= 1'b0;
            d_trap_q  <= 1'b0;
            d_unsup_q <= 1'b0;
            // *67/*75 both finish with C# SetLogical(R); A is not published
            // (E67 leaves A unchanged and *75 only stores it).
            d_a_q     <= 48'd0;
            d_a_we_q  <= 1'b0;
            d_r_q     <= (r_q & 6'b100011) | 6'b000100;
            d_r_we_q  <= 1'b1;
            d_arm_valid_q <= 1'b0;
            if (op_q == C_S67) begin
              // C# HostedSystemService.E67 word:
              //   [38:24]=xfer, [23]=printInfo, [21:20]=mode, [14:0]=watch.
              // The raw xfer is exported; besm6_core applies the
              // PreviousDebugAbort/cont fallback and arms the watchpoint.
              d_arm_xfer_q  <= mem_rdata_i[38:24];
              d_arm_print_q <= mem_rdata_i[23];
              d_arm_mode_q  <= mem_rdata_i[21:20];
              d_arm_watch_q <= mem_rdata_i[14:0];
              d_arm_cont_q  <= dbg_h_i ? (dbg_k_i + 15'd1) : dbg_k_i;
              if (mem_rdata_i[21:20] == 2'd3) begin
                // C# ProcessorDebugWatch rejects mode 3.
                d_trap_q <= 1'b1;
              end else begin
                d_arm_valid_q <= 1'b1;
              end
            end
            state_q  <= W_DONE;
          end
        end

        W_MMIO: begin
          // *77 subcommand dispatch.  Set-address completes locally; write and
          // read hold the bridge request until mmio_ready_i.  A bridge error
          // (unmapped address or bad width) is an explicit trap.
          d_a_q     <= 48'd0;
          d_a_we_q  <= 1'b0;
          d_halt_q  <= 1'b0;
          d_trap_q  <= 1'b0;
          d_unsup_q <= 1'b0;
          d_r_q     <= (r_q & 6'b100011) | 6'b000100;
          d_r_we_q  <= 1'b1;
          case (ea_q[3:0])
            MMIO_SET_ADDR: begin
              mmio_addr_q <= a_q[23:0];
              state_q     <= W_DONE;
            end
            MMIO_WRITE, MMIO_READ: begin
              if (mmio_ready_i) begin
                if (mmio_error_i) begin
                  // Unmapped MMIO or bridge width error: terminal trap.
                  d_trap_q  <= 1'b1;
                  d_a_we_q  <= 1'b0;
                  d_r_we_q  <= 1'b0;
                end else if (ea_q[3:0] == MMIO_READ) begin
                  d_a_q    <= mmio_rdata_i;
                  d_a_we_q <= 1'b1;
                end
                state_q <= W_DONE;
              end
            end
            default: begin
              // Reserved *77 subcommand: explicit unsupported trap.
              d_trap_q  <= 1'b1;
              d_unsup_q <= 1'b1;
              d_r_we_q  <= 1'b0;
              state_q   <= W_DONE;
            end
          endcase
        end

        W_DONE: begin
          // The CPU-side owner latches the arm fields in this cycle.
          d_arm_valid_q <= 1'b0;
          if (!req_i) begin
            state_q   <= W_IDLE;
            sel_q     <= SEL_NONE;
            d_a_we_q  <= 1'b0;
            d_r_we_q  <= 1'b0;
            d_halt_q  <= 1'b0;
            d_trap_q  <= 1'b0;
            d_unsup_q <= 1'b0;
            d_vec_valid_q <= 1'b0;
            d_vec_addr_q  <= 9'd0;
            d_service_q   <= 1'b0;
          end
        end

        default: state_q <= W_IDLE;
      endcase
    end
  end

