# Madrid regional profile

`madrid.json` is engine-independent data for fallback generation when measured
OSM/Catastro/Overture values are absent. It covers urban block and roof style,
height priors, street widths, street trees and frames, furniture, signage and
public-light colour. Consumers should validate it against `region.schema.json`.

Every substantive object has `_sources`; the identifiers resolve through the
top-level `source_catalog`. Values marked `production_convention` are art-
direction priors based on the cited constraints, not measurements or legal
requirements. Real per-feature data always wins.

The municipal tree catalogues are CC BY 4.0. OSM documentation is CC BY-SA 2.0.
The profile contains only a short list of names and no copied dataset. Multi and
Radar fonts are not bundled and require suitable licences; DM Sans is the free
fallback. Source URLs and retrieval dates are embedded in the JSON.

## Barcelona

`barcelona.json` adds the `ensanche` block style through the optional
`architecture.block_geometry` object (grid pitch 133.3 m, block side 113.3 m,
20 m streets, 45 degree chamfers, courtyard inset, floors). Chamfer edge length,
courtyard cover, heights, trees, furniture and lighting are production
conventions (see each `_sources`); only the grid dimensions come from cited
secondary sources.
