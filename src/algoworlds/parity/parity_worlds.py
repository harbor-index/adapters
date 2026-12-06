"""Print the 36 AlgoWorlds world ids of the parity subset, one per line.

Mirrors ``algoworlds.adapter.in_parity_subset``: hidden instance 1 of every
task family and workload level, with the tool interface alternating by level,
excluding evidence_joined_routing: at the pinned commit its tools raise an
uncaught ImportError (``api.py`` imports ``canonical_source_documents``, which
the public release's ``checker.py`` does not define), which crashes upstream's
``algoworlds evaluate``, so it cannot be played on either side.
"""

FAMILIES = (
    "authorization_planning", "basket_assembly",
    "fleet_dispatch", "machine_layout", "migration_portfolio",
    "sequential_matching", "series_portfolio", "station_siting", "transit_routing",
)
INTERFACE_BY_LEVEL = {"L1": "direct", "L2": "mediated", "L3": "direct", "L4": "mediated"}

if __name__ == "__main__":
    for family in FAMILIES:
        for level, interface in INTERFACE_BY_LEVEL.items():
            print(f"algoworlds/{family}/{level}/instance-1/{interface}")
