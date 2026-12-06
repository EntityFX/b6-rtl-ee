  function automatic integer drum_bank(input logic [5:0] unit);
    // C# uses unit & 31 for the drum controller.  The RTL models 0..23.
    if ((unit & 6'h1F) < 6'd24)
      drum_bank = int'(unit & 6'h1F);
    else
      drum_bank = -1;
  endfunction

  // M[k] from the flat register image (15 bits per register, M0..M14).
  function automatic logic [47:0] m_at(input logic [224:0] flat,
                                       input integer index);
    // `m_flat_o` stores M1..M15 at bit 0; M0 is the constant zero.
    m_at = (index == 0) ? 48'd0 : 48'(flat[(index - 1)*15 +: 15]);
  endfunction
