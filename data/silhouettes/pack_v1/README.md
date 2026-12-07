# City Silhouette Keyframes · Binary Dataset v1

36 coherent city sequences × 3 compositional keyframes = 108 images.

- Resolution: 540 × 960 px, 9:16 portrait.
- `images/`: individual grayscale PNGs with strictly two values: 0 (black silhouettes) and 255 (white background).
- `manifest.jsonl`: one label row per frame, including camera progression, cinematic beat, architectural family, event, seeds, split and black-pixel occupancy.
- `cities.json`: scene-level parameters.
- `dataset.csv`: flat index for model training and pipeline validation.
- `contact_sheet_01.png`…`contact_sheet_06.png`: 6-city previews, left to right K1/K2/K3.
- `create_silhouettes.py`: procedural source to reproduce or extend the dataset.

## Keyframes

- K1 `ESTABLISH`: wide shot, introduces the silhouette of the urban environment.
- K2 `APPROACH`: camera moves closer, hero object develops visual prominence.
- K3 `REVEAL`: closer, asymmetrical composition with progressive events (smoke, drones, sky, etc.).

All 3 frames of a sequence share exactly the same procedural city seed and architectural structures. Changes derive from camera transform and procedural event time, not independently regenerated imagery.

## Train / validation / test

- Train: 26 cities = 78 frames.
- Validation: 6 cities = 18 frames.
- Test: 4 cities = 12 frames.

Split grouping is by *city sequence*, not frame. This prevents leakage of visually similar adjacent keyframes between train and validation. However this small procedural dataset is suitable for pipeline smoke tests, constrained compositional learning experiments and validation of representation, not as a sufficient dataset for training a robust general-purpose generative vision model.

## Constraints and limitations

These are 2D composition masks, not depth maps, instance masks, segmentation masks, camera-calibrated 3D reconstructions or physically realistic animation keyframes. Overlapping shapes can merge into single regions. Motion between the 3 poses is not an actual motion field. If you want full 3D reconstruction, you need additional conditioning (e.g., depth, instance IDs, scene graph, landmark anchors) and a procedural-to-Blender translation layer.

## Reproduction

`python create_silhouettes.py`

Install requirements: `pip install pillow`. The procedural source generates the files in `/mnt/data/silhouette_keyframes` by default; adjust `OUT` for local use.
