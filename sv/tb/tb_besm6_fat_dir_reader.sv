// tb_besm6_fat_dir_reader -- directed FAT16/FAT32 root-directory scan.
//
// The sector image is a hex file with one reversed-byte 512-byte sector per
// line (byte 0 is the last two hex digits, matching rd_data_i[7:0]).
`ifndef TB_BESM6_FAT_DIR_READER_SV
`define TB_BESM6_FAT_DIR_READER_SV

module tb_besm6_fat_dir_reader;
  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        start_i;
  logic        busy_o, done_o, error_o;
  logic        rd_req_o;
  logic [31:0] rd_lba_o;
  logic        rd_ready_i;
  logic [4095:0] rd_data_i;
  logic        rd_error_i;

  logic        entry_valid_o;
  logic [87:0] entry_name_o;
  logic [7:0]  entry_attr_o;
  logic [31:0] entry_cluster_o, entry_size_o;
  logic [31:0] part_lba_o, fat_lba_o, data_lba_o;
  logic [7:0]  spc_o;
  logic        fat32_o;
  logic [15:0] root_entries_o;
  logic [31:0] root_cluster_o;

  logic [4095:0] card [0:65535];
  integer sectors;
  integer delay_cycles;
  integer delay_cnt;
  integer cycles;
  integer entries;
  integer errors;
  integer i;
  string image_path;

  always #5 clk = ~clk;

  besm6_fat_dir_reader dut (
    .clk(clk), .rst(rst), .start_i(start_i),
    .busy_o(busy_o), .done_o(done_o), .error_o(error_o),
    .rd_req_o(rd_req_o), .rd_lba_o(rd_lba_o), .rd_ready_i(rd_ready_i),
    .rd_data_i(rd_data_i), .rd_error_i(rd_error_i),
    .entry_valid_o(entry_valid_o), .entry_name_o(entry_name_o),
    .entry_attr_o(entry_attr_o), .entry_cluster_o(entry_cluster_o),
    .entry_size_o(entry_size_o),
    .part_lba_o(part_lba_o), .fat_lba_o(fat_lba_o), .data_lba_o(data_lba_o),
    .sectors_per_cluster_o(spc_o), .fat32_o(fat32_o),
    .root_entries_o(root_entries_o), .root_cluster_o(root_cluster_o)
  );

  // Simple sector device with optional latency.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_ready_i <= 1'b0;
      delay_cnt  <= 0;
      rd_data_i  <= 4096'd0;
    end else begin
      rd_ready_i <= 1'b0;
      if (rd_req_o) begin
        if (delay_cnt >= delay_cycles) begin
          rd_ready_i <= 1'b1;
          rd_data_i  <= card[rd_lba_o];
          delay_cnt  <= 0;
        end else begin
          delay_cnt <= delay_cnt + 1;
        end
      end else begin
        delay_cnt <= 0;
      end
    end
  end

  assign rd_error_i = 1'b0;

  always @(posedge clk) begin
    if (!rst) cycles = cycles + 1;
    if (!rst && entry_valid_o) begin
      entries = entries + 1;
      $display("FAT_ENTRY name=%022x attr=%02x cluster=%0d size=%0d",
               entry_name_o, entry_attr_o, entry_cluster_o, entry_size_o);
    end
  end

  initial begin
    if (!$value$plusargs("IMAGE=%s", image_path)) begin
      $display("TB_BESM6_FAT_DIR_READER FAIL missing +IMAGE");
      $finish;
    end
    if (!$value$plusargs("SECTORS=%d", sectors)) sectors = 64;
    if (!$value$plusargs("DELAY=%d", delay_cycles)) delay_cycles = 0;
    for (i = 0; i < 65536; i = i + 1) card[i] = 4096'd0;
    $readmemh(image_path, card, 0, sectors - 1);

    start_i = 1'b0;
    cycles = 0;
    entries = 0;
    errors = 0;
    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    start_i = 1'b1;
    @(negedge clk);
    start_i = 1'b0;

    wait (done_o || error_o || (cycles > 200000));

    if (!done_o || error_o) begin
      errors = errors + 1;
      $display("FAT_ERROR timeout done=%b error=%b cycles=%0d",
               done_o, error_o, cycles);
    end
    $display("FAT_GEOM fat32=%0d spc=%0d part=%0d fat=%0d data=%0d root_entries=%0d root_cluster=%0d",
             fat32_o, spc_o, part_lba_o, fat_lba_o, data_lba_o,
             root_entries_o, root_cluster_o);
    if (errors == 0)
      $display("TB_BESM6_FAT_DIR_READER PASS entries=%0d cycles=%0d",
               entries, cycles);
    else
      $display("TB_BESM6_FAT_DIR_READER FAIL errors=%0d entries=%0d cycles=%0d",
               errors, entries, cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_FAT_DIR_READER_SV
