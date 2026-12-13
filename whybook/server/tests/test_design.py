"""The helpers of whybook/design.py, which answer the batch rule and the order rule (design iterations 1.163 and 1.164).

``confounded`` names the levels of a batch that hold one group only, and
those that hold every group, as the ENCODE comparison of human and mouse
tissues needs: 4 of its 5 lanes held one species. ``sample_order`` names the
place where the profile of a table of samples shifts most, as the fetal gut
table of Rackaityte et al. needs: after sample 80, 1616L.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import whybook
from whybook import _display, plots

DATA = Path(__file__).parent / "data"

# The lanes of the 26 samples of Lin et al. (2014), from the sample sheet of Gilad and Mizrahi-Man (2015).
LANES = {
    "D87PMJN1:253:D2GUAACXX:8": ["human"] * 5,
    "D87PMJN1:253:D2GUAACXX:7": ["human"] * 6,
    "HWI-ST373:375:C3172ACXX:7": ["human", "human", "mouse", "mouse"],
    "D4LHBFN1:276:C2HKJACXX:4": ["mouse"] * 6,
    "MONK:312:C2GR3ACXX:6": ["mouse"] * 5,
}


@pytest.fixture
def shown(monkeypatch):
    bundles = []
    monkeypatch.setattr(plots, "show", lambda bundle, **kwargs: bundles.append(bundle))
    return bundles


def lines(capsys):
    return capsys.readouterr().out.strip().splitlines()


def samples_of_encode():
    return pd.DataFrame([{"lane": lane, "species": species} for lane, held in LANES.items() for species in held])


def test_names_the_lanes_that_hold_one_species_and_the_lane_that_holds_both(capsys):
    table = whybook.confounded(samples_of_encode(), "lane", "species")
    assert lines(capsys) == [
        "4 of 5 levels of lane hold one species only.",
        "lane HWI-ST373:375:C3172ACXX:7 holds both human and mouse: compare the groups inside it.",
    ]
    assert table.loc["HWI-ST373:375:C3172ACXX:7"].tolist() == [2, 2, 4]
    assert list(table.columns) == ["human", "mouse", "rows"]


def test_names_the_batch_that_holds_meconium_only_and_the_batch_that_holds_every_type(capsys):
    types = ["meconium"] * 49 + ["kidney"] * 16 + ["room air swab"] * 19 + ["extraction buffer"] * 11
    kept = pd.DataFrame({"batch": ["first"] * 79 + ["second"] * len(types), "type": ["meconium"] * 79 + types})
    whybook.confounded(kept, "batch", "type")
    assert lines(capsys) == [
        "1 of 2 levels of batch holds one type only: first holds meconium only.",
        "batch second holds every level of type: compare the groups inside it.",
    ]


def test_says_that_no_level_holds_both_groups_when_each_lane_holds_one(capsys):
    apart = pd.DataFrame({"lane": ["L1"] * 4 + ["L2"] * 4, "species": ["human"] * 4 + ["mouse"] * 4})
    whybook.confounded(apart, "lane", "species")
    assert lines(capsys) == [
        "2 of 2 levels of lane hold one species only: L1 holds human only; L2 holds mouse only.",
        "No level of lane holds both human and mouse: no comparison of the groups is free of lane.",
    ]


def test_a_batch_that_crosses_the_groups_evenly_gets_no_alarm(capsys):
    even = pd.DataFrame({"plate": np.repeat(["P1", "P2", "P3", "P4"], 12), "arm": np.tile(["drug", "placebo"], 24)})
    whybook.confounded(even, "plate", "arm")
    assert lines(capsys) == [
        "Every level of plate holds both drug and placebo, in about the same shares.",
        "arm placebo is 50% of the rows of each level of plate.",
    ]


def test_a_batch_that_holds_every_group_in_different_shares_says_how_different(capsys):
    uneven = pd.DataFrame({"plate": ["P1"] * 20 + ["P2"] * 20, "arm": ["drug"] * 18 + ["placebo"] * 2 + ["drug"] * 4 + ["placebo"] * 16})
    whybook.confounded(uneven, "plate", "arm")
    assert lines(capsys) == [
        "Every level of plate holds both drug and placebo, in different shares.",
        "The share of arm placebo runs from 10% in plate P1 to 80% in plate P2.",
    ]


def test_names_a_level_that_lacks_some_groups(capsys):
    three = pd.DataFrame({"site": ["A"] * 6 + ["B"] * 6 + ["C"] * 6, "arm": ["low", "high", "placebo"] * 2 + ["low", "high"] * 3 + ["placebo"] * 6})
    whybook.confounded(three, "site", "arm")
    assert lines(capsys) == [
        "1 of 3 levels of site holds one arm only: C holds placebo only.",
        "1 of 3 levels of site lacks some levels of arm: B has no placebo.",
        "site A holds every level of arm: compare the groups inside it.",
    ]


def test_a_batch_of_one_level_cannot_stand_in_for_the_groups(capsys):
    whybook.confounded(pd.DataFrame({"lane": ["L1"] * 4, "species": ["human", "mouse"] * 2}), "lane", "species")
    assert lines(capsys) == ["Every row has one level of lane, L1: lane cannot stand in for species."]


def test_a_plate_of_whole_numbers_with_a_missing_value_names_its_levels_as_whole_numbers(capsys):
    plates = pd.DataFrame({"plate": [1.0, 1.0, 2.0, 2.0, np.nan], "arm": ["a", "a", "b", "b", "a"]})
    table = whybook.confounded(plates, "plate", "arm")
    assert lines(capsys)[0] == "2 of 2 levels of plate hold one arm only: 1 holds a only; 2 holds b only."
    assert table["rows"].tolist() == [2, 2]


def fetal_gut():
    """The first principal component of the fetal gut table, with a second measure of noise: its own first component."""
    data = json.loads((DATA / "fetal_gut_pc1.json").read_text())
    noise = np.random.default_rng(0).normal(scale=0.01, size=len(data["pc1"]))
    return pd.DataFrame([data["pc1"], noise], columns=data["samples"])


def test_names_the_shift_of_the_fetal_gut_table_after_sample_80(capsys, shown):
    table = whybook.sample_order(fetal_gut())
    printed = lines(capsys)
    assert printed[0] == "The profile shifts most after sample 80 of 210, 1616L:"
    assert printed[1].startswith("PC1 (> 99.9% of the variance) averages 11.82 up to it and -7.27")
    assert printed[1].endswith("(Pettitt's p < 0.001).")
    assert printed[2] == "PC1 follows the order of the samples: Spearman's rho = -0.41 (p < 0.001)."
    assert table.loc["up to 1616L", ["samples", "first", "last"]].tolist() == [80, "1519D", "1616L"]
    assert table.loc["after 1616L", ["samples", "first", "last"]].tolist() == [130, "1619D", "MOCK3"]


def test_draws_the_first_two_components_against_the_place_of_each_sample(shown):
    whybook.sample_order(fetal_gut())
    first, second = (bundle[_display.PLOT_MIME] for bundle in shown)
    assert (first["kind"], first["x"]["field"], first["y"]["field"]) == ("scatter", "place", "PC1")
    assert second["y"]["field"] == "PC2"
    assert first["groups"] == ["after 1616L", "up to 1616L"]
    assert len(first["points"]) == 210


def test_samples_in_no_order_get_no_shift(capsys, shown):
    noise = pd.DataFrame(np.random.default_rng(1).normal(size=(300, 40)))
    whybook.sample_order(noise, samples="rows")
    printed = lines(capsys)
    assert printed[0] == "No place in the order of the 300 samples splits the profile clearly: the largest step"
    assert printed[2].startswith("PC1 does not follow the order of the samples steadily: Spearman's rho = ")


def mice():
    """Mice in rows, numbered from 1 in each of two rounds, with 12 measures; the second round measures higher."""
    rng = np.random.default_rng(2)
    frame = pd.DataFrame(rng.normal(size=(40, 12)), columns=[f"assay_{name}" for name in "abcdefghijkl"])
    frame.iloc[20:] += 3
    frame.insert(0, "MouseID", list(range(1, 21)) * 2)
    frame.insert(1, "Donor", ["C1", "A2"] * 20)
    return frame


def test_samples_in_rows_are_named_by_their_label(capsys, shown):
    whybook.sample_order(mice(), samples="rows", label="MouseID", standardise=True)
    printed = lines(capsys)
    assert printed[0] == "The profile shifts most after sample 20 of 40, MouseID 20:"
    assert printed[-1] == "Principal components of 12 measures, over 40 samples, each scaled to a standard deviation of 1."


def test_an_order_column_sorts_the_samples_first(capsys, shown):
    shuffled = mice().assign(order=list(range(40))).sample(frac=1, random_state=3)
    whybook.sample_order(shuffled, samples="rows", label="MouseID", order="order", standardise=True)
    assert lines(capsys)[0] == "The profile shifts most after sample 20 of 40, MouseID 20:"


def test_leaves_out_a_measure_that_most_samples_lack_and_the_samples_that_lack_another(capsys, shown):
    frame = mice()
    frame["assay_rare"] = np.nan
    frame.loc[0, "assay_rare"] = 1.0
    frame.loc[5, "assay_a"] = np.nan
    whybook.sample_order(frame, samples="rows", label="MouseID", standardise=True)
    assert lines(capsys)[-1] == (
        "Principal components of 12 of 13 measures, over 39 of 40 samples, each scaled to a standard deviation of 1: the others lack values or do not vary."
    )


def test_too_few_samples_give_no_order(capsys):
    table = whybook.sample_order(pd.DataFrame(np.arange(15.0).reshape(3, 5)))
    assert lines(capsys) == ["5 samples with 3 measures that vary: too few to read an order from."]
    assert table.empty


def test_counts_each_patient_once_when_the_site_and_the_arm_stay_the_same_within_a_patient(capsys):
    # Three patients of site north, one with ten weeks: by rows, arm B would be 10 of 12 of north.
    weeks = pd.DataFrame(
        {
            "patient_id": ["P1"] * 10 + ["P2", "P3"] + ["P4", "P5", "P6"],
            "site": ["north"] * 12 + ["south"] * 3,
            "arm": ["B"] * 10 + ["A", "A"] + ["A", "B", "B"],
        }
    )
    table = whybook.confounded(weeks, "site", "arm", unit="patient_id")
    assert lines(capsys) == [
        "Every level of site holds both A and B, in different shares.",
        "The share of arm B runs from 33% in site north to 67% in site south.",
    ]
    assert table["patients"].tolist() == [3, 3]
