  // -------------------------------------------------------------------------
  // Service start pulses and terminal multiplexer.
  // -------------------------------------------------------------------------
  assign math_start  = (state_q == W_START) && (sel_q == SEL_MATH);
  assign print_start = (state_q == W_START) && (sel_q == SEL_PRINT);
  assign print_finish_i   = print_deferred_i ? 1'b0 : 1'b1;
  // A machine-stop flush is requested by the machine boundary.  E71 terminal
  // output also requests the same idle E64Finish before its first byte, so a
  // pending deferred *64 line is emitted first, exactly like C#
  // HostedTerminalService's _finishPrint() call.  The media request is only
  // honoured while that service owns the wrapper.  The finished_o gate stops a
  // second empty E64Finish from starting in the ack cycle, while the media
  // still holds its level request for one more edge.
  assign print_finish_now = (print_deferred_i && print_finish_now_i) ||
                            ((state_q == W_WAIT) && (sel_q == SEL_MEDIA) &&
                             media_print_flush_req && !print_finished_o);
  // E71's mid-run flush is followed by more *64 output, so the print service
  // must keep the C# separator debt.  A machine-stop flush has nothing after
  // it and keeps the historical no-debt behaviour.
  assign print_finish_resume = (state_q == W_WAIT) && (sel_q == SEL_MEDIA) &&
                               media_print_flush_req && !print_finished_o;
  // In deferred mode clear_i must not wipe the line buffer before the stop
  // flush completes.  Hold print's clear until finished_o acknowledges.
  assign print_clear      = print_deferred_i ? (print_stop_q ? clear_i : 1'b0)
                                             : clear_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      print_stop_q <= 1'b0;
    else if (!clear_i)
      print_stop_q <= 1'b0;
    else if (print_finished_o)
      print_stop_q <= 1'b1;
  end
  assign media_start = (state_q == W_START) && (sel_q == SEL_MEDIA);

  logic        svc_term, svc_done_t, svc_trap_t, svc_unsup_t, svc_halt_t;
  logic [47:0] svc_a;
  logic        svc_a_we;
  logic [5:0]  svc_r;
  logic        svc_r_we;

  always_comb begin
    svc_term   = 1'b0;
    svc_done_t = 1'b0;
    svc_trap_t = 1'b0;
    svc_unsup_t= 1'b0;
    svc_halt_t = 1'b0;
    svc_a      = 48'd0;
    svc_a_we   = 1'b0;
    svc_r      = 6'd0;
    svc_r_we   = 1'b0;
    case (sel_q)
      SEL_MATH: begin
        svc_term    = math_done | math_trap | math_unsup;
        svc_done_t  = math_done;
        svc_trap_t  = math_trap;
        svc_unsup_t = math_unsup;
        svc_halt_t  = math_halt;
        svc_a       = math_a;
        svc_a_we    = math_a_we;
        svc_r       = math_r;
        svc_r_we    = math_r_we;
      end
      SEL_PRINT: begin
        svc_term    = print_done | print_trap | print_unsup;
        svc_done_t  = print_done;
        svc_trap_t  = print_trap;
        svc_unsup_t = print_unsup;
        svc_halt_t  = print_halt;
        svc_a       = print_a;
        svc_a_we    = print_a_we;
        svc_r       = print_r;
        svc_r_we    = print_r_we;
      end
      SEL_MEDIA: begin
        svc_term    = media_done | media_trap | media_unsup;
        svc_done_t  = media_done;
        svc_trap_t  = media_trap;
        svc_unsup_t = media_unsup;
        svc_halt_t  = media_halt;
        svc_a       = media_a;
        svc_a_we    = media_a_we;
        svc_r       = media_r;
        svc_r_we    = media_r_we;
      end
      default: begin
        svc_term = 1'b0;
      end
    endcase
  end

