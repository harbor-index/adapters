# Mind2Act HTTP runtime

Runtime source and device SDK by the Mind2Act World infrastructure contributors, revision `e259d15bcf476e51d0d6b41128eff49407fc58a0`. The team authorized distribution of the components needed for this adapter. Original authors retain their rights. See the adapter PROVENANCE.md for the robot and kinematics sources. The device bundle and HTTP responses use neutral identifiers. The client reads ROBOT_DEVICE_TOKEN from its environment.

Adapter changes pin container inputs and client dependencies, check interpolation vector lengths, extend the oracle-only row limit to 8,192 and record execution flags in the outcome. This release also formats the sources, serializes startup paths as JSON, synchronizes log writes and rejects nonpositive tick overrides. The evaluator, scoring and policy limits come from the separately installed public wheel.
