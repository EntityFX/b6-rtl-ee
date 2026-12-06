  function automatic logic [ROW_W-1:0] next_top(input logic [ROW_W-1:0] t);
    next_top = (t == ROW_W'(PAGE_ROWS - 1)) ? {ROW_W{1'b0}} : (t + ROW_W'(1));
  endfunction

  function automatic logic [ROW_W-1:0] phys_row(input logic [ROW_W-1:0] t,
                                                input logic [ROW_W-1:0] logical_row);
    automatic logic [ROW_SUM_W-1:0] s;
    s = {1'b0, t} + {1'b0, logical_row};
    if (s >= ROW_SUM_W'(PAGE_ROWS))
      s = s - ROW_SUM_W'(PAGE_ROWS);
    phys_row = s[ROW_W-1:0];
  endfunction

  function automatic logic [PAGE_ADDR_W-1:0] page_addr(input logic [ROW_W-1:0] t,
                                                       input logic [ROW_W-1:0] logical_row,
                                                       input logic [COL_W-1:0] col);
    page_addr = PAGE_ADDR_W'(phys_row(t, logical_row) * PAGE_COLS + col);
  endfunction

  // ACPU history ring helpers.  `top0` is the oldest row of the newest
  // window; `view` moves the displayed window back through retained history.
  function automatic logic [ACPU_ROW_W-1:0] acpu_next_top(
      input logic [ACPU_ROW_W-1:0] t);
    acpu_next_top = (t == ACPU_ROW_W'(ACPU_ROWS - 1))
                    ? {ACPU_ROW_W{1'b0}} : (t + ACPU_ROW_W'(1));
  endfunction

  function automatic logic [ACPU_ROW_W-1:0] acpu_row_add(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ROW_W:0] d);
    automatic logic [ACPU_ROW_W:0] s;
    s = {1'b0, t} + {1'b0, d};
    if (s >= (ACPU_ROW_W+1)'(ACPU_ROWS))
      s = s - (ACPU_ROW_W+1)'(ACPU_ROWS);
    acpu_row_add = s[ACPU_ROW_W-1:0];
  endfunction

  function automatic logic [ACPU_ROW_W-1:0] acpu_view_top(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ACPU_ROW_W-1:0] view);
    automatic logic [ACPU_ROW_W:0] s;
    if (t >= view)
      s = {1'b0, t} - {1'b0, view};
    else
      s = {1'b0, t} + (ACPU_ROW_W+1)'(ACPU_ROWS) - {1'b0, view};
    acpu_view_top = s[ACPU_ROW_W-1:0];
  endfunction

  function automatic logic [ACPU_ROW_W-1:0] acpu_phys_row(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ACPU_ROW_W-1:0] view,
      input logic [ROW_W-1:0] logical_row);
    acpu_phys_row = acpu_row_add(acpu_view_top(t, view),
                                 {1'b0, logical_row});
  endfunction

  function automatic logic [ACPU_ADDR_W-1:0] acpu_addr(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ACPU_ROW_W-1:0] view,
      input logic [ROW_W-1:0] logical_row,
      input logic [COL_W-1:0] col);
    acpu_addr = ACPU_ADDR_W'(acpu_phys_row(t, view, logical_row) *
                             PAGE_COLS + col);
  endfunction

  function automatic logic [ROW_W-1:0] cphys_row(input logic [ROW_W-1:0] t,
                                                 input logic [ROW_W-1:0] logical_row);
    automatic logic [ROW_SUM_W-1:0] s;
    s = {1'b0, t} + {1'b0, logical_row};
    if (s >= ROW_SUM_W'(CPAGE_ROWS))
      s = s - ROW_SUM_W'(CPAGE_ROWS);
    cphys_row = s[ROW_W-1:0];
  endfunction

  function automatic logic [CPAGE_ADDR_W-1:0] cpage_addr(input logic [ROW_W-1:0] t,
                                                         input logic [ROW_W-1:0] logical_row,
                                                         input logic [COL_W-1:0] col);
    cpage_addr = CPAGE_ADDR_W'(cphys_row(t, logical_row) * CPAGE_COLS + col);
  endfunction

  function automatic logic [ROW_W-1:0] cnext_top(input logic [ROW_W-1:0] t);
    cnext_top = (t == ROW_W'(CPAGE_ROWS - 1)) ? {ROW_W{1'b0}} : (t + ROW_W'(1));
  endfunction
