// tb_besm6_soc_monsys -- directed MONSYS cold-boot / loader execution test.
//
// This test starts from ZERO SRAM.  It never preloads the 21 bootstrap words.
// The internal ROM copy in besm6_soc_complete_top writes the 12 loader words
// at 1032..1043 and the 9 table words at 1536..1544 through the service bus,
// then releases the CPU at the ROM reset vector K=1032 (octal 2010), H=0.
//
// The disk image is external.  The testbench supplies monsys.9 in the
// besm6_media_mem_sim dense-disk layout (1024 words per zone) with +DISK=...
// The wrapper auto-attaches that image on disk unit 24, which is the same
// mount the C# MonsysBootstrapper uses.  E70 physIo unit 17 is mapped to
// disk 24 by besm6_media (MapDrumToDisk(17, 24)); drum 17 is a real external
// drum bank in the media memory model and receives the loader's writes.
//
// The first 120 retired instructions are compared against a typed trace from
// the C# reference (MonsysBootstrapper.Boot followed by RunLoaded).  The
// loader is proven when the RTL follows that trace through the MONSYS entry
// point K=0o53401.  The test then continues for a bounded number of cycles.
// If MONSYS later traps, halts, diverges or runs out of the explicit cycle
// budget, the first concrete blocker is printed with exact K/H/opcode and
// expected-vs-got values.  A loader PASS is not an OS-boot claim.
//
// Timeouts: an explicit cycle budget during boot and during execution, plus
// the module-level backstop below.  The Python test also imposes a 120 s
// subprocess timeout.
`ifndef TB_BESM6_SOC_MONSYS_SV
`define TB_BESM6_SOC_MONSYS_SV

module tb_besm6_soc_monsys;
  localparam integer unsigned N_EXPECTED     = 120;
  localparam integer unsigned MAX_BOOT_CYCLES = 4000;
  localparam integer unsigned MAX_RUN_CYCLES  = 200000;
  // If no instruction retires for this many cycles after entering MONSYS,
  // report a LIVELOCK instead of waiting for the absolute cycle limit.
  localparam integer unsigned STALL_LIMIT     = 20000;
  localparam logic [14:0] LOADER_BASE   = 15'o2010;  // 1032
  localparam logic [14:0] TABLE_BASE    = 15'o3000;  // 1536
  localparam logic [14:0] MONSYS_ENTRY  = 15'o53401; // C# loader jump target

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  // DUT ports.
  logic        clear_i;
  logic        privileged_i;
  logic        profile_hosted_i;
  logic [79:0] hardware_service_mask_i;
  logic        boot_enable_i;
  logic        boot_done_o;
  logic        boot_error_o;
  logic        boot_copy_busy_o;
  logic        boot_copy_done_o;
  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;
  logic        boot_overlay_en_o;
  logic        service_boot_mode_o;

  logic        sram_req_o;
  logic        sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i;
  logic [47:0] sram_rdata_i;
  logic        sram_error_i;

  logic        media_mem_rd_req_o;
  logic [20:0] media_mem_rd_addr_o;
  logic        media_mem_rd_ready_i;
  logic [47:0] media_mem_rd_rdata_i;
  logic        media_mem_rd_error_i;
  logic        media_mem_wr_req_o;
  logic [20:0] media_mem_wr_addr_o;
  logic [47:0] media_mem_wr_wdata_o;
  logic        media_mem_wr_ready_i;
  logic        media_mem_wr_error_i;

  logic        volume_query_req;
  logic [1:0]  volume_query_index;
  logic        volume_query_ack;
  logic [47:0] volume_query_id;
  logic        volume_query_present;
  logic        volume_query_writable;
  logic [1:0]  volume_attach_index;
  logic [5:0]  volume_attach_unit;
  logic        volume_attach_writable;

  logic        file_req;
  logic [1:0]  file_op;
  logic [47:0] file_disc;
  logic [47:0] file_name;
  logic [5:0]  file_unit;
  logic [28:0] file_index;
  logic [13:0] file_zones;
  logic        file_write;
  logic        file_ack;
  logic [28:0] file_offset;
  logic [5:0]  file_error;
  logic [1:0]  file_slot;
  logic        file_slot_valid;
  logic [8:0]  file_slot_zones;
  logic        release_pulse;
  logic [47:0] release_mask;
  logic        attach_pulse;
  logic [47:0] attach_mask;

  logic [7:0]  char_o;
  logic        char_we_o;

  logic        commit_o;
  logic        halt_o;
  logic        trap_o;
  logic        unsupported_o;
  logic        valid_o;
  logic        hold_o;
  logic [63:0] retired_o;
  logic [6:0]  opcode_o;
  logic [1:0]  stage_o;
  logic [47:0] a_o;
  logic [47:0] y_o;
  logic [5:0]  r_o;
  logic [14:0] k_o;
  logic        h_o;
  logic [14:0] c_o;
  logic        c_active_o;
  logic [14:0] ea_o;
  logic [14:0] effective_addr_o;
  logic [224:0] m_flat_o;

  // One-cycle synchronous 32K x 48 SRAM, zeroed at time zero.  The test
  // asserts below that the ROM copy, not this initialiser, creates the
  // bootstrap words.
  logic [47:0] mem [0:32767];
  logic        sram_ready_q;
  integer      init_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      sram_ready_q <= 1'b0;
    else
      sram_ready_q <= sram_req_o;
  end

  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  assign sram_error_i = 1'b0;

  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  // External media image memory.  +DISK=<hex> loads monsys.9 in the dense
  // 288-zone layout; +DRUM17=<hex> is optional and normally left zero.
  besm6_media_mem_sim u_media_mem (
    .clk(clk),
    .rst(rst),
    .rd_req_i(media_mem_rd_req_o),
    .rd_addr_i(media_mem_rd_addr_o),
    .rd_ready_o(media_mem_rd_ready_i),
    .rd_rdata_o(media_mem_rd_rdata_i),
    .rd_error_o(media_mem_rd_error_i),
    .wr_req_i(media_mem_wr_req_o),
    .wr_addr_i(media_mem_wr_addr_o),
    .wr_wdata_i(media_mem_wr_wdata_o),
    .wr_ready_o(media_mem_wr_ready_i),
    .wr_error_o(media_mem_wr_error_i),
    .media_we_i(1'b0),
    .media_sel_i(2'd0),
    .media_drum_unit_i(6'd0),
    .media_addr_i(19'd0),
    .media_wdata_i(48'd0),
    .media_rdata_o(),
    .volume_query_req_i(volume_query_req),
    .volume_query_index_i(volume_query_index),
    .volume_query_ack_o(volume_query_ack),
    .volume_query_id_o(volume_query_id),
    .volume_query_present_o(volume_query_present),
    .volume_query_writable_o(volume_query_writable),
    .file_req_i(file_req),
    .file_op_i(file_op),
    .file_disc_i(file_disc),
    .file_name_i(file_name),
    .file_unit_i(file_unit),
    .file_index_i(file_index),
    .file_zones_i(file_zones),
    .file_write_i(file_write),
    .file_ack_o(file_ack),
    .file_offset_o(file_offset),
    .file_error_o(file_error),
    .file_slot_o(file_slot),
    .file_slot_valid_o(file_slot_valid),
    .file_slot_zones_o(file_slot_zones),
    .release_pulse_i(release_pulse),
    .release_mask_i(release_mask),
    .attach_pulse_i(attach_pulse),
    .attach_mask_i(attach_mask)
  );

  besm6_soc_monsys_top dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .profile_hosted_i(profile_hosted_i),
    .native_hw_service_mask_i(hardware_service_mask_i),
    .boot_enable_i(boot_enable_i),
    .boot_done_o(boot_done_o),
    .boot_error_o(boot_error_o),
    .boot_copy_busy_o(boot_copy_busy_o),
    .boot_copy_done_o(boot_copy_done_o),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_overlay_en_o(boot_overlay_en_o),
    .service_boot_mode_o(service_boot_mode_o),
    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),
    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i),
    .volume_query_req_o(volume_query_req),
    .volume_query_index_o(volume_query_index),
    .volume_query_ack_i(volume_query_ack),
    .volume_query_id_i(volume_query_id),
    .volume_query_present_i(volume_query_present),
    .volume_query_writable_i(volume_query_writable),
    .volume_attach_index_o(volume_attach_index),
    .volume_attach_unit_o(volume_attach_unit),
    .volume_attach_writable_o(volume_attach_writable),
    .file_req_o(file_req),
    .file_op_o(file_op),
    .file_disc_o(file_disc),
    .file_name_o(file_name),
    .file_unit_o(file_unit),
    .file_index_o(file_index),
    .file_zones_o(file_zones),
    .file_write_o(file_write),
    .file_ack_i(file_ack),
    .file_offset_i(file_offset),
    .file_error_i(file_error),
    .file_slot_i(file_slot),
    .file_slot_valid_i(file_slot_valid),
    .file_slot_zones_i(file_slot_zones),
    .release_pulse_o(release_pulse),
    .release_mask_o(release_mask),
    .attach_pulse_o(attach_pulse),
    .attach_mask_o(attach_mask),
    .char_o(char_o),
    .char_we_o(char_we_o),
    .commit_o(commit_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(valid_o),
    .hold_o(hold_o),
    .retired_o(retired_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(effective_addr_o),
    .m_flat_o(m_flat_o)
  );

  // Expected C# reference trace, first instruction at index 0.  The trace is
  // the state BEFORE each instruction, matching the RTL commit-cycle view.
  // K/H are the PC half-word, op is the canonical opcode index (short 0..63,
  // long 64..79), A/M1/M15 are the pre-instruction architectural values.
  logic [14:0] exp_k  [0:N_EXPECTED-1];
  logic        exp_h  [0:N_EXPECTED-1];
  logic [6:0]  exp_op [0:N_EXPECTED-1];
  logic [47:0] exp_a  [0:N_EXPECTED-1];
  logic [14:0] exp_m1 [0:N_EXPECTED-1];
  logic [14:0] exp_m15[0:N_EXPECTED-1];

  initial begin
    exp_k[0]=15'o02010; exp_h[0]=1'b0; exp_op[0]=7'd68; exp_a[0]=48'h000000000000; exp_m1[0]=15'o00000; exp_m15[0]=15'o00000;
    exp_k[1]=15'o02010; exp_h[1]=1'b1; exp_op[1]=7'd56; exp_a[1]=48'h000000000000; exp_m1[1]=15'o77773; exp_m15[1]=15'o00000;
    exp_k[2]=15'o02011; exp_h[2]=1'b0; exp_op[2]=7'd8; exp_a[2]=48'h000000000000; exp_m1[2]=15'o77773; exp_m15[2]=15'o00000;
    exp_k[3]=15'o02011; exp_h[3]=1'b1; exp_op[3]=7'd0; exp_a[3]=48'h00c00001101d; exp_m1[3]=15'o77773; exp_m15[3]=15'o00000;
    exp_k[4]=15'o02012; exp_h[4]=1'b0; exp_op[4]=7'd8; exp_a[4]=48'h00c00001101d; exp_m1[4]=15'o77773; exp_m15[4]=15'o00000;
    exp_k[5]=15'o02012; exp_h[5]=1'b1; exp_op[5]=7'd0; exp_a[5]=48'ha6fb29cf4280; exp_m1[5]=15'o77773; exp_m15[5]=15'o00000;
    exp_k[6]=15'o02013; exp_h[6]=1'b0; exp_op[6]=7'd68; exp_a[6]=48'ha6fb29cf4280; exp_m1[6]=15'o77773; exp_m15[6]=15'o00000;
    exp_k[7]=15'o02013; exp_h[7]=1'b1; exp_op[7]=7'd66; exp_a[7]=48'ha6fb29cf4280; exp_m1[7]=15'o77773; exp_m15[7]=15'o53401;
    exp_k[8]=15'o02014; exp_h[8]=1'b0; exp_op[8]=7'd56; exp_a[8]=48'ha6fb29cf4280; exp_m1[8]=15'o77773; exp_m15[8]=15'o53401;
    exp_k[9]=15'o02015; exp_h[9]=1'b0; exp_op[9]=7'd79; exp_a[9]=48'ha6fb29cf4280; exp_m1[9]=15'o77773; exp_m15[9]=15'o53401;
    exp_k[10]=15'o02014; exp_h[10]=1'b0; exp_op[10]=7'd56; exp_a[10]=48'ha6fb29cf4280; exp_m1[10]=15'o77774; exp_m15[10]=15'o53401;
    exp_k[11]=15'o02015; exp_h[11]=1'b0; exp_op[11]=7'd79; exp_a[11]=48'ha6fb29cf4280; exp_m1[11]=15'o77774; exp_m15[11]=15'o53401;
    exp_k[12]=15'o02014; exp_h[12]=1'b0; exp_op[12]=7'd56; exp_a[12]=48'ha6fb29cf4280; exp_m1[12]=15'o77775; exp_m15[12]=15'o53401;
    exp_k[13]=15'o02015; exp_h[13]=1'b0; exp_op[13]=7'd79; exp_a[13]=48'ha6fb29cf4280; exp_m1[13]=15'o77775; exp_m15[13]=15'o53401;
    exp_k[14]=15'o02014; exp_h[14]=1'b0; exp_op[14]=7'd56; exp_a[14]=48'ha6fb29cf4280; exp_m1[14]=15'o77776; exp_m15[14]=15'o53401;
    exp_k[15]=15'o02015; exp_h[15]=1'b0; exp_op[15]=7'd79; exp_a[15]=48'ha6fb29cf4280; exp_m1[15]=15'o77776; exp_m15[15]=15'o53401;
    exp_k[16]=15'o02014; exp_h[16]=1'b0; exp_op[16]=7'd56; exp_a[16]=48'ha6fb29cf4280; exp_m1[16]=15'o77777; exp_m15[16]=15'o53401;
    exp_k[17]=15'o02015; exp_h[17]=1'b0; exp_op[17]=7'd79; exp_a[17]=48'ha6fb29cf4280; exp_m1[17]=15'o77777; exp_m15[17]=15'o53401;
    exp_k[18]=15'o02014; exp_h[18]=1'b0; exp_op[18]=7'd56; exp_a[18]=48'ha6fb29cf4280; exp_m1[18]=15'o00000; exp_m15[18]=15'o53401;
    exp_k[19]=15'o02015; exp_h[19]=1'b0; exp_op[19]=7'd79; exp_a[19]=48'ha6fb29cf4280; exp_m1[19]=15'o00000; exp_m15[19]=15'o53401;
    exp_k[20]=15'o02015; exp_h[20]=1'b1; exp_op[20]=7'd34; exp_a[20]=48'ha6fb29cf4280; exp_m1[20]=15'o00000; exp_m15[20]=15'o53401;
    exp_k[21]=15'o02016; exp_h[21]=1'b0; exp_op[21]=7'd0; exp_a[21]=48'h000000005701; exp_m1[21]=15'o00000; exp_m15[21]=15'o53401;
    exp_k[22]=15'o02016; exp_h[22]=1'b1; exp_op[22]=7'd56; exp_a[22]=48'h000000005701; exp_m1[22]=15'o00000; exp_m15[22]=15'o53401;
    exp_k[23]=15'o02017; exp_h[23]=1'b0; exp_op[23]=7'd8; exp_a[23]=48'h000000005701; exp_m1[23]=15'o00000; exp_m15[23]=15'o53401;
    exp_k[24]=15'o02017; exp_h[24]=1'b1; exp_op[24]=7'd32; exp_a[24]=48'h001900000384; exp_m1[24]=15'o00000; exp_m15[24]=15'o53401;
    exp_k[25]=15'o02020; exp_h[25]=1'b0; exp_op[25]=7'd0; exp_a[25]=48'h001900000384; exp_m1[25]=15'o00000; exp_m15[25]=15'o53401;
    exp_k[26]=15'o02020; exp_h[26]=1'b1; exp_op[26]=7'd11; exp_a[26]=48'h001900000384; exp_m1[26]=15'o00000; exp_m15[26]=15'o53401;
    exp_k[27]=15'o02021; exp_h[27]=1'b0; exp_op[27]=7'd0; exp_a[27]=48'h00190000038c; exp_m1[27]=15'o00000; exp_m15[27]=15'o53401;
    exp_k[28]=15'o02021; exp_h[28]=1'b1; exp_op[28]=7'd8; exp_a[28]=48'h00190000038c; exp_m1[28]=15'o00000; exp_m15[28]=15'o53401;
    exp_k[29]=15'o02022; exp_h[29]=1'b0; exp_op[29]=7'd0; exp_a[29]=48'ha6ec35d2386c; exp_m1[29]=15'o00000; exp_m15[29]=15'o53401;
    exp_k[30]=15'o02022; exp_h[30]=1'b1; exp_op[30]=7'd68; exp_a[30]=48'ha6ec35d2386c; exp_m1[30]=15'o00000; exp_m15[30]=15'o53401;
    exp_k[31]=15'o02023; exp_h[31]=1'b0; exp_op[31]=7'd72; exp_a[31]=48'ha6ec35d2386c; exp_m1[31]=15'o00000; exp_m15[31]=15'o53401;
    exp_k[32]=15'o53401; exp_h[32]=1'b0; exp_op[32]=7'd0; exp_a[32]=48'ha6ec35d2386c; exp_m1[32]=15'o00000; exp_m15[32]=15'o53401;
    exp_k[33]=15'o53401; exp_h[33]=1'b1; exp_op[33]=7'd0; exp_a[33]=48'ha6ec35d2386c; exp_m1[33]=15'o00000; exp_m15[33]=15'o53401;
    exp_k[34]=15'o53402; exp_h[34]=1'b0; exp_op[34]=7'd0; exp_a[34]=48'ha6ec35d2386c; exp_m1[34]=15'o00000; exp_m15[34]=15'o53401;
    exp_k[35]=15'o53402; exp_h[35]=1'b1; exp_op[35]=7'd0; exp_a[35]=48'ha6ec35d2386c; exp_m1[35]=15'o00000; exp_m15[35]=15'o53401;
    exp_k[36]=15'o53403; exp_h[36]=1'b0; exp_op[36]=7'd0; exp_a[36]=48'ha6ec35d2386c; exp_m1[36]=15'o00000; exp_m15[36]=15'o53401;
    exp_k[37]=15'o53403; exp_h[37]=1'b1; exp_op[37]=7'd0; exp_a[37]=48'ha6ec35d2386c; exp_m1[37]=15'o00000; exp_m15[37]=15'o53401;
    exp_k[38]=15'o53404; exp_h[38]=1'b0; exp_op[38]=7'd0; exp_a[38]=48'ha6ec35d2386c; exp_m1[38]=15'o00000; exp_m15[38]=15'o53401;
    exp_k[39]=15'o53404; exp_h[39]=1'b1; exp_op[39]=7'd0; exp_a[39]=48'ha6ec35d2386c; exp_m1[39]=15'o00000; exp_m15[39]=15'o53401;
    exp_k[40]=15'o53405; exp_h[40]=1'b0; exp_op[40]=7'd0; exp_a[40]=48'ha6ec35d2386c; exp_m1[40]=15'o00000; exp_m15[40]=15'o53401;
    exp_k[41]=15'o53405; exp_h[41]=1'b1; exp_op[41]=7'd0; exp_a[41]=48'ha6ec35d2386c; exp_m1[41]=15'o00000; exp_m15[41]=15'o53401;
    exp_k[42]=15'o53406; exp_h[42]=1'b0; exp_op[42]=7'd0; exp_a[42]=48'ha6ec35d2386c; exp_m1[42]=15'o00000; exp_m15[42]=15'o53401;
    exp_k[43]=15'o53406; exp_h[43]=1'b1; exp_op[43]=7'd0; exp_a[43]=48'ha6ec35d2386c; exp_m1[43]=15'o00000; exp_m15[43]=15'o53401;
    exp_k[44]=15'o53407; exp_h[44]=1'b0; exp_op[44]=7'd0; exp_a[44]=48'ha6ec35d2386c; exp_m1[44]=15'o00000; exp_m15[44]=15'o53401;
    exp_k[45]=15'o53407; exp_h[45]=1'b1; exp_op[45]=7'd0; exp_a[45]=48'ha6ec35d2386c; exp_m1[45]=15'o00000; exp_m15[45]=15'o53401;
    exp_k[46]=15'o53410; exp_h[46]=1'b0; exp_op[46]=7'd0; exp_a[46]=48'ha6ec35d2386c; exp_m1[46]=15'o00000; exp_m15[46]=15'o53401;
    exp_k[47]=15'o53410; exp_h[47]=1'b1; exp_op[47]=7'd0; exp_a[47]=48'ha6ec35d2386c; exp_m1[47]=15'o00000; exp_m15[47]=15'o53401;
    exp_k[48]=15'o53411; exp_h[48]=1'b0; exp_op[48]=7'd0; exp_a[48]=48'ha6ec35d2386c; exp_m1[48]=15'o00000; exp_m15[48]=15'o53401;
    exp_k[49]=15'o53411; exp_h[49]=1'b1; exp_op[49]=7'd0; exp_a[49]=48'ha6ec35d2386c; exp_m1[49]=15'o00000; exp_m15[49]=15'o53401;
    exp_k[50]=15'o53412; exp_h[50]=1'b0; exp_op[50]=7'd0; exp_a[50]=48'ha6ec35d2386c; exp_m1[50]=15'o00000; exp_m15[50]=15'o53401;
    exp_k[51]=15'o53412; exp_h[51]=1'b1; exp_op[51]=7'd0; exp_a[51]=48'ha6ec35d2386c; exp_m1[51]=15'o00000; exp_m15[51]=15'o53401;
    exp_k[52]=15'o53413; exp_h[52]=1'b0; exp_op[52]=7'd0; exp_a[52]=48'ha6ec35d2386c; exp_m1[52]=15'o00000; exp_m15[52]=15'o53401;
    exp_k[53]=15'o53413; exp_h[53]=1'b1; exp_op[53]=7'd0; exp_a[53]=48'ha6ec35d2386c; exp_m1[53]=15'o00000; exp_m15[53]=15'o53401;
    exp_k[54]=15'o53414; exp_h[54]=1'b0; exp_op[54]=7'd0; exp_a[54]=48'ha6ec35d2386c; exp_m1[54]=15'o00000; exp_m15[54]=15'o53401;
    exp_k[55]=15'o53414; exp_h[55]=1'b1; exp_op[55]=7'd0; exp_a[55]=48'ha6ec35d2386c; exp_m1[55]=15'o00000; exp_m15[55]=15'o53401;
    exp_k[56]=15'o53415; exp_h[56]=1'b0; exp_op[56]=7'd0; exp_a[56]=48'ha6ec35d2386c; exp_m1[56]=15'o00000; exp_m15[56]=15'o53401;
    exp_k[57]=15'o53415; exp_h[57]=1'b1; exp_op[57]=7'd0; exp_a[57]=48'ha6ec35d2386c; exp_m1[57]=15'o00000; exp_m15[57]=15'o53401;
    exp_k[58]=15'o53416; exp_h[58]=1'b0; exp_op[58]=7'd0; exp_a[58]=48'ha6ec35d2386c; exp_m1[58]=15'o00000; exp_m15[58]=15'o53401;
    exp_k[59]=15'o53416; exp_h[59]=1'b1; exp_op[59]=7'd0; exp_a[59]=48'ha6ec35d2386c; exp_m1[59]=15'o00000; exp_m15[59]=15'o53401;
    exp_k[60]=15'o53417; exp_h[60]=1'b0; exp_op[60]=7'd0; exp_a[60]=48'ha6ec35d2386c; exp_m1[60]=15'o00000; exp_m15[60]=15'o53401;
    exp_k[61]=15'o53417; exp_h[61]=1'b1; exp_op[61]=7'd0; exp_a[61]=48'ha6ec35d2386c; exp_m1[61]=15'o00000; exp_m15[61]=15'o53401;
    exp_k[62]=15'o53420; exp_h[62]=1'b0; exp_op[62]=7'd67; exp_a[62]=48'ha6ec35d2386c; exp_m1[62]=15'o00000; exp_m15[62]=15'o53401;
    exp_k[63]=15'o53420; exp_h[63]=1'b1; exp_op[63]=7'd68; exp_a[63]=48'ha6ec35d2386c; exp_m1[63]=15'o00000; exp_m15[63]=15'o53401;
    exp_k[64]=15'o53421; exp_h[64]=1'b0; exp_op[64]=7'd34; exp_a[64]=48'ha6ec35d2386c; exp_m1[64]=15'o00000; exp_m15[64]=15'o53401;
    exp_k[65]=15'o53421; exp_h[65]=1'b1; exp_op[65]=7'd36; exp_a[65]=48'h000000005701; exp_m1[65]=15'o00000; exp_m15[65]=15'o53401;
    exp_k[66]=15'o53422; exp_h[66]=1'b0; exp_op[66]=7'd35; exp_a[66]=48'h000000005701; exp_m1[66]=15'o00000; exp_m15[66]=15'o53401;
    exp_k[67]=15'o53422; exp_h[67]=1'b1; exp_op[67]=7'd68; exp_a[67]=48'h000000000000; exp_m1[67]=15'o00000; exp_m15[67]=15'o53402;
    exp_k[68]=15'o53423; exp_h[68]=1'b0; exp_op[68]=7'd35; exp_a[68]=48'h000000000000; exp_m1[68]=15'o77764; exp_m15[68]=15'o53402;
    exp_k[69]=15'o53423; exp_h[69]=1'b1; exp_op[69]=7'd66; exp_a[69]=48'h000000000000; exp_m1[69]=15'o77764; exp_m15[69]=15'o53403;
    exp_k[70]=15'o53424; exp_h[70]=1'b0; exp_op[70]=7'd79; exp_a[70]=48'h000000000000; exp_m1[70]=15'o77764; exp_m15[70]=15'o53403;
    exp_k[71]=15'o53423; exp_h[71]=1'b0; exp_op[71]=7'd35; exp_a[71]=48'h000000000000; exp_m1[71]=15'o77765; exp_m15[71]=15'o53403;
    exp_k[72]=15'o53423; exp_h[72]=1'b1; exp_op[72]=7'd66; exp_a[72]=48'h000000000000; exp_m1[72]=15'o77765; exp_m15[72]=15'o53404;
    exp_k[73]=15'o53424; exp_h[73]=1'b0; exp_op[73]=7'd79; exp_a[73]=48'h000000000000; exp_m1[73]=15'o77765; exp_m15[73]=15'o53404;
    exp_k[74]=15'o53423; exp_h[74]=1'b0; exp_op[74]=7'd35; exp_a[74]=48'h000000000000; exp_m1[74]=15'o77766; exp_m15[74]=15'o53404;
    exp_k[75]=15'o53423; exp_h[75]=1'b1; exp_op[75]=7'd66; exp_a[75]=48'h000000000000; exp_m1[75]=15'o77766; exp_m15[75]=15'o53405;
    exp_k[76]=15'o53424; exp_h[76]=1'b0; exp_op[76]=7'd79; exp_a[76]=48'h000000000000; exp_m1[76]=15'o77766; exp_m15[76]=15'o53405;
    exp_k[77]=15'o53423; exp_h[77]=1'b0; exp_op[77]=7'd35; exp_a[77]=48'h000000000000; exp_m1[77]=15'o77767; exp_m15[77]=15'o53405;
    exp_k[78]=15'o53423; exp_h[78]=1'b1; exp_op[78]=7'd66; exp_a[78]=48'h000000000000; exp_m1[78]=15'o77767; exp_m15[78]=15'o53406;
    exp_k[79]=15'o53424; exp_h[79]=1'b0; exp_op[79]=7'd79; exp_a[79]=48'h000000000000; exp_m1[79]=15'o77767; exp_m15[79]=15'o53406;
    exp_k[80]=15'o53423; exp_h[80]=1'b0; exp_op[80]=7'd35; exp_a[80]=48'h000000000000; exp_m1[80]=15'o77770; exp_m15[80]=15'o53406;
    exp_k[81]=15'o53423; exp_h[81]=1'b1; exp_op[81]=7'd66; exp_a[81]=48'h000000000000; exp_m1[81]=15'o77770; exp_m15[81]=15'o53407;
    exp_k[82]=15'o53424; exp_h[82]=1'b0; exp_op[82]=7'd79; exp_a[82]=48'h000000000000; exp_m1[82]=15'o77770; exp_m15[82]=15'o53407;
    exp_k[83]=15'o53423; exp_h[83]=1'b0; exp_op[83]=7'd35; exp_a[83]=48'h000000000000; exp_m1[83]=15'o77771; exp_m15[83]=15'o53407;
    exp_k[84]=15'o53423; exp_h[84]=1'b1; exp_op[84]=7'd66; exp_a[84]=48'h000000000000; exp_m1[84]=15'o77771; exp_m15[84]=15'o53410;
    exp_k[85]=15'o53424; exp_h[85]=1'b0; exp_op[85]=7'd79; exp_a[85]=48'h000000000000; exp_m1[85]=15'o77771; exp_m15[85]=15'o53410;
    exp_k[86]=15'o53423; exp_h[86]=1'b0; exp_op[86]=7'd35; exp_a[86]=48'h000000000000; exp_m1[86]=15'o77772; exp_m15[86]=15'o53410;
    exp_k[87]=15'o53423; exp_h[87]=1'b1; exp_op[87]=7'd66; exp_a[87]=48'h000000000000; exp_m1[87]=15'o77772; exp_m15[87]=15'o53411;
    exp_k[88]=15'o53424; exp_h[88]=1'b0; exp_op[88]=7'd79; exp_a[88]=48'h000000000000; exp_m1[88]=15'o77772; exp_m15[88]=15'o53411;
    exp_k[89]=15'o53423; exp_h[89]=1'b0; exp_op[89]=7'd35; exp_a[89]=48'h000000000000; exp_m1[89]=15'o77773; exp_m15[89]=15'o53411;
    exp_k[90]=15'o53423; exp_h[90]=1'b1; exp_op[90]=7'd66; exp_a[90]=48'h000000000000; exp_m1[90]=15'o77773; exp_m15[90]=15'o53412;
    exp_k[91]=15'o53424; exp_h[91]=1'b0; exp_op[91]=7'd79; exp_a[91]=48'h000000000000; exp_m1[91]=15'o77773; exp_m15[91]=15'o53412;
    exp_k[92]=15'o53423; exp_h[92]=1'b0; exp_op[92]=7'd35; exp_a[92]=48'h000000000000; exp_m1[92]=15'o77774; exp_m15[92]=15'o53412;
    exp_k[93]=15'o53423; exp_h[93]=1'b1; exp_op[93]=7'd66; exp_a[93]=48'h000000000000; exp_m1[93]=15'o77774; exp_m15[93]=15'o53413;
    exp_k[94]=15'o53424; exp_h[94]=1'b0; exp_op[94]=7'd79; exp_a[94]=48'h000000000000; exp_m1[94]=15'o77774; exp_m15[94]=15'o53413;
    exp_k[95]=15'o53423; exp_h[95]=1'b0; exp_op[95]=7'd35; exp_a[95]=48'h000000000000; exp_m1[95]=15'o77775; exp_m15[95]=15'o53413;
    exp_k[96]=15'o53423; exp_h[96]=1'b1; exp_op[96]=7'd66; exp_a[96]=48'h000000000000; exp_m1[96]=15'o77775; exp_m15[96]=15'o53414;
    exp_k[97]=15'o53424; exp_h[97]=1'b0; exp_op[97]=7'd79; exp_a[97]=48'h000000000000; exp_m1[97]=15'o77775; exp_m15[97]=15'o53414;
    exp_k[98]=15'o53423; exp_h[98]=1'b0; exp_op[98]=7'd35; exp_a[98]=48'h000000000000; exp_m1[98]=15'o77776; exp_m15[98]=15'o53414;
    exp_k[99]=15'o53423; exp_h[99]=1'b1; exp_op[99]=7'd66; exp_a[99]=48'h000000000000; exp_m1[99]=15'o77776; exp_m15[99]=15'o53415;
    exp_k[100]=15'o53424; exp_h[100]=1'b0; exp_op[100]=7'd79; exp_a[100]=48'h000000000000; exp_m1[100]=15'o77776; exp_m15[100]=15'o53415;
    exp_k[101]=15'o53423; exp_h[101]=1'b0; exp_op[101]=7'd35; exp_a[101]=48'h000000000000; exp_m1[101]=15'o77777; exp_m15[101]=15'o53415;
    exp_k[102]=15'o53423; exp_h[102]=1'b1; exp_op[102]=7'd66; exp_a[102]=48'h0000000003bb; exp_m1[102]=15'o77777; exp_m15[102]=15'o53416;
    exp_k[103]=15'o53424; exp_h[103]=1'b0; exp_op[103]=7'd79; exp_a[103]=48'h0000000003bb; exp_m1[103]=15'o77777; exp_m15[103]=15'o53416;
    exp_k[104]=15'o53423; exp_h[104]=1'b0; exp_op[104]=7'd35; exp_a[104]=48'h0000000003bb; exp_m1[104]=15'o00000; exp_m15[104]=15'o53416;
    exp_k[105]=15'o53423; exp_h[105]=1'b1; exp_op[105]=7'd66; exp_a[105]=48'h000000005701; exp_m1[105]=15'o00000; exp_m15[105]=15'o53417;
    exp_k[106]=15'o53424; exp_h[106]=1'b0; exp_op[106]=7'd79; exp_a[106]=48'h000000005701; exp_m1[106]=15'o00000; exp_m15[106]=15'o53417;
    exp_k[107]=15'o53424; exp_h[107]=1'b1; exp_op[107]=7'd36; exp_a[107]=48'h000000005701; exp_m1[107]=15'o00000; exp_m15[107]=15'o53417;
    exp_k[108]=15'o53425; exp_h[108]=1'b0; exp_op[108]=7'd24; exp_a[108]=48'h000000005701; exp_m1[108]=15'o53401; exp_m15[108]=15'o53417;
    exp_k[109]=15'o53425; exp_h[109]=1'b1; exp_op[109]=7'd3; exp_a[109]=48'h080000000000; exp_m1[109]=15'o53401; exp_m15[109]=15'o53417;
    exp_k[110]=15'o53426; exp_h[110]=1'b0; exp_op[110]=7'd0; exp_a[110]=48'h000000000000; exp_m1[110]=15'o53401; exp_m15[110]=15'o53420;
    exp_k[111]=15'o53426; exp_h[111]=1'b1; exp_op[111]=7'd67; exp_a[111]=48'h000000000000; exp_m1[111]=15'o53401; exp_m15[111]=15'o53420;
    exp_k[112]=15'o53427; exp_h[112]=1'b0; exp_op[112]=7'd68; exp_a[112]=48'h000000000000; exp_m1[112]=15'o53401; exp_m15[112]=15'o53420;
    exp_k[113]=15'o53427; exp_h[113]=1'b1; exp_op[113]=7'd72; exp_a[113]=48'h000000000000; exp_m1[113]=15'o53401; exp_m15[113]=15'o53420;
    exp_k[114]=15'o53434; exp_h[114]=1'b0; exp_op[114]=7'd9; exp_a[114]=48'h000000000000; exp_m1[114]=15'o53401; exp_m15[114]=15'o53420;
    exp_k[115]=15'o53434; exp_h[115]=1'b1; exp_op[115]=7'd70; exp_a[115]=48'h000000000000; exp_m1[115]=15'o53401; exp_m15[115]=15'o53420;
    exp_k[116]=15'o53436; exp_h[116]=1'b0; exp_op[116]=7'd31; exp_a[116]=48'h000000000000; exp_m1[116]=15'o53401; exp_m15[116]=15'o53420;
    exp_k[117]=15'o53436; exp_h[117]=1'b1; exp_op[117]=7'd8; exp_a[117]=48'h000000000000; exp_m1[117]=15'o53401; exp_m15[117]=15'o53420;
    exp_k[118]=15'o53437; exp_h[118]=1'b0; exp_op[118]=7'd71; exp_a[118]=48'h000000000000; exp_m1[118]=15'o53401; exp_m15[118]=15'o53420;
    exp_k[119]=15'o53437; exp_h[119]=1'b1; exp_op[119]=7'd8; exp_a[119]=48'h000000000000; exp_m1[119]=15'o53401; exp_m15[119]=15'o53420;
  end

  // Observation / scoreboard.
  integer errors;
  integer cases;
  integer cycles;
  integer commit_count;
  integer run_cycles;
  integer stall_cycles;
  integer first_div_count;
  integer nchars;
  integer char_fd;
  string char_file;
  integer char_i;
  integer entry_retired;
  integer os_blocker_retired;
  logic   first_div_seen;
  logic   entry_seen;
  logic   halt_seen;
  logic   trap_seen;
  logic   unsupported_seen;
  logic   cycle_limit_seen;
  logic   stall_seen;
  logic [7:0] chars [0:31];
  // Buffer the whole output stream in TB memory and write it once at STOP.
  // Per-character $fwrite during simulation is fragile in Icarus for long
  // runs; a single final flush keeps the 900k-retire proof stable.
  logic [7:0] out_chars [0:16383];
  logic [14:0] blocker_k;
  logic        blocker_h;
  logic [6:0]  blocker_op;
  logic [47:0] blocker_a;
  logic [14:0] blocker_m1;
  logic [14:0] blocker_m15;

  logic [14:0] m1_now;
  logic [14:0] m15_now;
  logic [14:0] cur_k;
  logic        cur_h;
  integer trace_ret;
  logic [14:0] trace_pc;
  logic trace_h;
  logic [23:0] trace_word;
  assign m1_now  = m_flat_o[0  +: 15];
  assign m15_now = m_flat_o[210 +: 15];
  // At RETIRE the core has already advanced K/H past the fetched half.  The
  // architectural instruction location is therefore the previous half.
  assign cur_k = h_o ? k_o : (k_o - 15'd1);
  assign cur_h = ~h_o;

  // Optional full retire trace for tools/rtl_retire_compare.py.  Capture the
  // instruction identity before publication, then sample architectural state
  // after nonblocking RETIRE updates, as the machine testbench does.
  always @(posedge clk) begin
    if (!rst && commit_o && $test$plusargs("MONSYS_TRACE_ALL")) begin
      trace_ret = commit_count + 1;
      trace_pc = cur_k;
      trace_h = cur_h;
      trace_word = dut.u_soc.g_golden_cpu.u_cpu.u_core.w_q;
      if ((trace_ret >= trace_from) &&
          ((trace_to == 0) || (trace_ret <= trace_to))) begin
        #1;
        $display("TRACE ret=%0d PC=%0o H=%0d W=%h K=%0o HH=%0d A=%h Y=%h R=%h C=%0o AC=%0d MFLAT=%h",
                 trace_ret, trace_pc, trace_h, trace_word, k_o, h_o, a_o, y_o,
                 r_o, c_o, c_active_o, m_flat_o);
        $fflush();
      end
    end
  end

  // Optional media transaction trace for a stalled/crashed run.  Prints each
  // media FSM state change and every 4096th E70 word index, so the last
  // disk/drum exchange is visible even when the simulator dies mid-transfer.
  always @(posedge clk) begin
    if (!rst && $test$plusargs("MONSYS_MEDIA_DIAG")) begin
      if (dut.u_soc.u_xc.g_media.u_media.state_q != prev_media_state) begin
        prev_media_state <= dut.u_soc.u_xc.g_media.u_media.state_q;
        $display("MONSYS_MEDIA ret=%0d state=%0d opcode=%0d ea=%0o ctrl=%012h count=%0d index=%0d unit=%0d",
                 commit_count, dut.u_soc.u_xc.g_media.u_media.state_q,
                 dut.u_soc.u_xc.g_media.u_media.opcode_q,
                 dut.u_soc.u_xc.g_media.u_media.ea_q,
                 dut.u_soc.u_xc.g_media.u_media.ctrl_q,
                 dut.u_soc.u_xc.g_media.u_media.e70_count_q,
                 dut.u_soc.u_xc.g_media.u_media.index_q,
                 dut.u_soc.u_xc.g_media.u_media.e70_auto_unit_q);
        $fflush();
      end
      if ((dut.u_soc.u_xc.g_media.u_media.state_q == 6'd3) &&
          (dut.u_soc.u_xc.g_media.u_media.index_q[11:0] == 12'd0)) begin
        $display("MONSYS_MEDIA_E70 ret=%0d index=%0d count=%0d read=%0d phase=%0d off=%07h",
                 commit_count, dut.u_soc.u_xc.g_media.u_media.index_q,
                 dut.u_soc.u_xc.g_media.u_media.e70_count_q,
                 dut.u_soc.u_xc.g_media.u_media.e70_is_read_q,
                 dut.u_soc.u_xc.g_media.u_media.e70_phase_q,
                 dut.u_soc.u_xc.g_media.u_media.media_off_q);
        $fflush();
      end
    end
  end

  always @(posedge clk) begin
    if (!rst && $test$plusargs("MONSYS_PRINT_DIAG")) begin
      if (dut.u_soc.u_xc.print_start)
        $display("MONSYS_PRINT_START ret=%0d ea=%0o m14=%0o", commit_count,
                 dut.u_soc.u_xc.ea_q, dut.u_soc.u_xc.m14_q);
      if (dut.u_soc.u_xc.print_mem_req && dut.u_soc.xc_mem_ready)
        $display("MONSYS_PRINT_READ ret=%0d addr=%0o data=%012h", commit_count,
                 dut.u_soc.xc_mem_addr, dut.u_soc.xc_mem_rdata);
      if (dut.u_soc.u_xc.print_char_we && !char_we_o)
        $display("MONSYS_PRINT_DROPPED data=%02x wrapper_state=%0d sel=%0d",
                 dut.u_soc.u_xc.print_char, dut.u_soc.u_xc.state_q, dut.u_soc.u_xc.sel_q);
      if (commit_o && opcode_o == 7'd52)
        $display("MONSYS_PRINT_COMMIT ret=%0d K=%0o H=%0d emitted=%0d",
                 commit_count, cur_k, cur_h, nchars);
    end
  end

  always @(posedge clk) begin
    if (!rst && char_we_o) begin
      if (nchars < 32)
        chars[nchars] <= char_o;
      if (nchars < 16384)
        out_chars[nchars] <= char_o;
      nchars <= nchars + 1;
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      cycles            <= 0;
      commit_count      <= 0;
      run_cycles        <= 0;
      stall_cycles      <= 0;
      nchars            <= 0;
      first_div_seen    <= 1'b0;
      first_div_count   <= 0;
      entry_seen        <= 1'b0;
      entry_retired     <= 0;
      halt_seen         <= 1'b0;
      trap_seen         <= 1'b0;
      unsupported_seen  <= 1'b0;
      cycle_limit_seen  <= 1'b0;
      stall_seen        <= 1'b0;
      os_blocker_retired <= 0;
      blocker_k         <= 15'd0;
      blocker_h         <= 1'b0;
      blocker_op        <= 7'd0;
      blocker_a         <= 48'd0;
      blocker_m1        <= 15'd0;
      blocker_m15       <= 15'd0;
    end else begin
      cycles <= cycles + 1;

      if (boot_done_o)
        run_cycles <= run_cycles + 1;

      if (commit_o)
        stall_cycles <= 0;
      else if (boot_done_o && entry_seen && !halt_seen && !trap_seen &&
               !unsupported_seen && !cycle_limit_seen && !stall_seen)
        stall_cycles <= stall_cycles + 1;

      if (commit_o) begin
        if (commit_count < 160)
          $display("MONSYS_TRACE ret=%0d K=%0o H=%0d op=%0d A=%012h M1=%05o M15=%05o",
                   commit_count, cur_k, cur_h, opcode_o, a_o, m1_now, m15_now);

        if (commit_count < N_EXPECTED) begin
          if ((cur_k !== exp_k[commit_count]) ||
              (cur_h !== exp_h[commit_count]) ||
              (opcode_o !== exp_op[commit_count]) ||
              (a_o !== exp_a[commit_count]) ||
              (m1_now !== exp_m1[commit_count]) ||
              (m15_now !== exp_m15[commit_count])) begin
            if (!first_div_seen) begin
              first_div_seen  <= 1'b1;
              first_div_count <= commit_count;
              blocker_k       <= cur_k;
              blocker_h       <= cur_h;
              blocker_op      <= opcode_o;
              blocker_a       <= a_o;
              blocker_m1      <= m1_now;
              blocker_m15     <= m15_now;
              $display("MONSYS_DIVERGE ret=%0d K=%0o H=%0d op=%0d A=%012h M1=%05o M15=%05o | expected K=%0o H=%0d op=%0d A=%012h M1=%05o M15=%05o",
                       commit_count, cur_k, cur_h, opcode_o, a_o, m1_now, m15_now,
                       exp_k[commit_count], exp_h[commit_count],
                       exp_op[commit_count], exp_a[commit_count],
                       exp_m1[commit_count], exp_m15[commit_count]);
            end
          end
        end

        if ((progress_interval > 0) &&
            (((commit_count + 1) % progress_interval) == 0)) begin
          $display("MONSYS_PROGRESS ret=%0d K=%0o H=%0d cycles=%0d",
                   commit_count + 1, cur_k, cur_h, cycles);
          $fflush();
        end

        if (!entry_seen && (cur_k == MONSYS_ENTRY) && (cur_h == 1'b0)) begin
          entry_seen    <= 1'b1;
          entry_retired <= commit_count;
          $display("MONSYS_ENTRY ret=%0d K=%0o H=%0d op=%0d A=%012h",
                   commit_count, cur_k, cur_h, opcode_o, a_o);
        end

        commit_count <= commit_count + 1;
      end

      if (!halt_seen && halt_o) begin
        halt_seen <= 1'b1;
        os_blocker_retired <= commit_count;
        blocker_k  <= cur_k;
        blocker_h  <= cur_h;
        blocker_op <= opcode_o;
        blocker_a  <= a_o;
        blocker_m1 <= m1_now;
        blocker_m15<= m15_now;
        $display("MONSYS_OS_BLOCKER reason=HALT ret=%0d K=%0o H=%0d op=%0d A=%012h",
                 commit_count, cur_k, cur_h, opcode_o, a_o);
      end
      if (!trap_seen && trap_o) begin
        trap_seen <= 1'b1;
        os_blocker_retired <= commit_count;
        blocker_k  <= cur_k;
        blocker_h  <= cur_h;
        blocker_op <= opcode_o;
        blocker_a  <= a_o;
        blocker_m1 <= m1_now;
        blocker_m15<= m15_now;
        $display("MONSYS_OS_BLOCKER reason=TRAP ret=%0d K=%0o H=%0d op=%0d A=%012h",
                 commit_count, cur_k, cur_h, opcode_o, a_o);
      end
      if (!unsupported_seen && unsupported_o) begin
        unsupported_seen <= 1'b1;
        os_blocker_retired <= commit_count;
        blocker_k  <= cur_k;
        blocker_h  <= cur_h;
        blocker_op <= opcode_o;
        blocker_a  <= a_o;
        blocker_m1 <= m1_now;
        blocker_m15<= m15_now;
        $display("MONSYS_OS_BLOCKER reason=UNSUPPORTED ret=%0d K=%0o H=%0d op=%0d A=%012h",
                 commit_count, cur_k, cur_h, opcode_o, a_o);
      end

      if (entry_seen && !halt_seen && !trap_seen && !unsupported_seen &&
          !cycle_limit_seen && !stall_seen &&
          (stall_cycles >= STALL_LIMIT)) begin
        stall_seen <= 1'b1;
        os_blocker_retired <= commit_count;
        blocker_k  <= cur_k;
        blocker_h  <= cur_h;
        blocker_op <= opcode_o;
        blocker_a  <= a_o;
        blocker_m1 <= m1_now;
        blocker_m15<= m15_now;
        $display("MONSYS_OS_BLOCKER reason=LIVELOCK ret=%0d stall=%0d K=%0o H=%0d op=%0d A=%012h stage=%0d mx=%0d mem_req=%0d mem_ready=%0d bus_state=%0d bus_data_done=%0d",
                 commit_count, stall_cycles, cur_k, cur_h, opcode_o, a_o,
                 dut.u_soc.g_golden_cpu.u_cpu.u_core.stage_o,
                 dut.u_soc.g_golden_cpu.u_cpu.u_core.mx_q,
                 dut.u_soc.g_golden_cpu.u_cpu.u_core.mem_req,
                 dut.u_soc.g_golden_cpu.u_cpu.u_core.mem_ready,
                 dut.u_soc.u_bus.state,
                 dut.u_soc.u_bus.data_done_q);
        if (commit_count + 1 < N_EXPECTED)
          $display("MONSYS_LIVELOCK expected_next K=%0o H=%0d op=%0d (C# reference retires the current opcode and continues)",
                   exp_k[commit_count + 1], exp_h[commit_count + 1],
                   exp_op[commit_count + 1]);
      end

      if (boot_done_o && (run_cycles >= max_run_cycles) &&
          !halt_seen && !trap_seen && !unsupported_seen &&
          !cycle_limit_seen && !stall_seen) begin
        cycle_limit_seen <= 1'b1;
        os_blocker_retired <= commit_count;
        blocker_k  <= cur_k;
        blocker_h  <= cur_h;
        blocker_op <= opcode_o;
        blocker_a  <= a_o;
        blocker_m1 <= m1_now;
        blocker_m15<= m15_now;
        $display("MONSYS_OS_BLOCKER reason=CYCLE_LIMIT ret=%0d K=%0o H=%0d op=%0d A=%012h cycles=%0d",
                 commit_count, cur_k, cur_h, opcode_o, a_o, cycles);
      end
    end
  end

  // Temporary/optional internal progress probe, enabled with +MONSYS_DEBUG.
  logic dbg_on;
  initial dbg_on = 1'b0;
  always @(posedge clk) begin
    if ($test$plusargs("MONSYS_DEBUG"))
      dbg_on <= 1'b1;
  end
  always @(posedge clk) begin
    if (!rst && dbg_on && entry_seen && (cycles % 20000 == 0))
      $display("MONSYS_DBG cycles=%0d stage=%0d mx=%0d mem_req=%0d wr=%0d rdy=%0d addr=%0o op_done=%0d spop=%0d izop=%0d mc_req=%0d mc_rdy=%0d sram_req=%0d sram_rdy=%0d sram_wr=%0d",
               cycles, dut.u_soc.g_golden_cpu.u_cpu.u_core.stage_o,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.mx_q,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.mem_req,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.mem_write,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.mem_ready,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.mem_addr_o,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.op_done,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.spop_o,
               dut.u_soc.g_golden_cpu.u_cpu.u_core.izop_o,
               dut.u_soc.mc_req, dut.u_soc.mc_ready,
               sram_req_o, sram_ready_i, sram_write_o);
  end

  // Backstop independent of the execution loop.
  initial begin
    #100_000_000;
    $display("TB_BESM6_SOC_MONSYS FAIL backstop-timeout cycles=%0d K=%0o H=%0d",
             cycles, k_o, h_o);
    $finish;
  end

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("MONSYS_FAIL %s cases=%0d cycles=%0d K=%0o H=%0d ret=%0d",
                 msg, cases, cycles, k_o, h_o, commit_count);
      end
    end
  endtask

  task automatic mem_clear();
    integer k;
    begin
      for (k = 0; k < 32768; k = k + 1)
        mem[k] = 48'd0;
    end
  endtask

  function automatic logic [47:0] expected_word(input logic [14:0] addr);
    begin
      case (addr)
        15'd1032: expected_word = 48'h1A7FFB038602;
        15'd1033: expected_word = 48'h0080FF000608;
        15'd1034: expected_word = 48'h0080F3000040;
        15'd1035: expected_word = 48'hFA5701090000;
        15'd1036: expected_word = 48'h138608090000;
        15'd1037: expected_word = 48'h1F840C02200F;
        15'd1038: expected_word = 48'h0001CE0381CF;
        15'd1039: expected_word = 48'h00800F02000E;
        15'd1040: expected_word = 48'hE0000200B601;
        15'd1041: expected_word = 48'h00000F008600;
        15'd1042: expected_word = 48'hE00000DA03BB;
        15'd1043: expected_word = 48'hFC0000090000;
        15'd1536: expected_word = 48'hA6EC35D2386C;
        15'd1537: expected_word = 48'h000000000008;
        15'd1538: expected_word = 48'h80C000011081;
        15'd1539: expected_word = 48'h000000010000;
        15'd1540: expected_word = 48'h00C000011007;
        15'd1541: expected_word = 48'h000000011000;
        15'd1542: expected_word = 48'h00C000011008;
        15'd1543: expected_word = 48'h000000011001;
        15'd1544: expected_word = 48'h00C00001101D;
        default:  expected_word = 48'd0;
      endcase
    end
  endfunction

  string disk_file;
  string dump_file;
  integer i;
  integer wait_i;
  integer max_retired;
  integer max_run_cycles;
  integer progress_interval;
  integer trace_from;
  integer trace_to;
  logic [5:0] prev_media_state;

  initial begin
    errors        = 0;
    cases         = 0;
    cycles        = 0;
    commit_count  = 0;
    run_cycles    = 0;
    stall_cycles  = 0;
    nchars        = 0;
    char_fd       = 0;
    char_file     = "";
    if ($value$plusargs("CHAROUT=%s", char_file)) char_fd = $fopen(char_file, "w");
    first_div_seen = 1'b0;
    first_div_count = 0;
    entry_seen    = 1'b0;
    entry_retired = 0;
    halt_seen     = 1'b0;
    trap_seen     = 1'b0;
    unsupported_seen = 1'b0;
    cycle_limit_seen = 1'b0;
    stall_seen       = 1'b0;
    os_blocker_retired = 0;
    blocker_k     = 15'd0;
    blocker_h     = 1'b0;
    blocker_op    = 7'd0;
    blocker_a     = 48'd0;
    blocker_m1    = 15'd0;
    blocker_m15   = 15'd0;
    clear_i       = 1'b0;
    privileged_i  = 1'b0;
    // Default is the legacy hosted/all-present configuration.  A native run
    // sets +PROFILE_HOSTED=0 and +HW_MASK=... to route real device extracodes
    // (notably E70) to hardware while the guest owns the other vectors.
    profile_hosted_i = 1'b1;
    if (!$value$plusargs("PROFILE_HOSTED=%d", profile_hosted_i))
      profile_hosted_i = 1'b1;
    hardware_service_mask_i = 80'd0;
    if (!$value$plusargs("HW_MASK=%h", hardware_service_mask_i))
      hardware_service_mask_i = 80'd0;
    boot_enable_i = 1'b1;
    max_retired = 0;
    if (!$value$plusargs("MAX_RETIRED=%d", max_retired)) max_retired = 0;
    max_run_cycles = MAX_RUN_CYCLES;
    if (!$value$plusargs("MAX_RUN=%d", max_run_cycles)) max_run_cycles = MAX_RUN_CYCLES;
    progress_interval = 0;
    if (!$value$plusargs("PROGRESS=%d", progress_interval)) progress_interval = 0;
    trace_from = 0;
    if (!$value$plusargs("TRACE_FROM=%d", trace_from)) trace_from = 0;
    trace_to = 0;
    if (!$value$plusargs("TRACE_TO=%d", trace_to)) trace_to = 0;
    prev_media_state = 6'h3F;
    dump_file = "";
    if (!$value$plusargs("DUMPMEM=%s", dump_file)) dump_file = "";

    if (!$value$plusargs("DISK=%s", disk_file)) begin
      $display("TB_BESM6_SOC_MONSYS FAIL no +DISK=<monsys hex>");
      $finish;
    end
    $display("MONSYS_DISK %s", disk_file);

    // The RAM is zero at time zero; no bootstrap words are preloaded.
    mem_clear;

    // Hold reset, then release into the internal ROM cold-boot sequencer.
    repeat (4) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;

    wait_i = 0;
    while (!boot_done_o && !boot_error_o && (wait_i < MAX_BOOT_CYCLES)) begin
      @(negedge clk);
      wait_i = wait_i + 1;
    end

    chk(boot_done_o && !boot_error_o, "cold boot completed without error");
    chk(!boot_error_o, "boot error deasserted");
    chk(boot_reset_k_o == LOADER_BASE && !boot_reset_h_o,
        "ROM reset vector is K=2010 H=0");
    chk(k_o == LOADER_BASE && !h_o, "CPU released at K=2010 H=0");
    chk(!boot_overlay_en_o, "boot overlay disabled at release");
    chk(service_boot_mode_o == 1'b0, "service bus returned to hosted wrapper");

    // Exactly the 21 bootstrap words, written by the ROM copy, must be in
    // zero-initialised SRAM by the time the CPU is released.
    for (i = 0; i < 12; i = i + 1)
      chk(mem[LOADER_BASE + i] == expected_word(LOADER_BASE + i),
          "loader word copied from ROM");
    for (i = 0; i < 9; i = i + 1)
      chk(mem[TABLE_BASE + i] == expected_word(TABLE_BASE + i),
          "table word copied from ROM");
    chk(mem[LOADER_BASE - 1] == 48'd0, "loader low neighbour still zero");
    chk(mem[LOADER_BASE + 12] == 48'd0, "loader high neighbour still zero");
    chk(mem[TABLE_BASE - 1] == 48'd0, "table low neighbour still zero");
    chk(mem[TABLE_BASE + 9] == 48'd0, "table high neighbour still zero");
    $display("MONSYS_BOOT K=%0o H=%0d writes=21 overlay=%0d",
             k_o, h_o, boot_overlay_en_o);

    // Let the loader run to the MONSYS entry point and beyond.  The execution
    // loop is bounded by MAX_RUN_CYCLES and by the backstop above.
    wait_i = 0;
    while (!halt_seen && !trap_seen && !unsupported_seen &&
           !cycle_limit_seen && !stall_seen &&
           ((max_retired == 0) || (commit_count < max_retired)) &&
           (run_cycles < max_run_cycles)) begin
      @(negedge clk);
      wait_i = wait_i + 1;
    end

    // Give nonblocking observation one extra cycle.
    repeat (2) @(negedge clk);
    // At STOP the wrapper flushes the deferred print line. Wait for its
    // acknowledgement; trap/unsupported paths may still have an active service.
    if (halt_seen) begin
      wait_i = 0;
      while (!dut.print_finished_unused && wait_i < 10000) begin
        @(negedge clk);
        wait_i = wait_i + 1;
      end
      chk(dut.print_finished_unused, "deferred print flush completed");
    end
    if (dump_file != "") $writememh(dump_file, mem);

    if (char_fd != 0) begin
      for (char_i = 0; char_i < nchars && char_i < 16384; char_i = char_i + 1)
        $fwrite(char_fd, "%c", out_chars[char_i]);
      $fclose(char_fd);
      char_fd = 0;
    end

    if (nchars > 0)
      $display("MONSYS_CHARS n=%0d c0=%02x c1=%02x c2=%02x c3=%02x",
               nchars, chars[0], chars[1], chars[2], chars[3]);

    // Loader proof: the first 33 C# trace entries (through K=0o53401) must
    // match and the entry must have been observed.
    chk(entry_seen, "MONSYS entry K=0o53401 observed");
    chk(!first_div_seen || (first_div_count >= 33),
        "loader trace matched through MONSYS entry");
    if (entry_seen)
      $display("MONSYS_LOADER PASS entry_ret=%0d committed=%0d first_div=%0d",
               entry_retired, commit_count, first_div_count);

    if (halt_seen)
      $display("MONSYS_OS_STATE HALT ret=%0d K=%0o H=%0d op=%0d",
               os_blocker_retired, blocker_k, blocker_h, blocker_op);
    else if (trap_seen)
      $display("MONSYS_OS_STATE TRAP ret=%0d K=%0o H=%0d op=%0d",
               os_blocker_retired, blocker_k, blocker_h, blocker_op);
    else if (unsupported_seen)
      $display("MONSYS_OS_STATE UNSUPPORTED ret=%0d K=%0o H=%0d op=%0d",
               os_blocker_retired, blocker_k, blocker_h, blocker_op);
    else if (stall_seen)
      $display("MONSYS_OS_STATE LIVELOCK ret=%0d K=%0o H=%0d op=%0d",
               os_blocker_retired, blocker_k, blocker_h, blocker_op);
    else if (cycle_limit_seen)
      $display("MONSYS_OS_STATE CYCLE_LIMIT ret=%0d K=%0o H=%0d op=%0d",
               os_blocker_retired, blocker_k, blocker_h, blocker_op);
    else
      $display("MONSYS_OS_STATE STILL_RUNNING ret=%0d K=%0o H=%0d op=%0d",
               commit_count, k_o, h_o, opcode_o);

    if (first_div_seen)
      $display("MONSYS_FIRST_DIVERGENCE ret=%0d got K=%0o H=%0d op=%0d A=%012h M1=%05o M15=%05o expected K=%0o H=%0d op=%0d A=%012h M1=%05o M15=%05o",
               first_div_count, blocker_k, blocker_h, blocker_op, blocker_a,
               blocker_m1, blocker_m15,
               exp_k[first_div_count], exp_h[first_div_count],
               exp_op[first_div_count], exp_a[first_div_count],
               exp_m1[first_div_count], exp_m15[first_div_count]);

    if (errors == 0)
      $display("TB_BESM6_SOC_MONSYS PASS proof=loader-entry cases=%0d cycles=%0d committed=%0d",
               cases, cycles, commit_count);
    else
      $display("TB_BESM6_SOC_MONSYS FAIL errors=%0d cases=%0d cycles=%0d committed=%0d",
               errors, cases, cycles, commit_count);
    $finish;
  end

endmodule

`endif  // TB_BESM6_SOC_MONSYS_SV
