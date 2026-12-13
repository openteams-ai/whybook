"""The helpers of whybook/design.py, which answer the batch rule, the order rule, the rule of a date code, the survey rule and the rule of repeated units (design iterations 1.163, 1.164, 1.170, 1.171 and 1.172).

``confounded`` names the levels of a batch that hold one group only, and
those that hold every group, as the ENCODE comparison of human and mouse
tissues needs: 4 of its 5 lanes held one species. ``sample_order`` names the
place where the profile of a table of samples shifts most, as the fetal gut
table of Rackaityte et al. needs: after sample 80, 1616L. ``code_in_ids``
finds a date inside sample IDs and says which groups share no code, as
PanSeer needs: no pre-diagnosis sample shares a code with a healthy sample.
``weighted`` refits a model with the weights and the clusters of a survey,
as the BRFSS runs of data-to-paper need. ``unit_repeats`` says how the rows
repeat a unit and compares the groups on the means of each unit, as the
mice of 8 donors need. ``nesting`` and ``combinations`` answer whether two
columns are nested or crossed, and which of their combinations hold rows.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import whybook
from whybook import _display, design, plots

DATA = Path(__file__).parent / "data"
ID_CASES = json.loads((DATA / "id_codes.json").read_text())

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


# A date inside sample IDs.


@pytest.mark.parametrize("case", ID_CASES, ids=[case["case"] for case in ID_CASES])
def test_finds_the_date_inside_the_ids_where_the_kernels_listing_finds_it(case):
    found = design.id_date(case["ids"])
    expected = case["found"]
    assert ((found.format, found.digits, found.run) if found else None) == ((expected["format"], expected["digits"], expected["run"]) if expected else None)


def panseer_lists():
    """Lists of IDs with the codes of PanSeer's groups and their counts of samples, each code numbering its samples on."""
    groups = {
        "healthy": {"180309": 2, "180316": 48, "180323": 37, "180410": 21, "180417": 31, "180424": 17, "180703": 10, "180706": 13, "181128": 93, "181205": 142},
        "post_diagnosis": {"171221": 11, "180504": 68, "180508": 51, "180510": 83, "181205": 10},
        "pre_diagnosis": {"180123": 24, "180513": 109, "180516": 58},
    }
    serials: dict[str, int] = {}
    lists = {}
    for name, codes in groups.items():
        ids = []
        for code, count in codes.items():
            for _ in range(count):
                serials[code] = serials.get(code, 0) + 1
                ids.append(f"TSH-PL{code}{serials[code]:03d}")
        lists[name] = ids
    return lists


def test_says_which_groups_of_panseer_share_no_code(capsys):
    table = whybook.code_in_ids(panseer_lists())
    assert lines(capsys) == [
        "In the 828 IDs, the first 6 of the 9 digits after TSH-PL read as a date, YYMMDD: 17 codes from 2017-12-21 to 2018-12-05.",
        "16 of 17 codes hold one group only.",
        "10 post_diagnosis samples share code 181205 with 142 healthy samples.",
        "No pre_diagnosis sample shares a code with any healthy sample.",
        "No pre_diagnosis sample shares a code with any post_diagnosis sample.",
    ]
    assert table.loc["181205"].tolist() == [142, 10, 0, 152]
    assert list(table.columns) == ["healthy", "post_diagnosis", "pre_diagnosis", "samples"]


def test_names_the_levels_of_the_column_of_a_frame_whose_index_holds_the_ids(capsys):
    lists = panseer_lists()
    ids = [item for items in lists.values() for item in items]
    info = pd.DataFrame({"Sample Type": ["Healthy"] * 414 + ["Post-Diagnosis"] * 223 + ["Pre-Diagnosis"] * 191}, index=ids)
    table = whybook.code_in_ids(info, "Sample Type")
    assert lines(capsys)[2] == "10 Post-Diagnosis samples share code 181205 with 142 Healthy samples."
    assert list(table.columns) == ["Healthy", "Post-Diagnosis", "Pre-Diagnosis", "samples"]


def test_reads_the_ids_of_a_column(capsys):
    lists = panseer_lists()
    sheet = pd.DataFrame({"sample": lists["healthy"] + lists["pre_diagnosis"], "group": ["healthy"] * 414 + ["pre"] * 191})
    whybook.code_in_ids(sheet, "group", ids="sample")
    assert lines(capsys)[-1] == "No pre sample shares a code with any healthy sample."


def test_counts_a_sample_on_many_rows_of_a_long_table_once(capsys):
    lists = panseer_lists()
    ids = lists["healthy"] + lists["post_diagnosis"]
    long = pd.DataFrame({"sample": ids * 3, "group": (["healthy"] * 414 + ["post"] * 223) * 3, "gene": ["A"] * 637 + ["B"] * 637 + ["C"] * 637})
    table = whybook.code_in_ids(long, "group", ids="sample")
    assert lines(capsys)[0] == "In the 637 IDs, the first 6 of the 9 digits after TSH-PL read as a date, YYMMDD: 14 codes from 2017-12-21 to 2018-12-05."
    assert table.loc["181205"].tolist() == [142, 10, 152]


def test_says_that_a_code_of_its_own_for_each_group_is_the_groups_label(capsys):
    whybook.code_in_ids({"case": [f"S180513{n:03d}" for n in range(20)], "control": [f"S180514{n:03d}" for n in range(20)]})
    assert lines(capsys)[1:] == [
        "Each group has a code of its own, and each code one group: the code is the group's label, so the IDs cannot tell a batch from the groups."
    ]


def test_finds_no_batch_where_every_code_holds_both_groups_evenly(capsys):
    days = ("180513", "180514")
    whybook.code_in_ids({"case": [f"S{d}{n:03d}" for d in days for n in range(20)], "control": [f"S{d}{n:03d}" for d in days for n in range(20, 40)]})
    assert lines(capsys)[1:] == ["Every code holds both case and control, in about the same shares."]


def test_leaves_out_the_ids_of_another_form_and_says_how_many(capsys):
    lists = panseer_lists()
    whybook.code_in_ids({"healthy": lists["healthy"] + [f"BC_Lung_ND{n}" for n in range(1, 9)], "pre_diagnosis": lists["pre_diagnosis"]})
    assert lines(capsys)[:2] == [
        "In 605 IDs, the first 6 of the 9 digits after TSH-PL read as a date, YYMMDD: 13 codes from 2018-01-23 to 2018-12-05.",
        "The other 8 IDs have another form, and the table leaves them out.",
    ]


def test_says_when_the_ids_hold_no_date(capsys):
    table = whybook.code_in_ids({"case": [f"CASE{n:02d}" for n in range(10)], "control": [f"CTRL{n:02d}" for n in range(10)]})
    assert lines(capsys) == ["No date sits in one place in the 20 IDs: the IDs hold no date code."]
    assert table.empty


def test_names_the_place_of_a_date_after_another_number(capsys):
    whybook.code_in_ids({"a": [f"P{p:02d}_20180513" for p in range(10)], "b": [f"P{p:02d}_20180611" for p in range(10, 20)]})
    assert lines(capsys)[0] == "In the 20 IDs, the 8 digits of the second number in each ID read as a date, YYYYMMDD: 2 codes from 2018-05-13 to 2018-06-11."


# Survey weights.


def survey(seed=1, rows=1000):
    """Respondents of a survey that samples group b ten times as often as its share: the weights undo it.

    In group b, the outcome rises with x; in group a, it does not. The
    unweighted fit sees mostly b, and the weighted one mostly a.
    """
    rng = np.random.default_rng(seed)
    group = rng.choice(["a", "b"], size=rows, p=[0.3, 0.7])
    x = rng.normal(size=rows)
    slope = np.where(group == "a", 0.0, 0.4)
    y = (rng.random(rows) < 1 / (1 + np.exp(-(slope * x - 1)))).astype(int)
    weight = np.where(group == "a", 2000.0, 200.0) * rng.uniform(0.5, 2.0, rows)
    strata = rng.integers(1, 21, rows)
    psu = strata * 100 + rng.integers(1, 6, rows)
    return pd.DataFrame({"y": y, "x": x, "group": group, "_LLCPWT": weight, "_STSTR": strata, "_PSU": psu})


def test_refits_a_model_with_the_weights_and_the_clusters_and_names_the_term_that_crosses_005(capsys):
    import statsmodels.formula.api as smf

    df = survey()
    model = smf.logit("y ~ x", data=df).fit(disp=0)
    table = whybook.weighted(df, "_LLCPWT", strata="_STSTR", psu="_PSU", model=model)
    printed = lines(capsys)
    assert printed == [
        "The weights _LLCPWT run from 100.9 to 3,988.3 in the 1,000 rows of the model.",
        "y is 32.0% weighted, and 30.7% unweighted.",
        "The standard errors are clustered on 100 PSUs of _PSU within the strata of _STSTR.",
        "1 of 1 term crosses p = 0.05 or changes sign with the weights and the clusters:",
        "x: 0.2857 (p < 0.001) as fitted, and 0.003014 (SE 0.1147, p = 0.98) with the design.",
    ]
    assert list(table.columns) == ["estimate", "SE", "p", "weighted estimate", "weighted SE", "weighted p"]
    assert list(table.index) == ["Intercept", "x"]


@pytest.mark.filterwarnings("ignore:cov_type not fully supported with var_weights")
def test_the_refit_matches_a_glm_with_scaled_weights_and_errors_clustered_on_the_psus_within_strata():
    import statsmodels.api as sm
    import statsmodels.formula.api as smf

    df = survey()
    model = smf.logit("y ~ x + group", data=df).fit(disp=0)
    table = whybook.weighted(df, "_LLCPWT", strata="_STSTR", psu="_PSU", model=model)
    clusters = pd.factorize(df["_STSTR"].astype(str) + "-" + df["_PSU"].astype(str))[0]
    expected = smf.glm("y ~ x + group", data=df, family=sm.families.Binomial(), var_weights=df["_LLCPWT"] / df["_LLCPWT"].mean()).fit(
        cov_type="cluster", cov_kwds={"groups": clusters}
    )
    assert np.allclose(table["weighted estimate"], expected.params)
    assert np.allclose(table["weighted SE"], expected.bse)


def test_refits_a_model_fitted_on_arrays_on_the_rows_of_a_part_of_the_frame(capsys):
    import statsmodels.api as sm

    df = survey()
    kept = df[df["x"] > -2]
    result = sm.Logit(kept["y"], sm.add_constant(kept[["x"]])).fit(disp=0)
    table = whybook.weighted(df, "_LLCPWT", strata="_STSTR", psu="_PSU", model=result)
    assert lines(capsys)[0].endswith(f"in the {len(kept):,} rows of the model.")
    assert list(table.index) == ["const", "x"]


def test_names_no_term_when_the_weights_change_no_conclusion(capsys):
    import statsmodels.formula.api as smf

    df = survey()
    df["_LLCPWT"] = 500.0
    whybook.weighted(df, "_LLCPWT", psu="_PSU", model=smf.ols("y ~ x", data=df).fit())
    assert lines(capsys)[-2:] == ["The standard errors are clustered on 100 PSUs of _PSU.", "No term crosses p = 0.05 or changes sign with the weights and the clusters."]


def test_a_weight_alone_gets_robust_errors_and_no_clusters(capsys):
    import statsmodels.formula.api as smf

    df = survey()
    whybook.weighted(df, "_LLCPWT", model=smf.logit("y ~ x", data=df).fit(disp=0))
    assert lines(capsys)[2:4] == [
        "With no PSUs, the standard errors are robust (HC1) and not clustered.",
        "1 of 1 term crosses p = 0.05 or changes sign with the weights:",
    ]


def test_gives_the_weighted_and_unweighted_share_of_an_outcome_in_each_group(capsys):
    table = whybook.weighted(survey(), "_LLCPWT", strata="_STSTR", psu="_PSU", outcome="y", by="group")
    assert lines(capsys)[1:] == ["group a: y is 32.5% weighted, and 32.0% unweighted.", "group b: y is 29.8% weighted, and 30.1% unweighted."]
    assert table["rows"].tolist() == [303, 697]


def test_a_model_fitted_on_other_rows_raises_an_error_that_names_one():
    import statsmodels.formula.api as smf

    df = survey()
    model = smf.logit("y ~ x", data=df).fit(disp=0)
    with pytest.raises(ValueError, match="rows of the model are not in the frame"):
        whybook.weighted(df.iloc[:100], "_LLCPWT", model=model)


def donor_mice(seed=3):
    """8 donors, 5 with ASD and 3 without, 10 to 20 mice each, and marbles buried with a level of each donor's own."""
    rng = np.random.default_rng(seed)
    rows = []
    for donor in range(8):
        diagnosis = "ASD" if donor < 5 else "NT"
        level = rng.normal(0, 1.5) + (1.0 if diagnosis == "ASD" else 0.0)
        for _ in range(int(rng.integers(10, 21))):
            rows.append({"Donor": f"D{donor + 1}", "ASD_diagnosis": diagnosis, "Gender": rng.choice(["M", "F"]), "MB_buried": 8 + level + rng.normal(0, 2)})
    return pd.DataFrame(rows)


def joined_workers(seed=4):
    """300 workers with 1 to 6 intervals each, and the worker's own count of symptoms on every interval, as a join gives it."""
    rng = np.random.default_rng(seed)
    rows = []
    for worker in range(300):
        group = bool(rng.random() < 0.4)
        symptoms = int(rng.poisson(3 + (1 if group else 0)))
        age = int(rng.integers(20, 65))
        for interval in range(int(rng.integers(1, 7))):
            rows.append({"ID": worker, "group_N": group, "age": age, "contact": float(rng.random() < 0.5), "symptom_number": symptoms, "interval": interval})
    return pd.DataFrame(rows)


def test_unit_repeats_compares_the_diagnoses_on_the_mice_and_on_the_means_of_each_donor(capsys):
    table = whybook.unit_repeats(donor_mice(), "Donor", "MB_buried", by="ASD_diagnosis")
    assert lines(capsys) == [
        "125 rows of 8 Donors: 10 to 20 rows each, median 17.",
        "Each Donor has one ASD_diagnosis: ASD holds 5 Donors and NT holds 3.",
        "Within each level of ASD_diagnosis, 44% of the variance of MB_buried lies between the Donors (ICC 0.44, 95% CI 0.22 to 0.78).",
        "So the 125 rows count as about 16 independent rows (design effect 7.7).",
        "ASD_diagnosis on the 125 rows, Welch's t test: p < 0.001.",
        "The same test on the 8 Donor means: p = 0.16.",
    ]
    assert table["n"].tolist() == [125, 8]


def test_unit_repeats_takes_the_test_of_the_notebook(capsys):
    whybook.unit_repeats(donor_mice(), "Donor", "MB_buried", by="ASD_diagnosis", test="t")
    assert lines(capsys)[-2:] == ["ASD_diagnosis on the 125 rows, Student's t test: p < 0.001.", "The same test on the 8 Donor means: p = 0.12."]


def test_unit_repeats_says_that_an_outcome_copied_on_every_row_of_a_worker_lies_between_the_workers(capsys):
    table = whybook.unit_repeats(joined_workers(), "ID", "symptom_number")
    assert lines(capsys) == [
        "1,027 rows of 300 IDs: 1 to 6 rows each, median 3.",
        "symptom_number is the same in every row of an ID: all of its variance lies between the IDs.",
        "So the 1,027 rows count as about 243 independent rows (design effect 4.2).",
    ]
    assert table.loc["symptom_number", "independent rows"] == 243


def test_unit_repeats_refits_a_model_on_the_means_of_each_unit(capsys):
    import statsmodels.formula.api as smf

    frame = joined_workers()
    table = whybook.unit_repeats(frame, "ID", model=smf.ols("symptom_number ~ group_N + age + contact", data=frame).fit())
    assert lines(capsys)[1:] == [
        "Each ID has one group_N and age.",
        "symptom_number is the same in every row of an ID: all of its variance lies between the IDs.",
        "So the 1,027 rows count as about 243 independent rows (design effect 4.2).",
        "No term crosses p = 0.05 or changes sign on the 300 ID means.",
        "group_N[T.True]: 0.9924 (p < 0.001) on the rows, and 0.8901 (p < 0.001) on the means.",
        "contact: -0.07541 (p = 0.52) on the rows, and -0.2714 (p = 0.44) on the means.",
        "age: -0.0007083 (p = 0.87) on the rows, and -0.0006208 (p = 0.94) on the means.",
    ]
    assert list(table.index) == ["Intercept", "group_N[T.True]", "age", "contact"]


@pytest.mark.parametrize(
    "terms, said",
    [
        ("group_N + age + sex + site", "All 4 columns of the model's terms stay the same within each ID, such as group_N, age and sex."),
        ("group_N + age + sex + site + contact", "4 of the 5 columns of the model's terms stay the same within each ID, such as group_N, age and sex."),
    ],
)
def test_unit_repeats_counts_the_columns_of_the_model_that_stay_the_same_within_each_unit(capsys, terms, said):
    import statsmodels.formula.api as smf

    frame = joined_workers().assign(sex=lambda rows: rows["ID"] % 2 == 0, site=lambda rows: rows["ID"] % 3)
    whybook.unit_repeats(frame, "ID", model=smf.ols(f"symptom_number ~ {terms}", data=frame).fit())
    assert lines(capsys)[1] == said


def test_unit_repeats_counts_the_terms_that_only_the_table_holds(capsys):
    import statsmodels.formula.api as smf

    rng = np.random.default_rng(19)
    workers = pd.DataFrame({"ID": range(60), **{f"x{i}": rng.normal(size=60) for i in range(1, 6)}})
    workers["y"] = 0.25 * workers[[f"x{i}" for i in range(1, 6)]].sum(axis=1) + rng.normal(size=60)
    frame = workers.loc[workers.index.repeat(6)].reset_index(drop=True)
    whybook.unit_repeats(frame, "ID", model=smf.ols("y ~ x1 + x2 + x3 + x4 + x5", data=frame).fit())
    printed = lines(capsys)
    assert printed[4] == "5 of 5 terms cross p = 0.05 or change sign on the 60 ID means:"
    assert printed[5:] == [
        "x1: 0.2099 (p = 0.0021) on the rows, and 0.2099 (p = 0.23) on the means.",
        "x2: 0.2169 (p < 0.001) on the rows, and 0.2169 (p = 0.12) on the means.",
        "x3: 0.3145 (p < 0.001) on the rows, and 0.3145 (p = 0.092) on the means.",
        "And 2 more, in the table.",
    ]


def test_unit_repeats_leaves_a_term_of_text_that_varies_within_the_donors_out_of_the_refit(capsys):
    import statsmodels.formula.api as smf

    frame = donor_mice()
    table = whybook.unit_repeats(frame, "Donor", model=smf.ols("MB_buried ~ ASD_diagnosis + Gender", data=frame).fit())
    assert "Gender varies within the Donors, and the model of their means leaves it out." in lines(capsys)
    assert list(table.index) == ["Intercept", "ASD_diagnosis[T.NT]"]


def test_unit_repeats_compares_the_groups_of_a_mapping_of_frames(capsys):
    frame = donor_mice()
    whybook.unit_repeats({"ASD": frame[frame["ASD_diagnosis"] == "ASD"], "NT": frame[frame["ASD_diagnosis"] == "NT"]}, "Donor", "MB_buried", test="mannwhitneyu")
    printed = lines(capsys)
    assert printed[1] == "Each Donor has one group: ASD holds 5 Donors and NT holds 3."
    assert printed[-2:] == ["ASD and NT on the 125 rows, the Mann-Whitney U test: p < 0.001.", "The same test on the 8 Donor means: p = 0.14."]


def test_unit_repeats_says_that_a_long_table_has_a_row_of_each_patient_per_week(capsys):
    weeks = pd.DataFrame({"patient_id": [patient for patient in range(40) for _ in range(6)], "week": list(range(6)) * 40})
    weeks["pain"] = weeks["patient_id"] % 7 + weeks["week"] * 0.5
    whybook.unit_repeats(weeks, "patient_id", "pain")
    assert lines(capsys)[:2] == ["240 rows of 40 patients, 6 each.", "Each patient has one row per week: a long table of measures over week."]


def test_unit_repeats_of_units_of_one_row_each_says_that_no_row_repeats_one(capsys):
    whybook.unit_repeats(pd.DataFrame({"person": range(10), "y": range(10)}), "person", "y")
    assert lines(capsys) == ["10 rows of 10 persons: no person has two rows, so no row repeats one."]


def test_nesting_says_that_each_mouse_sits_in_one_donor(capsys):
    mice = pd.DataFrame({"MouseID": [f"M{i}" for i in range(75)], "Donor": [f"D{i % 8}" for i in range(75)]})
    table = whybook.nesting(mice, "MouseID", "Donor")
    assert lines(capsys) == [
        "Each of the 75 levels of MouseID sits in one level of Donor: MouseID is nested in Donor.",
        "Each level of Donor holds 9 to 10 levels of MouseID.",
    ]
    assert table["levels of Donor"].eq(1).all()
    assert table.loc["M9", "Donor"] == "D1"


def test_nesting_names_the_donors_that_each_diagnosis_holds(capsys):
    donors = pd.DataFrame({"Donor": [f"D{i}" for i in range(8) for _ in range(3)], "ASD_diagnosis": ["ASD"] * 15 + ["NT"] * 9})
    whybook.nesting(donors, "Donor", "ASD_diagnosis")
    assert lines(capsys) == [
        "Each of the 8 levels of Donor sits in one level of ASD_diagnosis: Donor is nested in ASD_diagnosis.",
        "ASD holds 5 and NT holds 3 levels of Donor.",
    ]


def test_nesting_says_which_column_is_nested_in_which(capsys):
    donors = pd.DataFrame({"Donor": [f"D{i}" for i in range(8) for _ in range(3)], "ASD_diagnosis": ["ASD"] * 15 + ["NT"] * 9})
    whybook.nesting(donors, "ASD_diagnosis", "Donor")
    assert lines(capsys) == [
        "ASD_diagnosis is not nested in Donor: each of the 8 levels of Donor sits in one level of ASD_diagnosis, so Donor is nested in ASD_diagnosis."
    ]


def test_nesting_says_that_donor_and_treatment_are_crossed(capsys):
    given = pd.DataFrame({"Donor": [f"D{i}" for i in range(8) for _ in range(4)], "treatment": ["a", "b"] * 16})
    whybook.nesting(given, "Donor", "treatment")
    assert lines(capsys) == ["Donor and treatment are crossed: each level of Donor has both a and b."]


def test_nesting_counts_the_levels_of_a_mixed_result(capsys):
    given = pd.DataFrame({"Donor": ["D1"] * 4 + ["D2"] * 4 + ["D3"] * 2, "treatment": ["a", "b", "a", "b", "a", "a", "a", "a", "b", "b"]})
    whybook.nesting(given, "Donor", "treatment")
    assert lines(capsys) == ["Donor is neither nested in treatment nor crossed with it: of the 3 levels of Donor, 2 meet one level of treatment and 1 meets both."]


def test_combinations_names_the_combinations_that_hold_no_row(capsys):
    given = pd.DataFrame({"Donor": ["D1"] * 4 + ["D2"] * 4 + ["D3"] * 2, "treatment": ["a", "b", "a", "b", "a", "a", "a", "a", "b", "b"]})
    table = whybook.combinations(given, "Donor", "treatment")
    assert lines(capsys) == ["2 of 6 combinations of Donor and treatment hold no row: D2 with b and D3 with a."]
    assert table.loc["D1"].tolist() == [2, 2, 4]
    assert list(table.columns) == ["a", "b", "rows"]


def test_combinations_says_that_every_combination_holds_rows(capsys):
    given = pd.DataFrame({"Donor": [f"D{i}" for i in range(8) for _ in range(4)], "treatment": ["a", "b"] * 16})
    whybook.combinations(given, "Donor", "treatment")
    assert lines(capsys) == ["Every one of the 16 combinations of Donor and treatment holds rows: 2 rows each."]


def test_combinations_says_that_the_empty_combinations_are_those_of_a_nesting(capsys):
    donors = pd.DataFrame({"Donor": [f"D{i}" for i in range(8) for _ in range(3)], "ASD_diagnosis": ["ASD"] * 15 + ["NT"] * 9})
    whybook.combinations(donors, "Donor", "ASD_diagnosis")
    assert lines(capsys) == [
        "8 of 16 combinations of Donor and ASD_diagnosis hold no row.",
        "Each level of Donor meets one level of ASD_diagnosis: the empty combinations are those of a nesting.",
    ]
