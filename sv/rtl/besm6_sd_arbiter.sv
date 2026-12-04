// besm6_sd_arbiter -- exclusive SD SPI pin arbiter for two clients.
//
// The FAT/menu loader and besm6_media_sd_store each own a besm6_sd_spi byte
// engine and therefore their own CS/SCLK/MOSI pin drivers.  Only one device may
// talk to the card at a time, so this block muxes the three output pins from the
// currently granted client and broadcasts the card's MISO line to both clients.
//
// Contract:
//   * client 0 is the loader and has fixed priority; client 1 is the media
//     store and is selected whenever client 0 is not requesting the bus;
//   * a client may start a card initialisation or a sector transaction only
//     while its *_grant_o is high.  The grant is the card-init ownership token;
//   * the arbiter never preempts a busy client.  A switch only happens when the
//     current owner deasserts its request and reports !busy_i with cs_n_i high;
//   * every switch passes through IDLE_CYCLES cycles with CS high, SCLK low and
//     MOSI high.  When no client requests the bus the same safe idle state is
//     driven.
//
// The MISO line is a card output, not an arbiter mux input: sd_miso_i is
// broadcast on sd_miso_o so both byte engines see the same value.  The client
// that does not hold the grant is expected to be idle (CS high) and therefore
// ignores it.
//
// This block has no vendor primitive and no simulation-only code.

`ifndef BESM6_SD_ARBITER_SV
`define BESM6_SD_ARBITER_SV

module besm6_sd_arbiter #(
  // Number of guarded idle cycles inserted between two grants (>= 0).
  parameter int IDLE_CYCLES = 2
) (
  input  logic clk,
  input  logic rst,

  // Client 0: FAT/menu loader (priority).
  input  logic c0_req_i,
  input  logic c0_busy_i,      // transaction/init in progress, do not deselect
  input  logic c0_cs_n_i,      // current CS pin from the client byte engine
  input  logic c0_sclk_i,
  input  logic c0_mosi_i,
  output logic c0_grant_o,

  // Client 1: besm6_media_sd_store.
  input  logic c1_req_i,
  input  logic c1_busy_i,
  input  logic c1_cs_n_i,
  input  logic c1_sclk_i,
  input  logic c1_mosi_i,
  output logic c1_grant_o,

  // SD card pins.
  output logic sd_sclk_o,
  output logic sd_mosi_o,
  output logic sd_cs_n_o,
  input  logic sd_miso_i,
  output logic sd_miso_o,

  // Observability.
  output logic [1:0] owner_o,        // 0 = idle, 1 = client 0, 2 = client 1
  output logic       owner_change_o  // one-cycle pulse on grant change
);
  localparam logic [1:0] OWN_NONE = 2'd0;
  localparam logic [1:0] OWN_C0   = 2'd1;
  localparam logic [1:0] OWN_C1   = 2'd2;

  logic [1:0] owner_q;
  logic [1:0] target;
  logic [7:0] idle_cnt_q;

  always_comb begin
    if (c0_req_i)
      target = OWN_C0;
    else if (c1_req_i)
      target = OWN_C1;
    else
      target = OWN_NONE;
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      owner_q        <= OWN_NONE;
      idle_cnt_q     <= 8'd0;
      owner_change_o <= 1'b0;
    end else begin
      owner_change_o <= 1'b0;

      if (owner_q == OWN_NONE) begin
        if (idle_cnt_q != 8'd0) begin
          idle_cnt_q <= idle_cnt_q - 8'd1;
        end else if (target == OWN_C0) begin
          owner_q        <= OWN_C0;
          owner_change_o <= 1'b1;
        end else if (target == OWN_C1) begin
          owner_q        <= OWN_C1;
          owner_change_o <= 1'b1;
        end
      end else if (owner_q == OWN_C0) begin
        if ((target != OWN_C0) && !c0_busy_i && c0_cs_n_i) begin
          owner_q    <= OWN_NONE;
          idle_cnt_q <= (IDLE_CYCLES < 1) ? 8'd0 : 8'(IDLE_CYCLES - 1);
        end
      end else begin
        if ((target != OWN_C1) && !c1_busy_i && c1_cs_n_i) begin
          owner_q    <= OWN_NONE;
          idle_cnt_q <= (IDLE_CYCLES < 1) ? 8'd0 : 8'(IDLE_CYCLES - 1);
        end
      end
    end
  end

  always_comb begin
    owner_o = owner_q;
    case (owner_q)
      OWN_C0: begin
        sd_sclk_o = c0_sclk_i;
        sd_mosi_o = c0_mosi_i;
        sd_cs_n_o = c0_cs_n_i;
      end
      OWN_C1: begin
        sd_sclk_o = c1_sclk_i;
        sd_mosi_o = c1_mosi_i;
        sd_cs_n_o = c1_cs_n_i;
      end
      default: begin
        // Safe idle: card deselected, clock low, DI high.
        sd_sclk_o = 1'b0;
        sd_mosi_o = 1'b1;
        sd_cs_n_o = 1'b1;
      end
    endcase
  end

  assign c0_grant_o = (owner_q == OWN_C0);
  assign c1_grant_o = (owner_q == OWN_C1);

  // MISO is sourced by the card and is seen by both byte engines.
  assign sd_miso_o = sd_miso_i;

endmodule

`endif  // BESM6_SD_ARBITER_SV
