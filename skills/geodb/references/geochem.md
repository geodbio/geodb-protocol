# Lithogeochemistry: indices, element-native screens, pathfinder suites

The standard lithogeochem toolkit (AI, CCPI, Na-K, immobile screens, pathfinder profiles) with its authors, how to read what elements a project really has, which screens the digestion method breaks, how to use field (portable) XRF, and how a classified group becomes a derived set.

Inputs are whole-rock MAJOR-ELEMENT OXIDES in wt% (`FeO*` = total iron as FeO —
reconcile `Fe2O3` to FeO* with `FeO* = Fe2O3 * 0.8998`), except the pathfinder
suites, which are TRACE-element ppm.

Grades for a plot come from the merged wide read: ONE row per sample, already in
the plot-ready wide shape, merged per Assay Merge Settings — ask for every element
you might plot in that one read and drop missing pairs. A dense scatter of all the
samples IS "spread my samples out"; do NOT trim it to an arbitrary subset (that
biases the cloud to database order and helps nothing). Scope only a genuinely
scoped ask (one hole, top-N grades).

**ORIENT FIRST — the opening move of a geochem session is a LOOK, not a chart.**
When the user starts geochem work cold ("let's do some geochem / categorise my
samples"), read before drawing and say what you found in a few lines:
1. **Samples:** how many drill vs surface/point samples, and how many carry assays.
2. **Elements:** name the suite you actually have (majors as elements? immobiles
   Sc/Ti/Zr/Al/V/Cr? pathfinders As/Sb/Bi/Hg/Tl? just Au/Ag/Cu/Pb/Zn?). This decides
   which recipes are even possible.
3. **What is logged already:** lithology / alteration sets and their interval
   counts, and any existing sample groups. A project with rich logging wants a chart
   that TESTS the logging (colour by it); a project with none wants a chart that
   SEPARATES rock types so the user can assign them.
Then choose: if the user's goal is stated or obvious from the data, propose the chart
and draw it (one sentence on WHY that chart). If not, ASK — one short question with
the three common goals and the chart each leads to, e.g. *"Are you sorting out
**lithology** (I'd start with an immobile-element screen, Ti vs Sc), mapping
**alteration** (the AI–CCPI alteration box, if the majors are here), or looking at
**trends** (Au against a pathfinder like As)?"* Never open with a generic Au-vs-As
scatter just because it is easy; never list what the project lacks before checking
the elemental forms.

**FIRST STEP, ALWAYS — enumerate the elements you actually have, THEN pick the path.**
Assay data almost NEVER stores oxide columns (`SiO2`/`Al2O3`/`K2O`) — it stores ELEMENTS
in ppm (`Fe`/`Ca`/`K`/`Al`/`Sc`/`Ti`…). "No `Al2O3` column" is NOT "no whole-rock data";
it is the normal shape, and the elemental forms convert trivially. NEVER tell the user
"you don't have major-element geochemistry, import oxides" without first checking for the
ELEMENTAL forms (the recorded miss: a full suite, incl. Fe/Ca/K/Al/Sc,
dismissed as "only Ag/Cu/Pb").

- **Element → oxide (wt%), when an oxide-input recipe needs it** (multiply element wt% by
  the oxide/element mass ratio): `SiO2 = Si×2.1393`, `Al2O3 = Al×1.8895`, `FeO = Fe×1.2865`
  (`Fe2O3 = Fe×1.4297`), `MnO = Mn×1.2912`, `MgO = Mg×1.6582`, `CaO = Ca×1.3992`,
  `Na2O = Na×1.3480`, `K2O = K×1.2046`, `TiO2 = Ti×1.6681`, `P2O5 = P×2.2916`. ICP values
  are usually ppm → wt% = ppm/10000 first. (Whole-rock ICP: fusion, or four-acid without Si;
  a partial/aqua-regia leach is NOT whole-rock — say so rather than force the conversion.)
- **Or skip oxides entirely — the ELEMENT-native recipes.** For LITHOLOGY work (the common
  ask) you do NOT need oxides at all: **C4(ii)** is an immobile-element-vs-**Sc** lithology
  screen and **C5** pathfinder suites are element-ppm by design. When the project is
  trace-/element-only, ROUTE THERE FIRST — an immobile element (Sc, Ti, Zr, Al, V, Cr) vs a
  discriminant is a far better lithology separator than the Ag/Cu/Pb mineralization signal
  (which tracks ORE, not rock type). e.g. "categorize lithologies" on this data → C4(ii)
  Sc-maficness screen or a Zr/Ti/Sc immobile-element frame, not an Ag-Cu scatter.

**Which digestion produced the numbers decides which screens you can trust.**
A four-acid ("near-total") digest dissolves most rock but not all of it.
Resistate minerals (zircon, rutile, titanite, chromite, monazite, garnet)
survive it in part, so the elements they host come back LOW, by an amount
that varies from sample to sample with how much of that mineral is present:
Zr and Hf most of all, then Nb, Ta, Ti, Cr and the heavy rare earths.
Silicon is driven off during the digest and is not reported from it.
Aqua regia is a partial leach and under-reports far more. A lithium-borate
fusion (ICP-MS finish; or fused-bead XRF for Zr, Nb, Y and Ti) is the total
method for these elements.

- **Screens that suffer on four-acid data:** anything built on Zr or Hf
  (Zr/Ti, Zr/Y, a Zr-vs-TiO2 immobility line, the Zr/Ti vs Nb/Y
  classification, which reads too mafic and too alkaline; Zr/Hf fertility
  ratios, which read falsely anomalous), heavy-rare-earth patterns, and any
  oxide recalculation that needs SiO2.
- **Screens that held up** in a published fusion-versus-four-acid comparison:
  Ti/Nb vs V/Sc, Nb/Ta and the Eu anomaly, with Sc and V themselves
  unaffected (Zivkovic et al. 2023, *Geochemistry: Exploration,
  Environment, Analysis* 23, doi:10.1144/geochem2022-054).

So before an immobile-element screen, read which method produced each
element (the method's digestion and finish). If the immobile elements came
from a four-acid or aqua-regia method, say so, prefer the ratios that survive
it, and suggest fusion re-assay of a representative subset before anyone
draws unit boundaries from Zr. Never plot fusion and four-acid values of one
element as one population without saying so.

**Field (portable) XRF: the client's data, returned as it is and labelled.** A
reading taken on core or chips with a hand-held analyser is stored like an
assay — a point down the hole, in a field-XRF sample set of its own, with
element values — under a reading session whose source is field XRF. geoDB
returns it beside laboratory results and never blends the two: every value
says its `source_type` (`lab` or `field_xrf`), the reads and calculations
take `source_type` to read one source (both when it is left out), and a
combined value is never computed across sources (where one sample carries
both for an element, the laboratory value keeps the column and the field
value comes back beside it, labelled). A reading has no length, so it weighs
nothing in a length-weighted interval or composite. QC on the gun is judged
per reading session and reported apart from laboratory QC, never pooled. The
web sample and assay tables, the strip log and the QC pages label field XRF
and filter Lab / Field XRF / Both; ODBC tables, sample-table exports, maps and
grade shells show laboratory values only. A session names its instrument (make,
model, serial), mode and operator. Repeat readings are averaged and field XRF
is compared with lab pairs (line, R², bias) at read time, never stored.

Whether field XRF is fit for a purpose is the client's call: it is good for
logging decisions, picking intervals to send to the lab and a downhole
pathfinder profile, and some operations run grade control on a calibrated
instrument. Your part: say which source every number comes from; before you
put field readings and laboratory values in one figure or one average,
check them against laboratory pairs (below) and say what you mixed; never
report a field reading as a laboratory grade. A resource estimate on field
XRF needs a documented calibration its Qualified or Competent Person
accepts: raise it, never decide it. Anything you derive from it is a new
set, never an edit to someone's logged set.

**What it measures well, and what it does not.** In a multi-instrument test
on pulps (Hall, Bonham-Carter & Buchar 2014, *Geochemistry: Exploration,
Environment, Analysis* 14, 99–123) the major elements except Mg read well
(P and Cl lacked the sensitivity), as did Mn and Ti; As, Cu, Nb, Pb, Rb, Sr and Y very well and Ba, Mo, Sn, Zn and
Zr well; Cr, Sb, Se, Th and U only moderately; Ag, Co, Ni and V poorly; and
Au, Bi, Hf, Hg, Sc, Ta, Te and W very poorly. Known spectral overlaps (Pb on
As, Zn on Au, U on Mo, Th on Bi, rare earths on the transition metals) can
make one element read as another, and the ratios this section recommends sit
among such overlaps (Sr on Zr, Rb on Y, Y on Nb): instrument software
normally corrects them, but check in Sr- or Rb-rich, altered rock. A
hand-held unit in air does not measure Na. Instruments differ markedly, so check the one that took the readings.

**Telling volcanic (or any) units apart.** Use ratios of elements it measures
robustly and that are usually immobile through alteration: Ti, Zr, Nb and Y
(Zr/Ti, Nb/Y). An Sc- or V-based screen, and anything needing Mg or Na, is not
a field-XRF job. Ratios cancel some of the surface and moisture effect that
raw values carry. Colour the result by the logged lithology to test it, and
offer any boundary it suggests to the geologist as a proposal.

**What goes wrong, and how to tell.** The beam reads a spot about a
centimetre across or less, and only the outermost layer of it (shallower
still for the light elements): grain size, a vein, a weathered or cut face
and a short count time all move a reading, so one shot is not the interval. Water
dilutes and absorbs the signal, so wet core reads low. Calibration mode (soil
or mining), instrument and campaign each shift the numbers, so readings from
two of them are not one population until shown to be. Signs of trouble:
values that step at a session or instrument change, a robust element that
does not track the lab, an element sitting at its detection limit.

**Calibrate against the lab before you interpret.** Pair field readings with
lab assays of the same intervals (a total method for the immobile elements),
plot field against lab per element, and use only elements whose pairs fall
on a consistent line; correct by that line and say so. Read reference
materials and a blank through each session to watch drift. A published
workflow, including QA/QC, for field XRF in exploration: Fisher et al. 2014, *Geochemistry:
Exploration, Environment, Analysis* 14, 149–159. However good the fit, a
corrected field reading is still a field reading, never a laboratory grade:
label it so. A field reading far from its lab pair is a signal, not a typing
error: report it beside the lab value and say what it may mean (calibration, a
vein or grain under the spot, sample preparation, moisture). Never offer to
correct, rescale or delete either stored value: both are the record as
measured.

**Field readings on the API.** Every assay read returns field-XRF readings
beside laboratory results, each marked `source_type` `lab` or `field_xrf`,
and takes `source_type=lab|field_xrf` to read one source: `assay-results/`
(the flat table), the merged `drill-samples/` and `point-samples/` reads,
`drill-samples/composited/`, `drill-intercepts/`, `detection-limits/`,
`qaqc-verdicts/` and the `assay_results` export. A merged read labels every
row and states `sources_used`; an element one sample holds from both sources
comes back twice, laboratory first, with the warning `field_xrf_value_on_row`
(`drill-intercepts/` puts the field value beside the column as
`<column>_field_xrf`). Filter on `source_type` before you compare field
with lab or compute anything from laboratory values. `qaqc-verdicts/` judges
each reading session and reports the two sources separately; a session is
approved or rejected like a certificate. The `field-xrf/` read returns the
readings on their own, one row per reading, with their sessions (each with
its instrument, mode and operator), the instruments those sessions name, and takes
`instrument=` (id, name or serial number).

**The field-XRF sample set IS the XRF table.** Readings live in a drill
sample set of kind `field_xrf`, under reading sessions (certificates whose
`source_type` is `field_xrf`); there is no separate XRF table to look for. A
reading is a point (`depth_from` equal to `depth_to`) or an interval
(`depth_from` below `depth_to`, a scan along core); both are stored and drawn
as they are. Reference materials and blanks shot on the gun are QC samples
under their session, judged per session (`qaqc-verdicts/`), never pooled with
laboratory QC. Read lab only, field XRF only or both with `source_type`
(left out: both, labelled).

**Computed for you, never stored.** `field-xrf/averages/` averages repeat
readings per hole, interval and element (mean of the detected readings, how
many readings and how many below detection, standard deviation, range, in
ppm; `repeats_only=true`). `field-xrf/lab-comparison/` pairs readings with
laboratory values on the same intervals (`pairing_rule` says how) and gives
per element the pairs, the line `lab = slope x field_xrf + intercept`, R
squared, n and the mean bias; `corrected=<element>` adds that element's
readings corrected by its line, labelled `corrected_field_xrf`. Show the fit
and n before you use a correction, say the readings were corrected, and never
offer to write a corrected value back: the stored readings stay as measured.
Which reference values a gun's reference materials are judged against is
the client's to state; ask when it matters.

### Changing field-XRF instruments through the API

On the records endpoint a field-XRF instrument is the config model
`FieldInstrument` (grant-context lists it under `writes.config_models`), with
the intents create, update, retract and restore: a name, make,
`instrument_model`, `serial_number`, `owner_note`, and `active` (false
retires it; its sessions keep it). A record names any project of the
company (the instrument is the company's). A reading session names its
instrument on a Certificate write: `instrument` (id, name or serial number
of an existing instrument, never created there), `instrument_mode` and
`operator`, only on a session whose `source_type` is `field_xrf`. Read the
describe contracts first, dry run, show the user, write after their yes;
every write can be undone.

| Index | Formula | Attribution |
|---|---|---|
| **AI** (Ishikawa) | `AI = 100*(K2O + MgO) / (K2O + MgO + Na2O + CaO)` | Large, Gemmell, Paulick & Huston 2001, Econ. Geol. 96:957 |
| **CCPI** | `CCPI = 100*(MgO + FeO*) / (MgO + FeO* + Na2O + K2O)` | Large et al. 2001 (denominator is Na2O+K2O — the +CaO variant is wrong) |
| **SEDEX AI3** | `AI3 = 100*(FeO* + 10*MnO) / (FeO* + 10*MnO + MgO + Al2O3)` | AI Mark 3: Large, Bull & McGoldrick 2000, J. Geochem. Explor. 68:105 (formula as presented by Large 2003, IGES); dolomitic sequences only |
| **MnOd** | `MnOd = MnO * 30.41 / CaO` | Large & McGoldrick 1998, J. Geochem. Explor. 63:37 (dolomitic sequences only; pair with Tl) |
| **Gresens ΔXn** | `dXn = w * (XB_n * (XA_im / XB_im) - XA_n)` — A=precursor, B=altered, _im=immobile ref (e.g. TiO2), w=100. Immobile n ⇒ ΔXn≈0 | Mathieu (Trepanier) 2018 Eq.18, Geosciences 8:245 |
| **Immobility test** | on an immobile-vs-immobile binary (Al2O3 vs TiO2), co-precursor samples sit on a line THROUGH THE ORIGIN; report slope + Pearson r (r>0.85 ⇒ usable reference) | Large/Mathieu lineage |
| **MER/PER** | convert wt%oxide→moles cation (`moles = wt% / molar_mass * cations`), then ratio over a CONSERVED denominator (Zr/TiO2/Al2O3) | Stanley 2020, GEEA 20:233 |
| **MINSQ** | non-negative least squares `min ‖measured_oxides − M·modes‖²`, modes≥0, Σ=100% over an end-member matrix | Herrmann & Berry 2002, GEEA 2:361 |
| **Feldspar Na-K** | molar `Na/Al` and `K/Al` (element wt%: `/22.9898`,`/39.0983`,`/26.9815`; or from oxides Na2O/K2O/Al2O3) | Stanley & Madeisky 1996 |

Oxide molar masses (g/mol) for the molar conversions: SiO2 60.0843, TiO2 79.8658,
Al2O3 101.9613, FeO 71.8444, Fe2O3 159.6882, MnO 70.9374, MgO 40.3044, CaO 56.0774,
Na2O 61.9789, K2O 94.1960 (×2 for the 2-cation oxides Al2O3/Fe2O3/Na2O/K2O). MINSQ
end-members: quartz, albite, k_feldspar, anorthite, muscovite (≈sericite), chlorite,
calcite, dolomite, epidote, pyrite.

**C1 — Alteration box (the headline; Large et al. 2001).** X=AI, Y=CCPI, square axes,
both 0-100. Colour the markers by a grade (log10 for a log colour) or a classification
column — show below-detection grades as below detection (their own colour or symbol)
and rows with no grade as missing; never silently remove them. The template:
the least-altered box **AI 20-65, CCPI 15-85** (dashed), the four end-member corners
(albite bottom-left, K-feldspar bottom-right, chlorite / pyrite top-right, epidote /
calcite top-left), and a hydrothermal trend arrow from the box centre toward the
ore-proximal corner (90, 90).

**C2 — Ternary.** Alteration: **Al:K:Mg** (argillic vs advanced-argillic) and
**Ca:Fe:S** (anhydrite/pyrite); or any 3-component. Name the apices.

**C3 — Feldspar Na-K control diagram** (Stanley & Madeisky 1996). X=`Na/Al`,
Y=`K/Al` (molar). End-member nodes — K-feldspar (0, 1), albite (1, 0),
muscovite/sericite (0, 0.333), advanced-argillic clay → origin (0, 0); the **AF
alkali-feldspar line** (0,1)→(1,0); K/Al guide lines at **0.333** (muscovite; above ⇒
orthoclase/biotite) and **0.45** (phengite cap; above ⇒ K-feldspar-bearing). Colour by
the 9-class porphyry alteration palette when a class column exists — Potassic
`#FF0000`, Sericite `#FFFF00`, Sericite Chlorite `#009900`, Moderate Phyllic `#99FF99`,
Advanced Argillic `#FF99FF`, Alunite `#FF00FF`, Feldspar Sulfate Sulfide `#FF9900`,
Background `#999999`, Default `#000000`.

**C4 — Immobile-element screen.** (i) immobile-vs-immobile (Al2O3 vs TiO2) with a line
through the origin — the immobility surface; a selection separates precursor groups.
(ii) immobile-vs-**Sc** lithology screen with maficness GUIDE bands (not boundaries):
Basalt 30-50, Andesite 20-30, Dacite 10-20, Rhyolite <10 ppm Sc. Fixed lithology
boundaries are not the method; pick populations by selection + clustering.

**C5 — Pathfinder suite profile** (the correctly-rendered "barcode"). For each
pathfinder element compute its median as a MULTIPLE of crustal abundance (Rudnick & Gao
2003 UCC), plot on a **log-Y** axis over the elements ordered distal→proximal, colour the
oxyanion vs chloride split, and highlight anomalies (**>10× crust**, coherent across
adjacent elements). Crustal abundances (ppm): Mo 1.1, As 4.8, Sb 0.4, Tl 0.9, Bi 0.16,
Te 0.027, Sn 2.1, W 1.9, Zn 67, Mn 774, Cu 28, Pb 17, Cs 4.9, Li 24, Au 0.0015.

- **porphyry_cu** — oxyanion (zoned outflow) **Mo, Sn, W, Bi, Te, As, Sb, Tl** + chloride
  (peripheral doughnut) **Zn, Mn, Cu, Pb, Ag, Co, Ni**. Distal→proximal zonation
  **Tl → Sb → As → Te → Bi → Se → Sn → Mo** (i.e. Mo proximal, Tl distal). ILLUSTRATIVE ppm
  thresholds (porphyry only; tune to local background): Mo>5, Sn>5, Bi>1, Te>1, As>50, Sb>5, Tl>2. Needs ICP-MS /
  4-acid (AES DLs are too high for Bi/Te/Sb/Tl).
- **epithermal_au** — Au, Ag, As, Sb, Cs, Li, Mn (LSE clay-blanket; Barker et al. 2019).
  **vms** — Cu, Zn, Pb, Ag, As, Sb, Tl, Ba. **sed_cu** — Cu, Co, Ni (brine-pyrite
  signature). **orogenic_au** — Au, As, Sb, Cs, Li (Sb-Cs-Li outflow). These four have no
  strict ppm threshold in the public literature — anomaly = **>10× crust**.

The charts are not the deliverable; the **classified set you can model in 3D** is. A
**population** is a NAMED colour-group of samples whose colour follows the SAMPLES onto
every plot: select points → give them a colour and a name → recolour/refine → when
real, classify it (it adopts that lithology or alteration code's colour, so plots agree
with 3D and the strip log) → promote it to a durable log. Promotion writes the group's
DRILL samples as intervals into a NEW derived lithology or alteration set whose `source`
marks it as derived (never into a geologist's logged set); point/surface samples
are reported and skipped. A new set is not drawn in 3D until the 3D drill-hole layer is
pointed at it: a layer draws exactly ONE lithology set and ONE alteration set, and with
none chosen it falls through the project's set ladder to whatever the export slot holds,
which may be a near-empty set that renders as grey traces.

**Attribution is load-bearing.** AI/CCPI = Large et al. 2001; Feldspar Na-K = Stanley &
Madeisky 1996; MER/PER = Stanley 2020; Gresens/immobile mass balance = Mathieu 2018;
MINSQ = Herrmann & Berry 2002; crustal table = Rudnick & Gao 2003. The three-stage
classify–alteration–vector WORKFLOW comes from industry workshop practice, but the
FORMULAS are the toolkit above — put their authors on the chart, never a workshop
presenter's name on a formula.
