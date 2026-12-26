# Hamster vs. Croissant: The Wordless Rescue

A tiny hamster in a red headband and cape hauls a giant bakery croissant
across a cozy kitchen counter with a rope harness, straining toward its
little arched door. A rescue flag is planted on the croissant's summit,
butter melts on top, and a crumb trail marks how far the pastry has been
dragged. The picture contains no words at all.

## Run

```
python3 main.py
```

Writes `/output/entry.png` (1024x1024). An optional argument overrides the
output path, e.g. `python3 main.py preview.png`.

Pure Python standard library: a small scanline rasterizer with 2x
supersampling and a hand-rolled PNG encoder. No dependencies, fully
deterministic.
