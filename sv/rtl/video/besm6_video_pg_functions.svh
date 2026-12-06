  function automatic logic [PG_STORE_W-1:0] pg_store(input logic [23:0] w);
    pg_store = {w[23:16], w[9:8], w[7:0]};
  endfunction
  function automatic logic [23:0] pg_load(input logic [PG_STORE_W-1:0] s);
    pg_load = {s[17:10], 6'b0, s[9:8], s[7:0]};
  endfunction
