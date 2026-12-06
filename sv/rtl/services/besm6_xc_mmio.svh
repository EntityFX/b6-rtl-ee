  // -------------------------------------------------------------------------
  // *77 guest MMIO request.  A write/read holds the latched address and the
  // write data until the bridge completes.  Set-address issues no bus request.
  // -------------------------------------------------------------------------
  always_comb begin
    mmio_req_o   = 1'b0;
    mmio_write_o = 1'b0;
    mmio_addr_o  = mmio_addr_q;
    mmio_wdata_o = a_q;
    mmio_be_o    = 6'h3F;
    mmio_size_o  = 2'b00;
    if (state_q == W_MMIO) begin
      case (ea_q[3:0])
        MMIO_WRITE: begin
          mmio_req_o   = 1'b1;
          mmio_write_o = 1'b1;
        end
        MMIO_READ: begin
          mmio_req_o   = 1'b1;
          mmio_write_o = 1'b0;
        end
        default: ;
      endcase
    end
  end

