# Parts choice with an output encoder as a part

`uv run motionproof procure examples/drive_options/elbow_parts_with_sensor.yaml` (200 seeded
scenarios per combination, seed 7; **costs are synthetic**). Target: direction error at the
end effector within 2 mm in at least 95 % of elbows, on the lower end of a 95 % Wilson interval.

| Bearings | Gearbox | Sensor | Cost | Pass rate | 95 % interval | Verdict |
|---|---|---|---:|---:|---|---|
| CN | Supplier A | motor encoder | 26 | 78.5 % | 72.3–83.6 % | FAILS |
| C2 | Supplier A | motor encoder | 30 | 94.5 % | 90.4–96.9 % | UNDECIDED |
| CN | Supplier A | output encoder | **41** | 100.0 % | 98.1–100.0 % | **QUALIFIES** |
| CN | Supplier B | motor encoder | 42 | 89.0 % | 83.9–92.6 % | FAILS |
| C2 | Supplier A | output encoder | 45 | 100.0 % | 98.1–100.0 % | QUALIFIES |
| C2 | Supplier B | motor encoder | 46 | 98.5 % | 95.7–99.5 % | QUALIFIES |
| CN | Supplier B | output encoder | 57 | 100.0 % | 98.1–100.0 % | QUALIFIES |
| C2 | Supplier B | output encoder | 61 | 100.0 % | 98.1–100.0 % | QUALIFIES |

Cheapest qualifying combination: normal-clearance bearings, the standard gearbox and an
output encoder (41), ahead of the best motor-encoder-only combination, C2 bearings with the
precision gearbox (46). With these assumed costs, closing the loop at the output removes
the need for tighter parts; with other costs the answer can change.
