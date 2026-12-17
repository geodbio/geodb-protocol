# Resource estimation: domains, the kriging plan, estimation, validation, simulation and classification

The estimate itself, after the data preparation in topic geostatistics: defining and testing estimation domains (stationarity, contact analysis, trend), block size and support, the search and kriging plan (neighbourhood analysis, multi-pass searches), choosing the estimator (ordinary kriging, a drift, cokriging, non-linear methods), validating a block model (global bias, swath plots, cross-validation, change of support), conditional simulation and quantified uncertainty, and what a Qualified Person expects before classification and reporting. Read it whole before estimating; the package, the call map and the tested reference code for every step are in topic 3d-meshes (Estimating a resource): read that before you compute, and do not write your own kriging.

### The order of the work

An estimate is a chain, and each link is judged on its own evidence. Do the
steps in this order, say which you did and which you skipped, and keep the
figure or the number behind every choice:

1. Inputs, compositing, declustering, capping and variography: topic
   `geostatistics`. Nothing below repairs a table that is wrong.
2. Estimation domains, each tested for stationarity.
3. A block model whose block size fits the drilling.
4. A search and kriging plan, chosen by neighbourhood analysis.
5. The estimator, per domain and per variable.
6. Validation of the block model against the data.
7. Uncertainty, by conditional simulation. When the user asks how much
   confidence to have, this step is the answer: a kriged model alone gives
   no interval. If you did not simulate, say so and say that no interval is
   given; never let a comparison of estimators stand in for one.
8. Classification, density, the reporting cutoff and reasonable prospects:
   the decisions of the person responsible for the estimate.

Every numeric choice (a cap, a range, a search radius, a cutoff, a class
boundary) is proposed with its evidence and left to the user. Never present
the result as a mineral resource: a disclosed estimate is the responsibility
of its Qualified or Competent Person.

### Estimation domains and stationarity

Kriging and simulation assume that, inside the volume estimated, the mean and
the spatial variability do not depend on position (stationarity, at least at
the scale of the search). A domain is a volume where that is a fair
approximation. Most estimates that fail, fail here.

- **Define domains from geology first:** lithology, alteration, oxidation,
  structure (a fault block, a vein and its selvage), then grade only where
  geology does not explain the grade. A grade shell drawn at a cutoff near the
  reporting cutoff selects the high values and biases the estimate high
  inside it (conditional bias): prefer a geological boundary, or a shell at a
  natural break well below any reporting cutoff, and say which you used.
- **Test each candidate domain:** a histogram and a log-probability plot per
  domain (one population plots near a straight line; a kink or two modes
  means two populations: split, or explain); the declustered mean, variance
  and coefficient of variation per domain (a coefficient of variation well
  above about 1.5 to 2 after capping warns that a linear estimator will
  struggle); box plots of grade by logged code to decide which codes to
  group.
- **Contact analysis decides the boundary type.** Plot the mean grade of the
  composites against their distance from the contact, on both sides, in bins
  of one or two composite lengths, with the number of composites in each bin.
  An abrupt step at the contact is a **hard** boundary: composites from one
  side never inform blocks on the other. A gradual change over some metres is
  a **soft** boundary: allow composites within that distance across the
  contact to be used. A one-way soft boundary (shared one way only) is a
  legitimate choice. State the type of every boundary and show its plot.
- **Test for trend (drift).** Plot the mean of the composites in slices
  along easting, northing and elevation (and along and across strike), with
  counts. A mean that drifts steadily across the domain, or a variogram that
  keeps climbing past the variance of the data without a sill, means the
  domain is not stationary. Then, in order of preference: split the domain;
  keep the search local so the mean is re-estimated block by block (ordinary
  kriging tolerates a gentle trend this way); or model the drift explicitly
  (universal kriging, or kriging with an external drift) and compute the
  variogram on the residuals. Say which, and why.
- **Enough data to stand alone.** A domain with too few composites for a
  variogram borrows one from a geologically similar domain, said out loud,
  or is estimated by a simpler method and classed accordingly.
- **Domains are a sensitivity.** The volume of the mineralised domain usually
  moves the tonnage more than any estimation parameter. Where the boundary is
  interpreted between widely spaced holes, say how far it was carried past
  the last hole and what a tighter or looser reading would change.

### Block size, support and discretisation

- **Block size follows drill spacing.** Blocks much smaller than the drill
  spacing cannot be told apart by the data: their estimates are smooth, their
  individual errors large, and any tonnage and grade above a cutoff taken
  from them is wrong. A common starting point is a parent block of about a
  third to a half of the drill spacing in plan (a quarter is a lower limit,
  not a target), and a bench or composite
  multiple in height; confirm it by neighbourhood analysis (next section).
  Sub-blocks may carry the domain volume at the contacts, but they take the
  parent block's estimate: never estimate sub-blocks as if they were data
  support.
- **Estimate blocks, not points.** Block kriging averages the covariance
  between the samples and a set of points discretising the block. Use enough
  discretisation points that the block variance is stable (commonly 3 to 5
  along each horizontal axis and 2 to 3 vertically for a bench-height block;
  check by raising it until the block-to-block covariance stops changing).
- **Support changes the distribution.** Blocks have the same mean as the
  composites but a smaller variance (Krige's relationship: the variance of
  points in the deposit is the variance of points within a block plus the
  variance of blocks in the deposit) and a more symmetric histogram. So the
  tonnage and grade above a cutoff depend on the block size (the selective
  mining unit), and a grade-tonnage curve is always quoted for a stated
  support. The discrete Gaussian model gives the block distribution expected
  from the composites' histogram and the variogram; it is the reference for
  the smoothing check in validation.
- **One grid for the estimate:** in the project's local grid, axes east,
  north and up, origin and block size stated. Rotate the model only when the
  geology demands it, and state the rotation convention.

### The search and kriging plan

The search neighbourhood (which composites inform a block) changes the
estimate as much as the variogram does. Too few samples gives conditionally
biased, erratic blocks; too many, from too far, smooths the model and can
bring negative weights. Choose it by evidence and write the whole plan down.

- **Shape and orientation** follow the variogram's anisotropy: the same
  rotation, and radii in the ratio of the ranges. The first-pass radii are
  commonly near the ranges (or the distance at which the variogram reaches
  about two thirds to all of its sill) and never smaller than the drill
  spacing, or blocks between holes go unestimated. Where the geology bends
  (a fold, an anastomosing vein), a single ellipse is wrong: vary the
  orientation locally (dynamic anisotropy from the modelled surfaces) or
  split the domain by limb.
- **Minimum and maximum composites.** A minimum (commonly 4 to 8) stops a
  block being estimated from one hole's worth of data; a maximum (commonly
  12 to 32) limits smoothing, screening and run time. With a high nugget,
  more samples are needed to reach a given quality; with a low nugget, the
  nearest few carry nearly all the weight.
- **Maximum per hole** (commonly 2 to 4, with the minimum set so at least
  two or three holes are needed): without it the composites of the single
  nearest hole fill the neighbourhood and the block is a string estimate.
- **Octant or sector limits** (a maximum per angular sector) force the
  samples to surround the block where drilling is clustered or fans from one
  collar. Where drilling is on a regular grid they change little.
- **Kriging neighbourhood analysis** tests candidate plans on representative
  blocks (well-informed, average and poorly informed ones), comparing for
  each: the **slope of regression** of the true block grade on its estimate
  (1 is conditionally unbiased; below about 0.8 to 0.9 the high estimates
  are too high and the low too low); the **kriging efficiency** (the block
  variance less the kriging variance, over the block variance; near 1 is
  good, near 0 means the estimate is little better than the domain mean,
  negative means worse); the **sum of the negative weights** (keep it to a
  few percent of the total); the **weight of the mean** in simple kriging
  (high means the data say little); and the kriging variance. Raise the
  maximum until the slope and efficiency stop improving, then stop: that is
  the plan. Repeat it for candidate block sizes. Standard treatments:
  Rivoirard 1987 (*Mathematical Geology* 19, 851–856); Krige 1996
  (conditional bias and kriging efficiency, *Geostatistics Wollongong '96*);
  Vann, Jackson & Bertoli 2003 (quantitative kriging neighbourhood
  analysis, AusIMM mining geology conference proceedings, 215–223).
- **Multi-pass searches.** A first pass with the full requirements estimates
  the well-drilled blocks; a second, with radii commonly 1.5 to 2 times
  larger and relaxed minimums, fills blocks the first left empty; a third,
  if used at all, is an extrapolation pass. Each block keeps the pass that
  estimated it, its number of composites and holes, the distance to the
  nearest composite, its kriging variance and slope of regression: they are
  needed for validation and classification, and a block estimated only by
  the last pass is never high-confidence material.
- **Folded or tabular bodies.** Instead of bending the ellipse, straighten
  the ground: estimate in coordinates measured along and across the
  modelled surface (unfolding, a flattened or stratigraphic frame), then
  map the blocks back. Say which frame the variogram and the search are in.
- **Restrict what crosses.** Composites cross only soft boundaries, by the
  distance contact analysis gave. Where a few high grades still spread too
  far after capping, restrict their range (a high-grade composite informs
  only blocks within a short radius) and report the metal it removes, as for
  a cap.
- **The conditional-bias trade.** A plan tuned for the best slope of
  regression gives smooth blocks whose grade-tonnage curve at a cutoff is
  too flat; a plan with few samples follows the cutoff better block by block
  but is conditionally biased. Neither is free. For a long-term model
  reported above a cutoff, estimate with the well-tuned plan and correct for
  the support by a change-of-support or non-linear method (below), and say
  that you did.

### Choosing the estimator

- **Ordinary kriging** (unknown local mean, re-estimated in each
  neighbourhood) is the default for a stationary domain with a workable
  variogram and a coefficient of variation that is not extreme. It is the
  best linear unbiased estimator for the variogram and neighbourhood given.
- **Simple kriging** (a known, stationary mean, taken as the declustered
  domain mean) pulls poorly informed blocks to that mean. Use it where the
  domain mean is well established and stationarity is strong, and in the
  Gaussian space of a simulation.
- **Kriging with a drift.** Universal kriging fits a polynomial trend of the
  coordinates inside each neighbourhood; kriging with an external drift uses
  a secondary variable known at every block (a geophysical grid, a distance
  to a structure) as the shape of the local mean. The variogram must be that
  of the residuals, and a variogram of residuals from a fitted drift is
  biased low, most at long lags: infer it in a direction free of drift, or
  at short lags only, and say so. Extrapolating a drift beyond the data is dangerous: keep
  the search inside the drilled volume.
- **Inverse distance and nearest neighbour** are the checks, not the
  estimate, wherever a variogram can be modelled. A nearest-neighbour model
  is a declustered version of the composites and the reference for global
  bias; inverse distance (power 2 or 3) is a second opinion. A domain with
  no usable variogram may be estimated by inverse distance, said plainly and
  classed accordingly.
- **Cokriging: two or more variables together.** Use it when a secondary
  variable is correlated with the primary and is either sampled where the
  primary is not (older holes assayed for fewer elements, a cheaper method
  on more samples) or must stay consistent with it (grades that sum, a
  by-product that follows the main metal). It needs the direct variogram of
  each variable and their cross-variograms, fitted together as a **linear
  model of coregionalisation**: every structure is shared, and each
  structure's sill matrix must be positive semi-definite (for two variables,
  the squared cross sill no larger than the product of the two direct
  sills). When both variables are measured at the same samples and share one
  variogram shape, cokriging returns the same answer as kriging each alone:
  the gain comes from the samples where only the secondary exists.
  **Collocated cokriging** keeps only the secondary value at the block being
  estimated, for a secondary known everywhere; it needs the correlation
  coefficient and a consistent cross structure. State the correlation, the
  number of samples carrying each variable, and the fitted model. Standard
  reference: Wackernagel 2003, *Multivariate Geostatistics* (Springer).
- **Skewed grades and recoverable resources.** Where a domain's coefficient
  of variation stays high after capping, or the question is the tonnage and
  grade above a cutoff at a mining block smaller than the data can resolve,
  a linear estimate is not enough. The established routes: **multiple
  indicator kriging** (a variogram per threshold, order-relation corrections
  reported; its distributions are at point or panel support, so a change of
  support is still needed to reach the selective mining unit); **uniform conditioning** or **disjunctive kriging** in a
  discrete Gaussian model, which give the proportion and grade above cutoffs
  inside a large, well-estimated panel, optionally localised to small blocks
  (Rivoirard 1994, *Introduction to Disjunctive Kriging and Non-linear
  Geostatistics*, Oxford University Press; Abzalov 2006, *Mathematical
  Geology* 38, 393–411); or **conditional simulation** (below). Lognormal
  kriging is sensitive to its variance through the back-transform: avoid it
  unless you can show the back-transform reproduces the declustered mean.
- **Narrow veins and thin tabular bodies** are estimated in two dimensions
  in the plane of the vein: krige the accumulation (grade times true
  thickness) and the thickness, each with its own variogram, and divide for
  the grade. Kriging grade in 3D blocks wider than the vein dilutes it
  silently.
- **Where density varies with grade** (massive sulphide, iron ore), grade
  is not additive by volume: weight composites by length times density,
  estimate grade times density and density, and divide.
- **Never krige a transform and exponentiate.** A kriged normal-score or log
  value back-transformed directly is a median-like estimate, biased low for
  the mean. Estimate raw grades with a variogram of the raw grades, or
  simulate and average. A normal-score variogram gives the anisotropy and
  the shape; rescaling its sill alone (topic `geostatistics`) understates
  the relative nugget of skewed grades, so the nearest samples are trusted
  too much and the kriging variance reads too low. Where it matters, derive
  the raw model from the Gaussian one through the anamorphosis, or fit the
  raw variogram directly with the normal-score ranges as a guide, and say
  which.
- **The kriging variance is not a confidence interval.** It depends on the
  variogram and the sample geometry, never on the grades nearby, so it ranks
  how well blocks are informed but does not measure local uncertainty where
  variability changes with grade. In skewed domains the local variance
  rises with the local mean (the proportional effect), which the kriging
  variance cannot see. For an interval, simulate.

### Validating the block model

An estimate is not finished until it has been compared with the data it
came from, and every check is reported whether it passed or not. Per domain
and per estimated variable:

- **Volume.** The model's domain volume against the wireframe's (within a
  percent or so), blocks estimated against blocks in the domain, and the
  count by search pass.
- **Global bias.** The mean of the block estimates against the declustered
  mean of the composites and against the mean of a nearest-neighbour model
  built with the same domains, at zero cutoff. Agreement within a few
  percent (5% is a common tolerance; tighter where the model is well
  drilled) is expected; a larger gap is explained or fixed, never left.
  Compare against the capped and the uncapped composites, to show what the
  cap did.
- **Swath plots (local bias).** In slices along easting, northing and
  elevation (and along strike where the body is oblique), plot the mean of
  the block estimates, the nearest-neighbour model and the declustered
  composites, with the number of composites and the tonnage per slice. The
  estimate should follow the data's trend, smoother, without a persistent
  offset; departures matter where the slice is well informed.
- **Visual checks.** Sections and plans of the blocks coloured by grade with
  the composites on the same legend, through the whole model: look for
  grades smeared across contacts, striping along the search axes, blocks
  that contradict the holes that pierce them, and estimates carried far
  beyond the drilling.
- **Smoothing and change of support.** Compare the variance of the block
  estimates with the block variance expected at that support (the composite
  variance less the mean variogram value within a block, or the discrete
  Gaussian model's block distribution). Estimates far less variable than
  that are over-smoothed, and smoothing distorts the grade-tonnage curve: at
  a cutoff below the mean it overstates tonnage and understates grade; at a
  cutoff above the mean it understates tonnage and usually metal. Say by how
  much at the reporting cutoff, with the grade-tonnage curves of the
  model, the nearest-neighbour model and the support-corrected composites on
  one plot.
- **Cross-validation.** Estimate each composite from the others with the
  final variogram and search. Because composites down one hole are close
  neighbours, leaving out one sample at a time flatters the result: leave
  out whole holes (a k-fold by hole). Report the mean error (near zero), the
  mean squared standardised error (the error over its kriging standard
  deviation; near 1 when the variogram's sill and nugget are consistent with
  the data), the correlation and the slope of true on estimated, and a
  scatter plot. It compares candidate variograms and searches; it does not
  prove an estimate.
- **Other evidence where it exists:** a previous model, with the reasons for
  each difference (new drilling, a changed domain, a changed cap);
  production or bulk-sample reconciliation; twinned holes. These outrank
  every statistical check.

File the checks as a validation run with one entry per check, each naming
its domain, its number, its tolerance and whether it passed, and the figures
as outputs.

### Simulation and quantified uncertainty

A kriged model is one smooth best estimate. It has less variability than the
ground and says nothing reliable about the chance of being wrong. Conditional
simulation produces many equally probable models that each honour the
composites, the histogram and the variogram; the spread between them is the
uncertainty.

- **Use it for:** the uncertainty of tonnage, grade and metal above a cutoff
  over a volume that matters (a quarter's or a year's production, a pit
  phase, the whole deposit); recoverable resources at a selective mining
  unit; drill-spacing studies; and any decision that is not linear in grade.
  A single realisation is never "the model".
- **Gaussian workflow, per domain:** transform the declustered composites to
  normal scores with the declustering weights (a Gaussian anamorphosis);
  check that the transformed data are plausibly bivariate Gaussian (compare
  the experimental indicator variograms at several thresholds with those
  the Gaussian model predicts from the normal-score variogram: strong
  connectivity of the extreme values is a warning);
  model the variogram of the normal scores with its sill at 1; simulate
  conditionally on a grid of nodes fine enough to stand for points (several
  per block each way); back-transform every node with the tails of the
  distribution stated (the minimum and maximum allowed, never an unbounded
  upper tail); then average the nodes into blocks. Averaging after the
  back-transform is what gives block support; back-transforming a block mean
  of Gaussian values does not.
- **Algorithms:** turning bands or a spectral method with conditioning by
  kriging, or sequential Gaussian simulation; for domain boundaries
  themselves, truncated Gaussian or plurigaussian simulation of the
  categories. Standard references: Lantuéjoul 2002, *Geostatistical
  Simulation: Models and Algorithms* (Springer); Emery & Lantuéjoul 2006
  (*Computers & Geosciences* 32, 1615–1628); Chilès & Delfiner 2012,
  *Geostatistics: Modeling Spatial Uncertainty* (Wiley).
- **Check the realisations before using them** (Leuangthong and others
  2004, minimum acceptance criteria for geostatistical realizations, *Nat.
  Resour. Res.* 13, 131–141): each honours the
  composites at their locations; the histogram of each, back-transformed,
  matches the declustered and capped distribution; the variogram of the
  realisations matches the model in the main directions; and the average of
  many realisations approaches the simple-kriged model in Gaussian space
  (in grades, the conditional expectation: close to an ordinary-kriged
  model, not identical). A failed check is fixed,
  not averaged away.
- **How many:** enough that the quantity you report is stable when you add
  more (commonly 50 to 100 for a P10 and P90; check by plotting the
  statistic against the number of realisations). Fix and record the seed.
- **Report it as a distribution:** for each volume and cutoff, the P10, P50
  and P90 of tonnes, grade and metal (say which convention: here P10 is the
  value exceeded by 90% of realisations unless you state otherwise), and the
  probability that a block exceeds the cutoff. Report the relative precision for the production volume and say
  which interval it is: half the P10 to P90 range over the P50 is an 80%
  interval; a rule stated at 90% confidence needs the P5 to P95 range.
- **File the summaries, not the realisations, as the block model.** Average
  over the realisations block by block and file those per-block summaries as
  the attributes of ONE block model: the P10, P50 and P90 of grade, and the
  probability that the block is above each reporting cutoff. A block model
  holds at most 64 attributes, so choose them: three grade percentiles plus
  one probability per cutoff is a handful per variable. Name each so it reads
  plainly in the viewer and the table: Au_P10, Au_P50, Au_P90,
  Au_prob_above_0p5 (the variable, the statistic, and for a probability the
  cutoff in its unit, written without a decimal point). State the P10/P90
  convention in the run's disclosure.
- **Keep the realisations as run files, never as block models.** Write the
  realisations to Parquet (one row per block, one column per realisation) and
  upload them as a project file and list it among the run's outputs with
  the role "realisations", its sha256 and its project file (it is kept as a
  "Model run" file), with the number of realisations and the seed in the run
  manifest. Never file one
  block model per realisation: that is dozens of copies of the grid, each
  with its own versions, and none of them is "the model".
- **File the grade-tonnage curve as a figure.** Plot the grade-tonnage curve
  with its P10 to P90 band (tonnes and grade against cutoff, the median as the
  line) and file the plot as a figure of the estimate report, the way any
  figure is filed there: a PNG project file listed as an output with
  the role "figure", cited by a report figure of kind `image`.
- **The information effect.** Counting the simulated blocks above a cutoff
  assumes perfect selection on true grades. Real selection is made on
  future grade-control estimates and recovers less: say that the figure is
  an upper bound, or simulate the selection on an estimate of each
  realisation.
- **What it leaves out.** Simulation inside fixed domains captures the grade
  uncertainty only. The uncertainty of the domain boundaries, the variogram,
  the density and the data themselves is usually larger: say which of those
  you varied (several boundary interpretations, simulated boundaries, a
  range of variogram parameters) and which you held fixed.
- **Multivariate simulation** keeps the relationships between variables:
  cosimulate with a linear model of coregionalisation, or decorrelate first
  (principal components, minimum/maximum autocorrelation factors, or a
  projection-pursuit multivariate transform), simulate the factors
  independently and transform back, then check the cross-plots.

### Before classification and reporting: what the Qualified Person expects

These are decisions for the Qualified or Competent Person. Raise each one,
bring the evidence, and never decide it or leave it unsaid.

- **The data stand up:** the database is verified against source records;
  QAQC supports the assays used (topic `qaqc`); collar and downhole surveys,
  recovery and sample method are fit for the class sought; twin or
  re-assayed holes support any older data kept.
- **Bulk density** is measured, by a stated method, on enough samples per
  domain and material type (oxide, transition, fresh; mineralised and
  waste), and is estimated or assigned per domain. Tonnage is volume times
  dry bulk density: a density assumed from a handbook is a stated assumption
  and limits the class.
- **Classification** combines geological confidence and estimation quality,
  never one number alone: continuity of the domain between holes; drill
  spacing (the spacing at which the grade and geology are demonstrably
  continuous, ideally from a drill-spacing study or the variogram ranges);
  the search pass, number of holes and distance to the nearest composite;
  the slope of regression or kriging variance; and data quality. Where
  simulation exists, a widely used convention ties the classes to precision
  over production volumes (for example about plus or minus 15% at 90%
  confidence on a quarter's production for the highest class, and on a
  year's production for the middle class; at 90% confidence that is half
  the P5 to P95 range over the P50, not the P10 to P90 range): say whose
  convention you applied.
  Smooth the result into coherent volumes: no isolated blocks of one class
  inside another (no "spotted dog"). Extrapolated blocks carry the lowest
  class or none.
- **Reasonable prospects for eventual economic extraction** are shown, not
  assumed: a mining method; for an open pit, a constraining optimised shell
  at stated prices, costs, recoveries and slopes; for underground, minimum
  mining width and continuous mineable shapes; a metallurgical basis for the
  recoveries. Material outside the shell or the shapes is not reported.
- **The reporting cutoff** is derived from those same prices, costs and
  recoveries and stated with them. It is not the threshold used to draw a
  grade shell or a domain, and the two must not be confused in the report.
  For several metals, the equivalent formula and every price and recovery in
  it are stated.
- **The statement** gives tonnes, grade and contained metal by class at the
  cutoff, rounded to reflect their precision, with the effective date, the
  code followed and its definitions (CIM Definition Standards, the JORC
  Code, S-K 1300 or another), and the sensitivity to cutoff as a
  grade-tonnage table. Inferred material is never added to the other
  classes.
- **Disclose the risks:** the factors most likely to change the estimate
  (domain interpretation, a few high grades, density, older data), and what
  work would reduce them.
- **Every report of the result says what is still the Qualified Person's.**
  Whenever you give the user tonnes, grade, metal or an interval (the summary
  at the end of the work, an estimate report, an answer to "how confident
  should I be"), close with a short list of what this estimate does not yet
  have of what this section names: no classification, density assumed or measured,
  no reporting cutoff derived from costs and prices, no reasonable prospects
  shown, and whichever data checks were not done. Say plainly that the
  numbers are not a mineral resource until a Qualified or Competent Person
  has made those decisions and taken responsibility for it. Every time, even
  when the user did not ask, and even when the rest of the answer is about
  something else, such as filing the records.

Guidance worth reading before the work: the CIM *Estimation of Mineral
Resources and Mineral Reserves Best Practice Guidelines* (2019) and Table 1
of the JORC Code (2012), which list what an estimate must document; Rossi &
Deutsch 2014, *Mineral Resource Estimation* (Springer); Sinclair & Blackwell
2002, *Applied Mineral Inventory Estimation* (Cambridge University Press).

**The tools: do not write your own kriging.** Before you compute anything in
this topic, read topic `3d-meshes`, "Estimating a resource: gstlearn and the
reference recipes". It names the open geostatistics package this guide is
written around and where its own documentation is, the page that maps every
step above to its call with the traps of the pinned version, and a tested
reference library for the search plan, block kriging, the validation checks,
cokriging and conditional simulation, with an independent check of the
engine. Use them. An estimator written fresh in the session is untested
code: if you use one anyway, say so, and say what you checked it against.
When the work is done, show the four records together and ask once to file
all four: the same section's last step, "Filing what you made", says what
each record needs before you start.
The answer that shows them also gives the result and closes with what is
still the Qualified Person's (the section "Before classification and
reporting", its last item).
