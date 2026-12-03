# Peer review: «Проектирование БЭСМ-6 на ПЛИС»

**Manuscript:** `docs/paper-fpga-besm6.md` (preprint/project report, 03.12.2026,
~10.4k words, 7 figures, 7 tables, 35 refs).
**Review date:** 03.12.2026.
**Reviewers:** R1 — компьютерная архитектура и FPGA; R2 — верификация и
формальные методы; R3 — экспериментальная методология и измерения; R4 —
научное письмо, воспроизводимость и научная этика.
**Recommendation (meta):** **Major revision** before submission to a
journal/conference. The engineering content and honesty are strong; the main
problems are scope/title overreach, a composite performance claim, a
single-seed timing result, missing author metadata, and non-durable artifacts.

## 0. Summary of the submission

The paper describes a BESM-6 RTL implementation and three FPGA-oriented
profiles (A200T, Zynq-7020, Tang 138K), a paged MMU with SD-backed swapping,
a verification methodology (13/13 golden `.dub`, pipeline 13/13 on the
pre-FPU-split baseline, 7/13 on the 21.65 MHz branch, 359 tests, 36 formal
tasks), and two physical measurements: ECP5-85F post-route (7.65/18.37/21.65
MHz) and Sky130 HD mapped area (88,609 cells, 2,960 FF, 0.507 mm²). It also
compares per-operation latencies with two BESM-6 timing sources from
`besm6.net`.

**Strengths (all reviewers).**
- Explicit evidence labels (`verified` / `measured` / `estimate` /
  `not claimed`) and unusually candid non-claims.
- Clear separation of golden, pre-FPU-split pipeline, and the 21.65 MHz
  branch; the 7/13 caveat is stated repeatedly and correctly.
- Reproducible command lines, run roots, tool versions, and figure sources.
- The ECP5 and Sky130 measurements are real tool output, not fabricated.
- The pipeline and board figures are readable and consistent.

The review below is organized by reviewer; the meta-review lists required and
suggested revisions.

---

## R1 — Архитектура и FPGA

**Assessment.** The RTL/FPGA architecture is described competently, and the
three-profile strategy (all-in-BRAM, external SRAM, DDR3 seam) is sensible.
However, the manuscript’s framing and several architectural claims need
tightening.

**Major.**
1. **Title and scope overreach.** “Проектирование БЭСМ-6 на ПЛИС” and
   “Designing a BESM-6 on FPGA” imply an implemented FPGA design with fit
   and/or a board. The paper itself says fit/bitstream/board fmax are not
   claimed. Retitle to “RTL-архитектура и FPGA-профили БЭСМ-6” (or
   “FPGA-oriented RTL and measured ECP5 timing”) and state the scope in the
   first sentence of the abstract. A “what is implemented / what is measured /
   what is not” table should appear in §1 or §3.
2. **Related work is insufficient for a novelty claim.** §4.2 mentions
   MESM-6, SIMH and `besm6.net`, but there is no feature/performance
   comparison table (ISA coverage, supervisor/MMU/IRQ/debug, verification
   method, FPGA targets, frequency/area, license). The “combination is the
   contribution” claim (§4.3) is plausible but not demonstrated. Add a
   comparison table and, if possible, a short quantitative comparison with
   MESM-6 (features and available frequency/utilization), with a clear
   “data from the cited project, not independently measured” note.
3. **16 vs 15 index registers.** §4.1 says “16 индексных регистров M0..M15,
   из которых M0 — константа нуль”. If M0 is hardwired zero, the machine has
   15 usable index registers; the historical sources usually say 15. Rewrite
   as “16-регистровое поле, M0=0, 15 используемых” and align with
   `docs/isa.md`.
4. **Paged-MMU virtual address space.** The paged MMU uses 1024-word pages
   and 32 virtual pages (32K VA), while the historical table had 512 entries
   over 64-word pages. The paper justifies the granularity, but does not
   discuss the reduction from 512 to 32 virtual pages or the absence of a
   512K virtual extension. Add a short “historical vs chosen” table
   (page size, entries, VA space, PA space, TLB/walk, protection) and state
   explicitly that this is a functional mechanism, not a compatible OS MMU.
5. **“Verified” in the FPGA profile table is ambiguous.** Table 1 says
   “verified (RTL/smoke); fit not claimed”. A reader can read “verified” as
   “placed”. Replace with “elaborated + directed smoke” and add a separate
   “fit/utilization: not claimed” column. The capacity arithmetic (6.29 Mb
   vs 13.1/4.9/6.12 Mb) should be labelled “arithmetic, not fit” in the
   table itself, not only in the caption.
6. **128K on Zynq/Tang is a seam, not a working memory.** The paper says
   external SRAM/DDR3 seam, but the DDR3 bridge is a placeholder and the
   external SRAM requires a daughterboard. Add a per-profile “what is
   actually exercised in simulation” column (e.g., 128K external SRAM
   adapter elaborated, DDR3 seam never ready).
7. **Cost/benefit of the two optimizations is scattered.** 2-stage FPU and
   index-order FIFO are described well, but there is no single table
   comparing fmax, CPI delta, LUT/FF, and the accepted trade-off. Add a
   “optimization ledger” table (baseline → 2-stage FPU → FIFO retime) with
   measured/estimated labels.

**Minor.**
- §5.3 says the FIFO entry is 65 bits; the current index-order FIFO stores
  data in fixed slots and compacts indices. Explain the 65-bit logical entry
  vs physical storage, otherwise the figure and text look inconsistent.
- §5.5: `besm6_mmu` has 64 entries but only 0..31 are addressable; state
  whether this is intentional or a historical artefact.
- §6.3: “inferred 48-bit B-SRAM/BRAM” — on ECP5/Artix the inference is not
  proven; the paper says “inferred”, but add “no mapped BRAM inference
  verified” to avoid overreading.
- §9.7: “77 МГц не реалистичны” is categorical; soften to “not demonstrated;
  would require a different microarchitecture/device”.

---

## R2 — Верификация и формальные методы

**Assessment.** The verification section is the strongest part of the paper:
the golden differential gate, the distinction between the pre-FPU-split and
21.65 MHz branches, lockstep, formal tasks and negative controls are all
clearly presented. The main issue is that the headline frequency is not
backed by the full functional gate, and the independence of the oracle is
asserted rather than analyzed.

**Major.**
1. **The 21.65 MHz result has only 7/13 hosted `.dub`.** The paper is honest,
   but the abstract still pairs 21.65 MHz with “≈7.7 MIPS” and the title says
   “measured results”. Either (a) complete the five missing jobs and report
   13/13 on the branch, or (b) demote 21.65 MHz to “experimental, partially
   verified” and remove the composite MIPS from the abstract. Do not combine
   a frequency from one branch with a CPI from another as a headline result.
2. **Oracle independence.** The C# `besm6.net` reference is the same
   implementation lineage used to design the RTL; a common-mode error is
   possible. The paper mentions this in §7.1, but a scientific reader needs
   more: a comparison with a second oracle (SIMH or historical test suites),
   or a mutation/negative-control analysis that quantifies what the
   differential test would miss. Add a “verification independence” paragraph
   and, if possible, a small SIMH cross-check.
3. **M1..M15 are not in the PASS criteria.** §7.1 says M1..M15 differences
   produce a warning but are not mandatory. This is a significant gap for a
   machine whose index registers are architectural. Justify why (e.g.,
   known C# vs RTL representation) and add a sensitivity: how many `.dub`
   would fail if M1..M15 were mandatory? If the answer is “none”, say so.
4. **Formal 2 UNKNOWN and no coverage closure.** The paper says this, but the
   formal section needs a table of assumptions, bounds, and “what is not
   proven” (already partly in §7.4). Add a “formal evidence matrix” with
   property, bound, result, and assumption. The 36-task count is not a
   coverage metric; state this explicitly.
5. **Paged MMU is directed-only.** 147 checks are good, but no formal
   properties and no end-to-end swap with a real handler. The paper says
   “mechanism without policy”; make this a separate contribution/limitation
   and add a test that exercises E70 swap with a synthetic handler (even in
   simulation), or state clearly that only PTE/fault mechanics are tested.
6. **359 tests are not 359 equivalence tests.** Separate “equivalence
   (differential/lockstep)” from “elaboration/smoke/unit” counts. A reader
   can overread “359 tests” as coverage. Add a table with test categories.

**Minor.**
- The `.dub` PASS criteria mention “state, memory, output”; specify whether
  `c_active`, `M23/M26/M27`, and supervisor state are included.
- `b/hello` is reported on the previous 2-stage FPU + old FIFO; clarify
  whether it is part of the 7/13 or an extra data point.
- The negative controls are good; add a mutation kill rate or a coverage
  metric if available.

---

## R3 — Экспериментальная методология и измерения

**Assessment.** The measurement protocol is described in unusual detail
(tool versions, OOC harness, Liberty SHA, run roots), which is commendable.
The main methodological weaknesses are the single-seed 21.65 MHz result, the
composite MIPS, and the lack of durable artifacts.

**Major.**
1. **Single seed for 21.65 MHz.** The baseline has seed 2; the 2-stage FPU
   and index-order FIFO results are seed 1 only. P&R fmax is seed-sensitive.
   Report seed 2 (and ideally seed 3) for 18.37 and 21.65 MHz, or state
   explicitly “single seed; not a distribution” in the abstract/table. The
   claim “2.83×” should be accompanied by the seed spread.
2. **Legacy ABC / OOC harness.** The result is a lower-bound/flow-specific
   number, not a system fmax. The paper says this, but the title/abstract
   should not say “fmax” without the qualifier. Add a “measurement protocol”
   box: device, package, tool, ABC mode, harness, clock constraint, seed,
   I/O, and what is not modeled.
3. **Sky130 area is one ABC pass without area recovery.** The number is
   conservative but not a PPA. Add a sensitivity (default ABC vs reduced
   script) or explicitly call it “upper bound on area” / “conservative
   mapping”. Clarify that SRAM, I/O, power and timing are excluded; the
   discussion compares 0.507 mm² to “full machine” — keep that comparison
   explicitly “logic only”.
4. **Composite MIPS.** `21.65 MHz × CPI 2.776` mixes the new branch’s
   frequency with the old baseline’s CPI. The paper labels it “composite”,
   but the abstract and conclusion still present ≈7.7 MIPS as a result. Move
   it to a clearly marked “illustrative” table and state: “no single
   configuration has both measured fmax and measured CPI on all 13
   programs”. The headline result should be “frequency measured; CPI on the
   branch not measured”.
5. **Historical latency comparison.** Two sources (`Besm6Timing.cs` and the
   historical table) give different cycles; the paper separates them, but
   the ratios (13–21×, 2.5–2.8×) are sensitive to min/avg/max and to
   whether one uses УУ or АУ. Use a single primary source for the main
   claim, present the other as sensitivity, and avoid a single “×” headline.
   Also, our “cycles” are RTL/FSM latencies, not STA; the table says so, but
   the abstract should not imply a hardware latency comparison.
6. **No uncertainty/confidence intervals.** CPI is deterministic on a given
   trace, but fmax and area have flow/seed variation. Add a short
   “uncertainty” paragraph: what is deterministic, what is seed-dependent,
   what is a lower/upper bound.
7. **Run roots are in `%TEMP%`.** A scientific paper needs durable artifacts:
   repository commit, artifact bundle with SHA-256, and a DOI/Zenodo/OSF
   deposit. `%TEMP%` paths are ephemeral and cannot be reproduced after a
   reboot. Replace or supplement run roots with archived artifacts and
   checksums.

**Minor.**
- Table 4 mixes baseline core-only LUT with harness LUT; keep the footnote,
  but consider a separate core-only vs harness table.
- State whether `nextpnr` timing includes clock tree/routing and whether
  `--freq 25` is a constraint or a report.
- Clarify the Liberty corner (`tt_025C_1v80`) and that no other corners were
  run.

---

## R4 — Научное письмо, воспроизводимость, этика

**Assessment.** The paper is well structured and unusually honest, but it is
not yet in a submittable scientific form: no named author/affiliation, a
very long abstract, internal references dominating the bibliography, and
non-durable artifacts.

**Major.**
1. **Author metadata.** “Проект b6-rtl-ee” is not an author. Add a named
   author (or an explicit placeholder `<ФИО>`), affiliation, contact email,
   and ORCID if available. For a preprint, at least a corresponding author
   and a note that the work is a project report. Do not invent a journal or
   DOI.
2. **Abstract length/structure.** The abstract is two very long paragraphs
   (~450 words) and mixes architecture, verification, frequency, area and
   latency. Restructure into background (1–2 sentences), methods, results
   (with labels), and limitations; target 250–300 words. Remove the
   composite MIPS from the abstract or label it “illustrative only”.
3. **Title/scope.** As R1: the title implies a physical FPGA design. Retitle
   to “RTL-архитектура и FPGA-профили БЭСМ-6: верификация и измеренные
   результаты” or similar, and state “RTL-прототип, не fit/bitstream” in the
   first sentence.
4. **Figures are not referenced in the text.** The paper has 7 figures but
   the body rarely says “рис. N”; add explicit references and a short
   paragraph per figure. Check table references and numbering.
5. **Internal references dominate.** References [14]–[33] are repository
   files/self-citations; a journal reviewer will object. Move internal
   artifacts to a “Data availability” section, keep primary literature in
   the bibliography, and consolidate `besm6.net` [13]/[34]/[35] into one or
   two entries.
6. **Negative claim and novelty.** “Прямых публикаций … авторам неизвестно”
   should be “to the best of our knowledge, as of <date>, using <search
   strategy>”; the novelty claim needs the related-work table (R1).
7. **“77 МГц не реалистичны”.** Soften to “not demonstrated; would require a
   different microarchitecture and/or device”.
8. **Data availability.** Add a “Data and artifacts” section: repository
   commit, artifact bundle, SHA-256 of logs/netlists/Liberty, and a
   DOI/Zenodo/OSF deposit. State what cannot be reproduced (Vivado/Gowin,
   ASIC STA, real SD, native boot).
9. **English abstract.** Proofread for consistency (British vs American
   spelling, “parameterised/parameterized”, “flip-flops”, “0.507 mm²”).
   The Russian text uses “мм²”; ensure the encoding is correct in the
   published PDF.
10. **Claims vs evidence.** Add a compact table “claim → evidence → level →
    what would falsify it”. This is the best way to make the honesty of the
    paper visible to a reviewer.

**Minor.**
- The title says “измеренные результаты”, but the only measured targets are
  ECP5 and Sky130; say so in the subtitle.
- The paper uses “SoC” for an RTL top without a chip; define “SoC” as
  “RTL system-on-chip top” once.
- Check the “16 index registers” vs “15” (R1) and the “80 codes / 50
  instructions” wording; both are correct but easy to misread.
- Add a one-paragraph “Reproducibility statement” at the end of §11.

---

## Meta-review

**Decision: Major revision.** The manuscript has a solid engineering core,
real measurements, and an exemplary honesty about limits. It is not yet a
scientific article: the title/abstract overclaim, the headline performance is
a composite of two branches, the 21.65 MHz result is single-seed and 7/13
verified, and the artifact/author metadata are incomplete.

### Required revisions (must fix before submission)

- **M1. Scope/title.** Retitle to RTL/FPGA profiles and state “no fit,
  bitstream, board-level fmax” in the first sentence. Add a “what is
  implemented / measured / not claimed” table.
- **M2. Author metadata.** Named author/placeholder, affiliation, contact,
  ORCID; no invented journal/DOI.
- **M3. Structured abstract** (≤300 words), no composite MIPS headline.
- **M4. Related-work comparison table** (MESM-6, SIMH, besm6.net, other
  BESM-6 FPGA work) and a precise novelty statement.
- **M5. 15 vs 16 index registers** and a “historical vs chosen MMU” table.
- **M6. 21.65 MHz status.** Either complete 13/13 on the branch or demote it
  to “experimental, 7/13”; do not combine its frequency with the old CPI.
- **M7. ECP5 seed/flow sensitivity.** Seed 2 (and ideally 3) for 18.37/21.65,
  or an explicit single-seed limitation; measurement-protocol box.
- **M8. Sky130 area protocol.** Area-only, no PPA; sensitivity or explicit
  conservative bound; SRAM/I/O/power/timing excluded.
- **M9. Historical comparison.** One primary source for the main claim, the
  other as sensitivity; avoid single “×” headlines; separate УУ/АУ.
- **M10. Durable artifacts.** Commit + artifact bundle + SHA-256 +
  DOI/Zenodo/OSF; replace `%TEMP%` run roots.
- **M11. Figures/tables in text.** Add “рис. N” references and a paragraph
  per figure; check numbering.
- **M12. Claims vs evidence table** and a “what would falsify” paragraph.

### Suggested revisions

- S1. Related work: add a short quantitative comparison with MESM-6 if data
  are available.
- S2. Add a verification-independence paragraph and, if possible, a SIMH
  cross-check.
- S3. Separate test categories (equivalence vs elaboration/smoke).
- S4. Add a paged-MMU end-to-end swap test with a synthetic handler or state
  the gap more prominently.
- S5. Consolidate internal references; move artifacts to Data Availability.
- S6. Soften “77 МГц не реалистичны”.
- S7. Add an optimization-ledger table (fmax/CPI/LUT/FF).
- S8. Add a cost/benefit note for 6 B/word SD and page cache.
- S9. Proofread English abstract and unify spelling.
- S10. Add a “reproducibility statement” at the end of §11.

### Questions to the authors

1. Can seed 2/3 for the 21.65 MHz result be provided? If not, what is the
   expected seed spread?
2. Will the five missing pipeline `.dub` jobs be completed? If yes, when?
3. Is a second oracle (SIMH/historical tests) feasible for a subset?
4. What is the area with the default ABC area-recovery script, and why was
   the reduced script chosen?
5. Who is the author/affiliation/contact for the preprint?
6. Where will the artifact bundle and logs be deposited (DOI/Zenodo/OSF)?
7. Which historical timing source should be primary for the comparison?
8. Is the 32-entry virtual page table a deliberate limitation or a bug?
9. Are there plans for Vivado/Gowin fit and board-level STA?
10. What exactly is claimed as “new” relative to MESM-6 and other BESM-6
    FPGA work?

---

## Review checklist for the revision

- [ ] Title/abstract match the evidence (RTL/FPGA profiles, no chip claim).
- [ ] Author metadata and preprint note are present.
- [ ] Abstract ≤300 words, structured, no composite MIPS headline.
- [ ] Related-work table and precise novelty statement.
- [ ] 15/16 index-register wording fixed.
- [ ] Historical vs chosen MMU table.
- [ ] 21.65 MHz branch status (13/13 or 7/13) is unambiguous.
- [ ] ECP5 seed/flow sensitivity or explicit limitation.
- [ ] Sky130 area-only protocol and no PPA claim.
- [ ] Historical comparison uses one primary source + sensitivity.
- [ ] Durable artifacts with checksums/DOI.
- [ ] Figures/tables referenced in the text.
- [ ] Claims/evidence table and falsifiability paragraph.
- [ ] Internal refs moved to data availability; primary refs consolidate.
- [ ] English abstract proofread.
