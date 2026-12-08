# The core profile

**A conforming server implements the core profile; everything else is optional
and labelled `x-geodb-extension`.**

This file answers one question: of the operations this API serves, which ones
are *the protocol* and which are *geoDB's own*? Without that line, "any vendor
can implement this" is not a finite statement — it is an invitation to
reimplement somebody else's application.

The split is machine-readable. **Every operation in [`spec/openapi.yaml`](spec/openapi.yaml)
carries exactly one of:**

| Flag | Meaning |
|---|---|
| `x-protocol-core: true` | A second implementer MUST serve this for a client written against this protocol to work against their server. |
| `x-geodb-extension: true` | Real, supported, and ours. Useful, and **not** part of the contract anyone else is asked to implement. |

⚠️ `x-geodb-extension` does not mean second-class, unstable or deprecated. Our
own clients read those endpoints every day. It means: not in the contract.

**This file is generated** from those flags by `scripts/regenerate.py`, so it
cannot describe a different profile from the one the spec publishes.
`scripts/regenerate.py --check` fails if it has fallen behind.

## What a conforming server owes

1. **The operations below**, at the paths below, with the response shapes the
   OpenAPI document declares. You may serve an empty list for a family you hold
   no data for; you may not serve a different shape.
2. **The envelope.** Every list answers `count` / `next` / `previous` /
   `results`, plus the deletion-sync keys `deleted_ids` /
   `deleted_since_applied` / `sync_timestamp`.
3. **The error contract.** Every 4xx carries a machine-readable `reason_code`
   with a `detail` and a `remedy`.
4. **The coordinate rule.** `latitude` / `longitude` are the ORIGINAL imported
   coordinate in the CRS named by `epsg` — easting and northing for a projected
   import, degrees only when `epsg` is 4326. The derived WGS84 is `geometry`.
   A server that silently reprojects into those two fields is not conforming;
   it is losing the customer's numbers.
5. **Nothing else.** The extension list below is explicitly NOT owed.

The per-record vocabulary, one readable file each, is in
[`schemas/`](schemas/) — also generated from the same components, for the same
reason.


## The core profile — 47 operations

### Grant

What the credential in your hand can see. The cheapest first call an integration can make, and the one that tells a client which project it is bound to.

| operationId | | Purpose |
|---|---|---|
| `grant_context_retrieve` | `GET /api/v2/grant-context/` | Get what this credential can see |

### Discovery

What this project actually contains, field by field — including its user-defined `cf_*` fields, which vary by project and by record type and cannot be discovered any other way. Read this before assuming a fixed schema.

| operationId | | Purpose |
|---|---|---|
| `model_schemas_retrieve` | `GET /api/v2/model-schemas/` | Get field definitions |
| `model_schemas_retrieve_2` | `GET /api/v2/model-schemas/{id}/` | Get one of the field definitions |

### Drill Holes

The hole and the stations that bend it. Everything logged downhole references a collar, and any position computed down a hole is an interpolation between survey stations, so a server that serves intervals without these serves data nobody can place in space.

| operationId | | Purpose |
|---|---|---|
| `drill_collars_list` | `GET /api/v2/drill-collars/` | List drill holes |
| `drill_collars_retrieve` | `GET /api/v2/drill-collars/{id}/` | Get one of the drill holes |
| `drill_collars_trace_retrieve` | `GET /api/v2/drill-collars/{id}/trace/` | Get a hole's computed trace |
| `drill_collars_xyz_at_depth_retrieve` | `GET /api/v2/drill-collars/{id}/xyz_at_depth/` | Position at a depth down a hole |
| `drill_surveys_list` | `GET /api/v2/drill-surveys/` | List downhole survey stations |
| `drill_surveys_retrieve` | `GET /api/v2/drill-surveys/{id}/` | Get one of the downhole survey stations |

### Drill Intervals

The eight typed geological interval families. A conforming server implements the families it has data for and returns an empty list for the rest; what it must not do is invent a ninth generic one.

| operationId | | Purpose |
|---|---|---|
| `drill_alterations_list` | `GET /api/v2/drill-alterations/` | List logged alteration intervals |
| `drill_alterations_retrieve` | `GET /api/v2/drill-alterations/{id}/` | Get one of the logged alteration intervals |
| `drill_custom_intervals_list` | `GET /api/v2/drill-custom-intervals/` | List logged custom intervals |
| `drill_custom_intervals_retrieve` | `GET /api/v2/drill-custom-intervals/{id}/` | Get one of the logged custom intervals |
| `drill_lithologies_list` | `GET /api/v2/drill-lithologies/` | List logged lithology intervals |
| `drill_lithologies_retrieve` | `GET /api/v2/drill-lithologies/{id}/` | Get one of the logged lithology intervals |
| `drill_mineralizations_list` | `GET /api/v2/drill-mineralizations/` | List logged mineralization intervals |
| `drill_mineralizations_retrieve` | `GET /api/v2/drill-mineralizations/{id}/` | Get one of the logged mineralization intervals |
| `drill_rqds_list` | `GET /api/v2/drill-rqds/` | List logged RQD and geotechnical intervals |
| `drill_rqds_retrieve` | `GET /api/v2/drill-rqds/{id}/` | Get one of the logged RQD and geotechnical intervals |
| `drill_spectral_intervals_list` | `GET /api/v2/drill-spectral-intervals/` | List logged spectral intervals |
| `drill_spectral_intervals_retrieve` | `GET /api/v2/drill-spectral-intervals/{id}/` | Get one of the logged spectral intervals |
| `drill_structures_list` | `GET /api/v2/drill-structures/` | List logged structural measurements |
| `drill_structures_retrieve` | `GET /api/v2/drill-structures/{id}/` | Get one of the logged structural measurements |
| `drill_veins_list` | `GET /api/v2/drill-veins/` | List logged vein intervals |
| `drill_veins_retrieve` | `GET /api/v2/drill-veins/{id}/` | Get one of the logged vein intervals |

### Samples

The physical things that were sent to a laboratory — cut from core, or collected at a point on surface. The join between the geology and the results.

| operationId | | Purpose |
|---|---|---|
| `drill_samples_list` | `GET /api/v2/drill-samples/` | List drill samples |
| `drill_samples_retrieve` | `GET /api/v2/drill-samples/{id}/` | Get one of the drill samples |
| `point_samples_list` | `GET /api/v2/point-samples/` | List surface samples |
| `point_samples_retrieve` | `GET /api/v2/point-samples/{id}/` | Get one of the surface samples |

### Assays

The results and the chain of custody behind them: the values, the certificate (lab job) each one came from, and the laboratory that ran it. This is the first-in-category half of this protocol — a value with no route back to the job that produced it is what everything else here exists to stop shipping.

| operationId | | Purpose |
|---|---|---|
| `assays_list` | `GET /api/v2/assays/` | List assay results |
| `assays_retrieve` | `GET /api/v2/assays/{id}/` | Get one of the assay results |
| `certificates_list` | `GET /api/v2/certificates/` | List laboratory certificates |
| `certificates_retrieve` | `GET /api/v2/certificates/{id}/` | Get one of the laboratory certificates |
| `laboratories_list` | `GET /api/v2/laboratories/` | List laboratories |
| `laboratories_retrieve` | `GET /api/v2/laboratories/{id}/` | Get one of the laboratories |

### Quality Control

The evidence the assays can be trusted: the standards, blanks and duplicates inserted into the sample stream.

| operationId | | Purpose |
|---|---|---|
| `qc_samples_list` | `GET /api/v2/qc-samples/` | List QC samples |
| `qc_samples_retrieve` | `GET /api/v2/qc-samples/{id}/` | Get one of the QC samples |

### STAC Catalog

The assets lane. Large binary data — imagery, grids, geophysical volumes — travels as STAC 1.1 items with footprints and checksums, not as JSON rows. The asset endpoint answers with a short-lived signed redirect.

| operationId | | Purpose |
|---|---|---|
| `stac_retrieve` | `GET /api/v2/stac/` | Get the STAC catalog root |
| `stac_assets_retrieve` | `GET /api/v2/stac/assets/{kind}/{id}/` | Download one STAC asset |
| `stac_collections_retrieve` | `GET /api/v2/stac/collections/` | List STAC collections |
| `stac_collections_retrieve_2` | `GET /api/v2/stac/collections/{collection_id}/` | Get one STAC collection |
| `stac_collections_items_retrieve` | `GET /api/v2/stac/collections/{collection_id}/items/` | List the items of a STAC collection |
| `stac_collections_items_retrieve_2` | `GET /api/v2/stac/collections/{collection_id}/items/{item_id}/` | Get one STAC item |
| `stac_conformance_retrieve` | `GET /api/v2/stac/conformance/` | STAC conformance classes |

### Bulk Export

Whole tables, built in the background, as GeoParquet / Parquet / CSV. One POST instead of paging a large list. This is the only non-GET operation in the entire read profile.

| operationId | | Purpose |
|---|---|---|
| `exports_create` | `POST /api/v2/exports/` | Create a bulk export job |
| `exports_retrieve` | `GET /api/v2/exports/{job_id}/` | Poll an export job |
| `exports_download_retrieve` | `GET /api/v2/exports/{job_id}/download/` | Download a finished export |

## geoDB extensions — 197 operations

Supported, project-scoped, and outside the contract. Read them freely against geoDB; do not expect them from another implementation.

| Family | Operations | What it is |
|---|---|---|
| Assays | 21 | Analytical method definitions and the per-project rules for merging several results for one sample and element. |
| Claims | 2 |  |
| Discovery | 23 | Custom-field definitions in their own right, and client-shaped rearrangements of the schema response. |
| Documents | 3 |  |
| Drill Holes | 13 | Pads, computed traces and their GeoJSON form. |
| Drill Intervals | 20 | The `*-sets` logging-run groupings and the interval-type lookups — a geoDB organisational concept, not a measurement. |
| Files | 12 | Project files, their raster map tiles, and elevation data. |
| Geophysics | 2 | Geophysical survey acquisition metadata. The bulk data itself travels as STAC assets, which ARE core. |
| Grant | 12 |  |
| Guide | 4 |  |
| Land Holdings | 6 | Mineral claims and other land holdings. A project chooses how much of this a grant may read. |
| Map Layers | 8 | Vector layers, their features, and roads. |
| Photos | 6 | Core photography and general project photographs. |
| Public Land | 7 |  |
| Quality Control | 11 | Certified reference materials, QC type lookups, and a project's QA/QC protocol and its status. |
| Samples | 7 | Fixed-length compositing of drill samples, and the assigned-to-a-user work queue. |
| Surface Geology | 22 | Geology mapped at surface, plus the lookup vocabulary behind it (lithologies, alterations, minerals, formations, textures, vein types, field notes). |
| Water | 10 | Water monitoring sites and the samples taken at them. |
| Writing | 8 |  |

## Notes on membership

**Why the eight interval families and not one generic interval.** Version 0.1.0
shipped a `schemas/interval.json` describing a generic record with an
`interval_type` discriminator and a `code`. No such record exists, here or in
any logging system we know of: lithology carries a rock type, RQD carries
recovery and fracture counts, a vein carries a width and its mineral contents.
Collapsing them loses every field that made them worth logging. That schema has
been removed rather than corrected.

**Why lookups are not core.** Methods, standards, QC types and the surface-
geology vocabulary are real, and a conforming server does not have to reproduce
our lookup model to be conforming: the values that matter travel inline on the
record — an assay value carries its own units and detection limit, an interval
carries its own length units.

**Why `certificates` is core.** The chain of custody is the part of this
protocol that does not exist elsewhere. A result you cannot trace to the job
that produced it, the lab that ran it, and the state that job was in
(preliminary, final, or a record reconstructed because the source named no
certificate) is a number without provenance.

**Why the two collar computations are core.** Desurveying is the one
calculation every consumer needs and everyone implements slightly differently.
Two clients that re-derive it independently will disagree about where a sample
is in space, and neither will know.

**Why `my-tasks`-style actions are not core.** "You" in those endpoints is a
geoDB user account. A grant does not have one, and a second implementer has no
reason to model ours.
