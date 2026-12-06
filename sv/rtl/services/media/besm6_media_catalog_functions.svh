  function automatic logic [SLOT_W-1:0] slot_of(
      input logic [32*SLOT_W-1:0] slots,
      input logic [4:0] idx);
    slot_of = slots[idx * SLOT_W +: SLOT_W];
  endfunction

  function automatic logic [8:0] zones_of(input logic [32*9-1:0] zones,
                                         input logic [4:0] idx);
    zones_of = zones[idx * 9 +: 9];
  endfunction

  function automatic logic [47:0] id_of(input logic [1535:0] ids,
                                       input logic [4:0] idx);
    id_of = ids[idx * 48 +: 48];
  endfunction

  function automatic logic [SEQ_W-1:0] seq_of(
      input logic [32*SEQ_W-1:0] seqs,
      input logic [4:0] idx);
    seq_of = seqs[idx * SEQ_W +: SEQ_W];
  endfunction
