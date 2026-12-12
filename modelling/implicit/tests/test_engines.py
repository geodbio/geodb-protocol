from geodb_implicit import engines


def facts(**over):
    base = {"contacts": 200, "units": 2, "holes": 20, "faults": 0, "folds": 0, "fold_axis_lines": 0,
            "orientations": 50, "hole_spacing": 100.0}
    return {**base, **over}


def test_one_unit_without_structure_is_potential_field_kriging():
    choice = engines.pick(facts=facts(), memory_gb=8)
    assert choice["recipe"] == "recipes/potential_field.py"


def test_too_many_contacts_for_kriging_go_to_loopstructural():
    assert engines.pick(facts=facts(contacts=5000), memory_gb=8)["engine"] == "LoopStructural FDI"


def test_any_fault_fold_or_third_unit_needs_the_structural_modeller():
    for over in ({"faults": 1}, {"folds": 1}, {"units": 4}):
        choice = engines.pick(facts=facts(**over), memory_gb=8)
        assert choice["engine"] == "LoopStructural FDI"
        assert "GemPy" in " ".join(choice["alternatives"])                  # its licence is the user's call


def test_the_support_follows_the_drilling_and_the_memory():
    box = ((0, 0, 0), (1000, 1000, 400))
    dense = engines.pick(facts=facts(faults=1, hole_spacing=50.0), box=box, memory_gb=8)
    sparse = engines.pick(facts=facts(faults=1, hole_spacing=200.0), box=box, memory_gb=8)
    small = engines.pick(facts=facts(faults=1, hole_spacing=10.0), box=box, memory_gb=1)
    assert dense["nelements"] > sparse["nelements"] >= engines.MIN_ELEMENTS
    assert small["nelements"] <= 1 * 0.5 * engines.ELEMENTS_PER_GB


def test_it_reads_the_synthetic_set(data):
    got = engines.describe(data)
    assert got["units"] == 6 and got["faults"] == 3 and got["folds"] == 1 and got["fold_axis_lines"] > 0
