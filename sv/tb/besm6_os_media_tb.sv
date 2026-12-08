// Directed testbench for the raw SIMH drum/disk image loader in
// besm6_os_media.  The real OS Dubna DD helper reads `drum 10 zone 00`
// (controller 1 / dubdrum1) into memory 076000..077777; the harness must be
// able to load the full raw .bin (8-byte little-endian words, parity in the
// high byte) for the DD sentinel check at 0o175 to pass.
//
// +BIN=<path>  raw 256-zone image (or any prefix of it)
// +BANK=<n>    media bank: 0 = drum 1, 1 = drum 2
`timescale 1ns/1ps

module besm6_os_media_tb;
    localparam int ZONES      = 256;
    localparam int ZONE_WORDS = 1032;
    localparam int BANK_WORDS = ZONES * ZONE_WORDS;

    logic        clk = 1'b0;
    logic        rst = 1'b1;
    always #5 clk = ~clk;

    logic        req = 1'b0;
    logic        we = 1'b0;
    logic [1:0]  ctrl = 2'd0;
    logic [11:0] zone = 12'd0;
    logic [10:0] word = 11'd0;
    logic [47:0] wdata = 48'd0;
    logic [47:0] rdata;
    logic        ready;

    string bin_path;
    int    bank;
    int    base;

    besm6_os_media #(
        .ZONES(ZONES),
        .ZONE_WORDS(ZONE_WORDS)
    ) u_media (
        .clk(clk),
        .rst(rst),
        .req_i(req),
        .we_i(we),
        .ctrl_i(ctrl),
        .zone_i(zone),
        .word_i(word),
        .wdata_i(wdata),
        .rdata_o(rdata),
        .ready_o(ready)
    );

    initial begin
        bin_path = "";
        bank = 0;
        if (!$value$plusargs("BIN=%s", bin_path)) bin_path = "";
        if (!$value$plusargs("BANK=%d", bank)) bank = 0;
        base = bank * BANK_WORDS;

        repeat (3) @(posedge clk);
        rst <= 1'b0;
        u_media.load_bin(bank, bin_path);
        @(negedge clk);
        $display("MEDIA_TEST DONE bank=%0d z0w0=%h z0w1023=%h z28w1023=%h hdr0=%h",
                 bank,
                 u_media.mem[base + 0 * ZONE_WORDS + 8 + 0],
                 u_media.mem[base + 0 * ZONE_WORDS + 8 + 1023],
                 u_media.mem[base + 28 * ZONE_WORDS + 8 + 1023],
                 u_media.mem[base + 0 * ZONE_WORDS + 0]);
        $finish;
    end
endmodule
