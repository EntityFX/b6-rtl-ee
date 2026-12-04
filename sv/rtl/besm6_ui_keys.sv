// besm6_ui_keys -- three debounced user keys and page selection.
//
// The Tang Mega 60K/138K Dock exposes three user keys.  This block conditions
// them and turns a debounced press into a one-cycle event.  The default board
// wiring is active-low (key pressed pulls the pin to ground); set ACTIVE_LOW=0
// for an active-high carrier.
//
// Page mapping (2-bit video page selector):
//   key_i[0]  next     0 -> 1 -> 2 -> 0   (АЦПУ -> Терминал -> Debug)
//   key_i[1]  previous 0 -> 2 -> 1 -> 0
//   key_i[2]  home     -> 0
//
// reset_key_i is an optional fourth debounced key input (the Dock's reconfig
// button or an external button).  It produces a one-cycle reset_req_o and has
// no effect on page_sel_o.  Tie it to the inactive level when unused; for the
// default ACTIVE_LOW=1 that is 1'b1.
//
// Debounce policy: the synchronized pin must differ from the stable state for
// DEBOUNCE_CYCLES consecutive clk cycles before the new level is accepted.  A
// press event is emitted only on the idle -> pressed transition, so holding a
// key does not repeat.  A short bounce restarts the counter.
//
// No host call, DPI hook or simulation system task is used.
`ifndef BESM6_UI_KEYS_SV
`define BESM6_UI_KEYS_SV

module besm6_ui_keys #(
  // 330_000 cycles is about 10 ms at 33 MHz.
  parameter int DEBOUNCE_CYCLES = 330_000,
  parameter bit ACTIVE_LOW      = 1'b1
) (
  input  logic       clk,
  input  logic       rst,
  // Raw board keys, key_i[2:0].
  input  logic [2:0] key_i,
  // Optional reset key (active level follows ACTIVE_LOW).  Tie inactive.
  input  logic       reset_key_i,

  output logic [1:0] page_sel_o,
  // One-cycle pulse per debounced press of key_i[2:0].
  output logic [2:0] key_pressed_o,
  // One-cycle pulse from the optional reset key.
  output logic       reset_req_o
);

  localparam int CNT_W =
      (DEBOUNCE_CYCLES <= 1) ? 1 : $clog2(DEBOUNCE_CYCLES + 1);
  localparam logic [CNT_W-1:0] DEBOUNCE_LIMIT =
      (DEBOUNCE_CYCLES <= 1) ? 1'b0 : (DEBOUNCE_CYCLES - 1);
  localparam logic PRESS_LEVEL = !ACTIVE_LOW;

  // Four conditioned inputs: reset key is the MSB.
  logic [3:0] raw_keys;
  logic [3:0] key_meta_q;
  logic [3:0] key_sync_q;
  logic [3:0] key_stable_q;
  logic [3:0] press_d;
  logic [CNT_W-1:0] key_cnt_q [0:3];

  assign raw_keys = {reset_key_i, key_i};

  // Combinational press detection.  The event fires on the cycle in which the
  // debounce counter has reached its limit and the new level is "pressed".
  always_comb begin
    press_d = 4'b0000;
    for (int i = 0; i < 4; i++) begin
      if ((key_sync_q[i] != key_stable_q[i]) &&
          (key_cnt_q[i] >= DEBOUNCE_LIMIT) &&
          (key_sync_q[i] == PRESS_LEVEL)) begin
        press_d[i] = 1'b1;
      end
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      key_meta_q   <= {4{ACTIVE_LOW}};
      key_sync_q   <= {4{ACTIVE_LOW}};
      key_stable_q <= {4{ACTIVE_LOW}};
      for (int i = 0; i < 4; i++)
        key_cnt_q[i] <= {CNT_W{1'b0}};
      page_sel_o    <= 2'd0;
      key_pressed_o <= 3'd0;
      reset_req_o   <= 1'b0;
    end else begin
      key_meta_q <= raw_keys;
      key_sync_q <= key_meta_q;

      for (int i = 0; i < 4; i++) begin
        if (key_sync_q[i] != key_stable_q[i]) begin
          if (key_cnt_q[i] >= DEBOUNCE_LIMIT) begin
            key_stable_q[i] <= key_sync_q[i];
            key_cnt_q[i]    <= {CNT_W{1'b0}};
          end else begin
            key_cnt_q[i] <= key_cnt_q[i] +
                            {{(CNT_W-1){1'b0}}, 1'b1};
          end
        end else begin
          key_cnt_q[i] <= {CNT_W{1'b0}};
        end
      end

      key_pressed_o <= press_d[2:0];
      reset_req_o   <= press_d[3];

      // Page policy: next/previous are two-entry cycles, never 0..3.
      if (press_d[0]) begin
        if (page_sel_o == 2'd2)
          page_sel_o <= 2'd0;
        else
          page_sel_o <= page_sel_o + 2'd1;
      end else if (press_d[1]) begin
        if (page_sel_o == 2'd0)
          page_sel_o <= 2'd2;
        else
          page_sel_o <= page_sel_o - 2'd1;
      end else if (press_d[2]) begin
        page_sel_o <= 2'd0;
      end
    end
  end

endmodule

`endif  // BESM6_UI_KEYS_SV
