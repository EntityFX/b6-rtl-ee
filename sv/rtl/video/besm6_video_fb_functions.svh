  function automatic logic [FB_STORE_W-1:0] fb_store(input logic [15:0] w);
    fb_store = {w[15], w[14], w[9:8], w[7:0]};
  endfunction
  function automatic logic [15:0] fb_load(input logic [FB_STORE_W-1:0] s);
    fb_load = {s[11], s[10], 4'b0, s[9:8], s[7:0]};
  endfunction
