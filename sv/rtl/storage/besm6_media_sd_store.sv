// SD-backed external media store for besm6_media mem_rd_*/mem_wr_*.
//
// This is the "pure RTL SD SPI backend" choice for the Tang Mega 138K
// profile.  besm6_media already externalises every drum/disk word through a
// single-outstanding 21-bit word port; this module gives that port a 6-byte
// per-word SD image:
//
//   word address -> byte offset = word * 6
//   one BESM media page = 1024 words = 6144 B = 12 SD sectors
//   one E70 sector      =  256 words = 1536 B = 3 SD sectors
//
// The 6-byte word is stored little-endian: byte 0 is word bit 0 (see
// ST_ACCESS), unlike the big-endian SIMH/TapeImage transport files.  The
// optional BASE_SECTOR parameter shifts the whole media map up the card so the
// FAT loader can keep an MBR/FAT partition at low LBAs.
//
// The page cache is a canonical single-write-port block RAM:
//
//   (* ram_style = "block" *) logic [47:0] page_buf [0:1023];
//   one 48-bit write per cycle, one 48-bit registered read per cycle.
//
// Sector data is streamed one byte at a time between besm6_sd_spi_stream and
// this cache.  A 6144-byte page is twelve 512-byte sectors; the byte stream is
// packed into 48-bit words as it arrives and written to the cache, and unpacked
// one word at a time during write-back.  There is no 4096-bit sector beat
// buffer and no 512-way byte mux here: the SPI byte period (~32 clk cycles at
// the fast divider) is far longer than the one-cycle cache access, so a
// valid/ready handshake with a single staged byte is sufficient.  No 512-byte
// memory write loop exists, so Yosys sees exactly one memory write port.
//
// The E70 software/RISC-V policy layer sees normal word reads/writes and
// remains responsible for choosing pages/sectors, dirty tracking at the
// architectural level and scheduling; this block only performs the raw
// page/sector movement.
//
// The sibling hard RISC-V AE350 option is intentionally not implemented here:
// the AE350 could own SD/FAT/swap policy through the same sector interface, but
// this PL-only path keeps the memory service self-contained and simulatable
// with a stub (see the Tang top BESM6_SIM path).
//
// Handshake: assert *_req_i until *_ready_o pulses.  ready is also asserted
// with error on a failed SD transaction.  init_start_i starts card init; the
// status outputs are observable through the board LEDs.
`ifndef BESM6_MEDIA_SD_STORE_SV
`define BESM6_MEDIA_SD_STORE_SV

module besm6_media_sd_store #(
  parameter int MEDIA_ADDR_W = 21,
  // First raw SD sector that holds media word 0.  The default 0 preserves the
  // original media-only card layout.  The FAT/menu loader layout sets this to
  // 24576 (12 MiB) so an MBR/FAT partition can live below the media map.
  parameter int BASE_SECTOR  = 0,
  // SoC clock driving `clk`.  The SPI init divider is derived from it so the
  // card always sees <= 400 kHz during identification (SD spec), independent
  // of the selected SoC clock profile.  The fast divider is 2 (clk/4).
  parameter int CLK_HZ       = 33_000_000,
  // The page geometry is fixed by the BESM media format and the paging spec.
  parameter int PAGE_WORDS   = 1024,
  parameter int E70_SECTOR_WORDS = 256
) (
  input  logic                    clk,
  input  logic                    rst,

  // Card initialisation control.
  input  logic                    init_start_i,
  output logic                    init_done_o,
  output logic                    init_error_o,
  output logic                    busy_o,

  // besm6_media external media memory port.
  input  logic                    rd_req_i,
  input  logic [MEDIA_ADDR_W-1:0] rd_addr_i,
  output logic                    rd_ready_o,
  output logic [47:0]             rd_rdata_o,
  output logic                    rd_error_o,

  input  logic                    wr_req_i,
  input  logic [MEDIA_ADDR_W-1:0] wr_addr_i,
  input  logic [47:0]             wr_wdata_i,
  output logic                    wr_ready_o,
  output logic                    wr_error_o,

  // Optional explicit write-back/invalidate (swap policy hook).
  input  logic                    flush_i,
  output logic                    flush_done_o,

  // SD SPI pins.
  output logic                    sd_sclk_o,
  output logic                    sd_mosi_o,
  input  logic                    sd_miso_i,
  output logic                    sd_cs_n_o
);
  localparam int PAGE_BYTES   = PAGE_WORDS * 6;      // 6144
  localparam int PAGE_SECTORS = PAGE_BYTES / 512;    // 12
  localparam int PAGE_W       = (MEDIA_ADDR_W > 10) ? MEDIA_ADDR_W - 10 : 1;
  localparam int PAGE_AW      = (PAGE_WORDS <= 1) ? 1 : $clog2(PAGE_WORDS);
  localparam int SEC_IDX_W    = (PAGE_SECTORS <= 1) ? 1 : $clog2(PAGE_SECTORS);

  // SD init clock: ceil(CLK_HZ / (2 * 400 kHz)) half-period cycles, so the
  // resulting SCLK is at or below the 400 kHz identification limit for every
  // supported SoC divider (8.33/10/12.5/25/33 MHz).  The fast phase keeps the
  // historical 2-cycle half period (clk/4).
  localparam int SD_INIT_HZ     = 400_000;
  localparam int SD_DIV_INIT_HALF =
      (CLK_HZ + 2 * SD_INIT_HZ - 1) / (2 * SD_INIT_HZ);
  localparam int SD_DIV_FAST_HALF = 2;

  // Raw SD sector device, streaming byte port.
  logic          sd_rd_req;
  logic [31:0]   sd_rd_sector;
  logic          sd_rd_start;
  logic          sd_rd_byte_valid;
  logic [7:0]    sd_rd_byte;
  logic          sd_rd_byte_ready;
  logic          sd_rd_done;
  logic          sd_rd_error;
  logic          sd_wr_req;
  logic [31:0]   sd_wr_sector;
  logic          sd_wr_start;
  logic          sd_wr_byte_valid;
  logic [7:0]    sd_wr_byte;
  logic          sd_wr_byte_ready;
  logic          sd_wr_done;
  logic          sd_wr_error;

  besm6_sd_spi_stream #(
    .DIV_INIT_HALF(SD_DIV_INIT_HALF),
    .DIV_FAST_HALF(SD_DIV_FAST_HALF)
  ) u_sd (
    .clk(clk),
    .rst(rst),
    .start_i(init_start_i),
    .ready_o(init_done_o),
    .init_error_o(init_error_o),
    .busy_o(),
    .status_o(),
    .rd_req_i(sd_rd_req),
    .rd_sector_i(sd_rd_sector),
    .rd_start_o(sd_rd_start),
    .rd_byte_valid_o(sd_rd_byte_valid),
    .rd_byte_o(sd_rd_byte),
    .rd_byte_ready_i(sd_rd_byte_ready),
    .rd_done_o(sd_rd_done),
    .rd_error_o(sd_rd_error),
    .wr_req_i(sd_wr_req),
    .wr_sector_i(sd_wr_sector),
    .wr_start_o(sd_wr_start),
    .wr_byte_valid_i(sd_wr_byte_valid),
    .wr_byte_i(sd_wr_byte),
    .wr_byte_ready_o(sd_wr_byte_ready),
    .wr_done_o(sd_wr_done),
    .wr_error_o(sd_wr_error),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o)
  );

  // ---------------------------------------------------------------------
  // Page cache: one 48-bit word per media word.
  //
  // The RAM is deliberately outside the reset branch: only mem_we/mem_re and
  // the address/data muxes are registered elsewhere.  This is the canonical
  // Yosys inferred single-port BSRAM pattern.
  // ---------------------------------------------------------------------
  (* ram_style = "block" *) logic [47:0] page_buf [0:PAGE_WORDS-1];

  logic                 mem_we;
  logic                 mem_re;
  logic [PAGE_AW-1:0]   mem_addr;
  logic [47:0]          mem_wdata;
  logic [47:0]          mem_rdata_q;

  // Page-buffer pipeline.  The address/data muxes and the request strobes are
  // registered one cycle before the RAM access, so the RAM port sees a
  // registered address and write data.  The SD byte engine is 32+ SoC cycles
  // per byte and the store is single-outstanding, so the extra cycle is free.
  // Read data is therefore valid one cycle later; the FSM has the matching
  // ST_ACCESS_RD1 / ST_WB_RD1 wait states.
  logic                 mem_we_q;
  logic                 mem_re_q;
  logic [PAGE_AW-1:0]   mem_addr_q;
  logic [47:0]          mem_wdata_q;

  always_ff @(posedge clk) begin
    if (mem_we_q)
      page_buf[mem_addr_q] <= mem_wdata_q;
    if (mem_re_q)
      mem_rdata_q <= page_buf[mem_addr_q];
  end

  logic                cache_valid_q;
  logic [PAGE_W-1:0]   cache_page_q;
  logic [PAGE_SECTORS-1:0] cache_dirty_q;

  // Pending access latched from the word port.
  logic                    pend_write_q;
  logic [MEDIA_ADDR_W-1:0] pend_addr_q;
  logic [47:0]             pend_wdata_q;
  logic [PAGE_W-1:0]       pend_page_q;

  logic [13:0]             req_byte_off;
  logic [PAGE_SECTORS-1:0] word_sector_mask;

  logic [31:0]             work_sector_q;
  logic [SEC_IDX_W-1:0]    work_idx_q;
  logic                    flush_mode_q;

  // Sector load: one byte per SPI byte time, accumulated into a 48-bit word.
  logic [8:0]              load_byte_q;
  logic [PAGE_AW-1:0]      load_word_q;
  logic [2:0]              load_lane_q;
  logic [47:0]             load_acc_q;

  // Write-back unpack: one word read, then six bytes presented to the SPI
  // engine.  The engine is ~32 cycles per byte, so a read per word is ample.
  logic [8:0]              wb_byte_q;
  logic [PAGE_AW-1:0]      wb_word_q;
  logic [2:0]              wb_lane_q;

  logic        rd_ready_q;
  logic [47:0] rd_rdata_q;
  logic        rd_error_q;
  logic        wr_ready_q;
  logic        wr_error_q;
  logic        flush_done_q;
  logic        op_error_q;

  localparam logic [4:0] ST_IDLE       = 5'd0;
  localparam logic [4:0] ST_CHECK      = 5'd1;
  localparam logic [4:0] ST_WB_FIND    = 5'd2;
  localparam logic [4:0] ST_WB_REQ     = 5'd3;
  localparam logic [4:0] ST_WB_RD      = 5'd4;
  localparam logic [4:0] ST_WB_SEND    = 5'd5;
  localparam logic [4:0] ST_WB_WAIT    = 5'd6;
  localparam logic [4:0] ST_LOAD_REQ   = 5'd7;
  localparam logic [4:0] ST_LOAD_STREAM= 5'd8;
  localparam logic [4:0] ST_LOAD_WAIT  = 5'd9;
  localparam logic [4:0] ST_ACCESS_RD  = 5'd10;
  localparam logic [4:0] ST_ACCESS_RD1 = 5'd11;
  localparam logic [4:0] ST_ACCESS_RDW = 5'd12;
  localparam logic [4:0] ST_ACCESS_WR  = 5'd13;
  localparam logic [4:0] ST_WB_RD1     = 5'd14;
  localparam logic [4:0] ST_ERROR      = 5'd15;

  logic [4:0] state;
  integer     wb_sel;

  // 6-byte byte offset inside the 6144-byte page.
  function automatic logic [13:0] word_byte_off(input logic [9:0] word);
    word_byte_off = {word, 2'b00} + {word, 1'b0};
  endfunction

  // BASE_SECTOR + 12 * page, as a raw SD sector number.
  function automatic logic [31:0] page_sector(input logic [PAGE_W-1:0] page);
    page_sector = 32'(BASE_SECTOR) + ({16'd0, page} << 3) +
                  ({16'd0, page} << 2);
  endfunction

  // Start word/lane of each 512-byte sector inside the 6144-byte page.  A
  // sector boundary is not word-aligned (512 mod 6 = 2), so write-back must
  // start at the correct 48-bit word and byte lane.
  function automatic logic [PAGE_AW-1:0] sector_word(input logic [SEC_IDX_W-1:0] s);
    case (s)
      4'd0:  sector_word = 10'd0;
      4'd1:  sector_word = 10'd85;
      4'd2:  sector_word = 10'd170;
      4'd3:  sector_word = 10'd256;
      4'd4:  sector_word = 10'd341;
      4'd5:  sector_word = 10'd426;
      4'd6:  sector_word = 10'd512;
      4'd7:  sector_word = 10'd597;
      4'd8:  sector_word = 10'd682;
      4'd9:  sector_word = 10'd768;
      4'd10: sector_word = 10'd853;
      4'd11: sector_word = 10'd938;
      default: sector_word = 10'd0;
    endcase
  endfunction

  function automatic logic [2:0] sector_lane(input logic [SEC_IDX_W-1:0] s);
    case (s)
      4'd0:  sector_lane = 3'd0;
      4'd1:  sector_lane = 3'd2;
      4'd2:  sector_lane = 3'd4;
      4'd3:  sector_lane = 3'd0;
      4'd4:  sector_lane = 3'd2;
      4'd5:  sector_lane = 3'd4;
      4'd6:  sector_lane = 3'd0;
      4'd7:  sector_lane = 3'd2;
      4'd8:  sector_lane = 3'd4;
      4'd9:  sector_lane = 3'd0;
      4'd10: sector_lane = 3'd2;
      4'd11: sector_lane = 3'd4;
      default: sector_lane = 3'd0;
    endcase
  endfunction

  assign req_byte_off  = word_byte_off(pend_addr_q[9:0]);
  // Sectors touched by six bytes starting at req_byte_off.  A 6-byte word can
  // touch at most two sectors.
  always_comb begin
    word_sector_mask = '0;
    word_sector_mask[req_byte_off / 512] = 1'b1;
    word_sector_mask[(req_byte_off + 14'd5) / 512] = 1'b1;
  end

  // One memory access per cycle: a write during load/write access, a read
  // during access/write-back unpack.  Never both.
  always_comb begin
    mem_we    = 1'b0;
    mem_re    = 1'b0;
    mem_addr  = '0;
    mem_wdata = 48'd0;
    case (state)
      ST_LOAD_STREAM: begin
        if (sd_rd_byte_valid && (load_lane_q == 3'd5)) begin
          mem_we    = 1'b1;
          mem_addr  = load_word_q;
          mem_wdata = {sd_rd_byte, load_acc_q[39:0]};
        end
      end
      ST_ACCESS_WR: begin
        mem_we    = 1'b1;
        mem_addr  = pend_addr_q[PAGE_AW-1:0];
        mem_wdata = pend_wdata_q;
      end
      ST_ACCESS_RD: begin
        mem_re   = 1'b1;
        mem_addr = pend_addr_q[PAGE_AW-1:0];
      end
      ST_WB_RD: begin
        mem_re   = 1'b1;
        mem_addr = wb_word_q;
      end
      default: begin
      end
    endcase
  end

  assign busy_o = (state != ST_IDLE);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state          <= ST_IDLE;
      cache_valid_q  <= 1'b0;
      cache_page_q   <= '0;
      cache_dirty_q  <= '0;
      pend_write_q   <= 1'b0;
      pend_addr_q    <= '0;
      pend_wdata_q   <= 48'd0;
      pend_page_q    <= '0;
      work_sector_q  <= 32'd0;
      work_idx_q     <= '0;
      flush_mode_q   <= 1'b0;
      load_byte_q    <= 9'd0;
      load_word_q    <= '0;
      load_lane_q    <= 3'd0;
      load_acc_q     <= 48'd0;
      wb_byte_q      <= 9'd0;
      wb_word_q      <= '0;
      wb_lane_q      <= 3'd0;
      rd_ready_q     <= 1'b0;
      rd_rdata_q     <= 48'd0;
      rd_error_q     <= 1'b0;
      wr_ready_q     <= 1'b0;
      wr_error_q     <= 1'b0;
      flush_done_q   <= 1'b0;
      op_error_q     <= 1'b0;
      mem_we_q       <= 1'b0;
      mem_re_q       <= 1'b0;
      mem_addr_q     <= '0;
      mem_wdata_q    <= 48'd0;
    end else begin
      rd_ready_q   <= 1'b0;
      rd_error_q   <= 1'b0;
      wr_ready_q   <= 1'b0;
      wr_error_q   <= 1'b0;
      flush_done_q <= 1'b0;

      // Register the RAM port strobes/address/data for the next cycle.  The
      // combinational request below is derived from the *current* state, so
      // this preserves the access exactly one cycle later.
      mem_we_q    <= mem_we;
      mem_re_q    <= mem_re;
      mem_addr_q  <= mem_addr;
      mem_wdata_q <= mem_wdata;

      case (state)
        ST_IDLE: begin
          if (flush_i) begin
            flush_mode_q <= 1'b1;
            pend_write_q <= 1'b0;
            if (cache_valid_q && (cache_dirty_q != '0))
              state <= ST_WB_FIND;
            else begin
              cache_valid_q <= 1'b0;
              flush_done_q  <= 1'b1;
              state         <= ST_IDLE;
            end
          end else if ((rd_req_i || wr_req_i) &&
                       !rd_ready_q && !wr_ready_q) begin
            // A new request is accepted only when no response pulse is being
            // presented.  The consumer holds its request (and address) high
            // through the cycle the ready pulse is sampled; accepting again in
            // that same cycle would latch the address one word behind, which
            // shifts every subsequent read (the drum-1 job card then reaches
            // MONSYS as "NONTEXT CARD").
            pend_write_q <= wr_req_i;
            pend_addr_q  <= wr_req_i ? wr_addr_i : rd_addr_i;
            pend_wdata_q <= wr_wdata_i;
            pend_page_q  <= wr_req_i ? wr_addr_i[MEDIA_ADDR_W-1:10]
                                     : rd_addr_i[MEDIA_ADDR_W-1:10];
            flush_mode_q <= 1'b0;
            state        <= ST_CHECK;
          end
        end

        // Decide hit / evict+load.
        ST_CHECK: begin
          if (cache_valid_q && (cache_page_q == pend_page_q)) begin
            state <= (pend_write_q ? ST_ACCESS_WR : ST_ACCESS_RD);
          end else if (cache_valid_q && (cache_dirty_q != '0)) begin
            state <= ST_WB_FIND;
          end else begin
            // Invalidate the stale clean page and load the requested one.
            cache_valid_q <= 1'b0;
            work_idx_q    <= '0;
            load_byte_q   <= 9'd0;
            load_word_q   <= '0;
            load_lane_q   <= 3'd0;
            load_acc_q    <= 48'd0;
            state         <= ST_LOAD_REQ;
          end
        end

        // Find the first dirty sector and write it back.
        ST_WB_FIND: begin
          if (cache_dirty_q == '0) begin
            cache_valid_q <= 1'b0;
            if (flush_mode_q) begin
              flush_done_q <= 1'b1;
              state        <= ST_IDLE;
            end else begin
              work_idx_q <= '0;
              load_byte_q <= 9'd0;
              load_word_q <= '0;
              load_lane_q <= 3'd0;
              load_acc_q  <= 48'd0;
              state       <= ST_LOAD_REQ;
            end
          end else begin
            // Index of the lowest set dirty bit.  A fixed loop with a
            // sentinel avoids a `break`, which Icarus 12 does not support.
            wb_sel = -1;
            for (int b = 0; b < PAGE_SECTORS; b = b + 1) begin
              if (cache_dirty_q[b] && (wb_sel < 0))
                wb_sel = b;
            end
            work_idx_q    <= SEC_IDX_W'(wb_sel);
            work_sector_q <= page_sector(cache_page_q) + 32'(wb_sel);
            wb_byte_q     <= 9'd0;
            wb_word_q     <= sector_word(SEC_IDX_W'(wb_sel));
            wb_lane_q     <= sector_lane(SEC_IDX_W'(wb_sel));
            state         <= ST_WB_REQ;
          end
        end

        // Issue the sector write; the byte stream starts after the command
        // response is accepted.
        ST_WB_REQ: begin
          if (sd_wr_start) begin
            state <= ST_WB_RD;
          end else if (sd_wr_done) begin
            op_error_q <= 1'b1;
            state      <= ST_ERROR;
          end
        end

        // Read one cache word; the next state presents its bytes.
        ST_WB_RD: begin
          state <= ST_WB_RD1;
        end

        ST_WB_RD1: begin
          state <= ST_WB_SEND;
        end

        ST_WB_SEND: begin
          if (sd_wr_byte_ready) begin
            if (wb_byte_q == 9'd511) begin
              state <= ST_WB_WAIT;
            end else begin
              wb_byte_q <= wb_byte_q + 9'd1;
              if (wb_lane_q == 3'd5) begin
                wb_lane_q <= 3'd0;
                wb_word_q <= wb_word_q + 1'b1;
              end else begin
                wb_lane_q <= wb_lane_q + 3'd1;
              end
              state <= ST_WB_RD;
            end
          end
        end

        ST_WB_WAIT: begin
          if (sd_wr_done) begin
            if (sd_wr_error) begin
              op_error_q <= 1'b1;
              state      <= ST_ERROR;
            end else begin
              cache_dirty_q[work_idx_q] <= 1'b0;
              state <= ST_WB_FIND;
            end
          end
        end

        // Request one 512-byte SD sector, then stream bytes into the cache.
        ST_LOAD_REQ: begin
          if (sd_rd_start) begin
            load_byte_q <= 9'd0;
            state       <= ST_LOAD_STREAM;
          end else if (sd_rd_done) begin
            // Completion without a data phase: treat as a failed load.
            op_error_q <= 1'b1;
            state      <= ST_ERROR;
          end
        end

        ST_LOAD_STREAM: begin
          if (sd_rd_byte_valid) begin
            // A 48-bit word is committed every sixth byte.  The accumulator is
            // only used for lanes 0..4 of the current word.
            if (load_lane_q == 3'd5) begin
              load_word_q <= load_word_q + 1'b1;
              load_lane_q <= 3'd0;
            end else begin
              load_acc_q[load_lane_q*8 +: 8] <= sd_rd_byte;
              load_lane_q <= load_lane_q + 3'd1;
            end

            if (load_byte_q == 9'd511) begin
              load_byte_q <= 9'd0;
              state       <= ST_LOAD_WAIT;
            end else begin
              load_byte_q <= load_byte_q + 9'd1;
            end
          end
        end

        // Wait for the SPI engine to report the sector CRC/status.
        ST_LOAD_WAIT: begin
          if (sd_rd_done) begin
            if (sd_rd_error) begin
              op_error_q <= 1'b1;
              state      <= ST_ERROR;
            end else if (work_idx_q == PAGE_SECTORS-1) begin
              cache_valid_q <= 1'b1;
              cache_page_q  <= pend_page_q;
              cache_dirty_q <= '0;
              state <= (pend_write_q ? ST_ACCESS_WR : ST_ACCESS_RD);
            end else begin
              work_idx_q <= work_idx_q + 1'b1;
              state      <= ST_LOAD_REQ;
            end
          end
        end

        // Cache hit or just-loaded page: perform the word access.
        ST_ACCESS_RD: begin
          state <= ST_ACCESS_RD1;
        end

        ST_ACCESS_RD1: begin
          state <= ST_ACCESS_RDW;
        end

        ST_ACCESS_RDW: begin
          rd_rdata_q <= mem_rdata_q;
          rd_ready_q <= 1'b1;
          if (op_error_q) rd_error_q <= 1'b1;
          state      <= ST_IDLE;
        end

        ST_ACCESS_WR: begin
          cache_dirty_q <= cache_dirty_q | word_sector_mask;
          wr_ready_q    <= 1'b1;
          if (op_error_q) wr_error_q <= 1'b1;
          state         <= ST_IDLE;
        end

        ST_ERROR: begin
          // Abort the in-flight card operation.  Report the pending word
          // request so besm6_media does not wait forever.
          cache_valid_q <= 1'b0;
          if (pend_write_q) begin
            wr_ready_q <= 1'b1;
            wr_error_q <= 1'b1;
          end else begin
            rd_ready_q <= 1'b1;
            rd_error_q <= 1'b1;
          end
          if (flush_mode_q) flush_done_q <= 1'b1;
          op_error_q <= 1'b0;
          state      <= ST_IDLE;
        end

        default: state <= ST_IDLE;
      endcase
    end
  end

  // The SD request lines are combinational in the request states.  The
  // streaming engine latches a request in its S_IDLE state and ignores it
  // while busy, so the store moves out of the request state as soon as
  // start/done is seen and the request never launches a second command.
  assign sd_rd_req      = (state == ST_LOAD_REQ);
  assign sd_rd_sector   = page_sector(pend_page_q) + {28'd0, work_idx_q};
  assign sd_rd_byte_ready = (state == ST_LOAD_STREAM);
  assign sd_wr_req      = (state == ST_WB_REQ);
  assign sd_wr_sector   = work_sector_q;
  assign sd_wr_byte_valid = (state == ST_WB_SEND);
  assign sd_wr_byte     = mem_rdata_q[wb_lane_q*8 +: 8];

  assign rd_ready_o = rd_ready_q;
  assign rd_rdata_o = rd_rdata_q;
  assign rd_error_o = rd_error_q;
  assign wr_ready_o = wr_ready_q;
  assign wr_error_o = wr_error_q;
  assign flush_done_o = flush_done_q;
endmodule

`endif  // BESM6_MEDIA_SD_STORE_SV
