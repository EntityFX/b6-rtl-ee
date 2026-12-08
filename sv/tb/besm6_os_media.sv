// besm6_os_media -- simulation-only drum/disk image backend for the OS Dubna
// boot harness.  Not synthesizable.
//
// The block presents exactly the word port `besm6_native_io` expects:
//   req/we/ctrl/zone/word/wdata/rdata/ready
// with one-cycle registered ready, matching besm6_mem_sim128k.
//
// Storage is one flat array of four device banks:
//   ctrl 0 = drum 1
//   ctrl 1 = drum 2
//   ctrl 2 = disk controller 3
//   ctrl 3 = disk controller 4
// Each bank has ZONES zones of ZONE_WORDS = 8 service + 1024 data words.
// The boot-extract HEX files contain only the 1024 data words, so load_hex()
// places them at word offset 8 of a zone and leaves the service words zero.
`ifndef BESM6_OS_MEDIA_SV
`define BESM6_OS_MEDIA_SV

module besm6_os_media #(
  parameter int ZONES      = 256,
  parameter int ZONE_WORDS = 1032
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        req_i,
  input  logic        we_i,
  input  logic [1:0]  ctrl_i,
  input  logic [11:0] zone_i,
  input  logic [10:0] word_i,
  input  logic [47:0] wdata_i,
  output logic [47:0] rdata_o,
  output logic        ready_o
);
  localparam int BANK_WORDS = ZONES * ZONE_WORDS;
  localparam int TOTAL_WORDS = 4 * BANK_WORDS;

  (* ram_style = "block" *) logic [47:0] mem [0:TOTAL_WORDS-1];
  logic [47:0] init_buf [0:65535];

  logic [47:0] rdata_q;
  logic        ready_q;

  function automatic int bank_base(input logic [1:0] ctrl);
    bank_base = int'(ctrl) * BANK_WORDS;
  endfunction

  function automatic int cur_index(input logic [1:0] ctrl,
                                   input logic [11:0] zone,
                                   input logic [10:0] word);
    longint idx;
    begin
      idx = longint'(bank_base(ctrl)) +
            longint'(zone) * ZONE_WORDS + longint'(word);
      if (idx >= TOTAL_WORDS)
        cur_index = 0;
      else
        cur_index = int'(idx);
    end
  endfunction

  wire [31:0] index = cur_index(ctrl_i, zone_i, word_i);
  wire        in_range = (zone_i < ZONES);

  always_ff @(posedge clk) begin
    if (req_i && we_i && in_range)
      mem[index] <= wdata_i;
    else if (req_i)
      rdata_q <= in_range ? mem[index] : 48'd0;
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      ready_q <= 1'b0;
    else
      ready_q <= req_i;
  end

  assign rdata_o = rdata_q;
  assign ready_o = ready_q;

  // Load a boot-extract HEX image (1024 data words per zone) at `zone` of
  // `device`.  The HEX file is the concatenation of `zones` zones starting at
  // zone 0, so it must be read whole and distributed; reading it into a
  // 1024-word temp would silently keep only the first zone.
  task automatic load_hex(input int device, input int zone, input string path,
                          input int zones);
    int start;
    begin
      start = device * BANK_WORDS + zone * ZONE_WORDS;
      if ((device >= 0) && (device <= 3) && (zone >= 0) &&
          ((zone + zones) <= ZONES) && (zones > 0) && (zones <= 64) &&
          (path != "")) begin
        $readmemh(path, init_buf);
        for (int z = 0; z < zones; z = z + 1) begin
          for (int i = 0; i < 1024; i = i + 1)
            mem[start + z * ZONE_WORDS + 8 + i] = init_buf[z * 1024 + i];
        end
      end
    end
  endtask

  // Load a full raw SIMH drum/disk image (256/1024 zones of 8 header words +
  // 1024 data words, one little-endian 64-bit word per line of the .bin).
  // The low 48 bits are the BESM-6 word; the high bits are parity/flags and
  // are dropped, matching what the CPU sees.  This is what the OS Dubna DD
  // helper reads for its per-zone verify (`drum 10 zone 00` -> mem 076000).
  task automatic load_bin(input int device, input string path);
    int fd;
    int rc;
    int idx;
    bit done;
    logic [63:0] word64;
    begin
      if ((device >= 0) && (device <= 3) && (path != "")) begin
        fd = $fopen(path, "rb");
        if (fd != 0) begin
          idx = 0;
          done = 1'b0;
          while ((idx < BANK_WORDS) && !done) begin
            rc = $fread(word64, fd);
            if (rc <= 0) begin
              done = 1'b1;
            end else begin
              // Icarus $fread fills the 64-bit target MSB-first, while the
              // .bin is little-endian.  Reassemble the low 48 data bits.
              mem[device * BANK_WORDS + idx] =
                  {word64[23:16], word64[31:24], word64[39:32],
                   word64[47:40], word64[55:48], word64[63:56]};
              idx = idx + 1;
            end
          end
          $fclose(fd);
        end
      end
    end
  endtask

  task automatic clear_all;
    begin
      for (int i = 0; i < TOTAL_WORDS; i = i + 1)
        mem[i] = 48'd0;
    end
  endtask

  initial begin
    clear_all();
  end

endmodule

`endif  // BESM6_OS_MEDIA_SV
