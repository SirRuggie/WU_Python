"""Main no-weight placement rules over synthetic planner inputs."""
import copy

import pytest

from cwl_web.auto_placement import auto_plan


def account(tag, weight=None, owner=None, th=16, **changes):
    return {
        "tag": tag, "user_id": owner or tag, "pool": "main",
        "assigned_clan_tag": None, "kept": False, "roster_filler": False,
        "manual_weight": weight, "effective_weight": weight,
        "source_status": "missing", "town_hall": th,
    } | changes


def clan(tag="#A", **changes):
    return {
        "tag": tag, "pool": "main", "capacity": 30, "assigned_count": 0,
        "archived": False, "min_weight": None, "max_weight": None,
    } | changes


def tags(plan):
    return [move["tag"] for move in plan[0]]


def test_main_live_case_places_all_28_without_changing_inputs():
    accounts = [account(f"#W{i:02}", 180000-i) for i in range(15)]
    accounts += [account(f"#N{i:02}", th=18-i % 4) for i in range(13)]
    clans = [clan()]
    before = copy.deepcopy((accounts, clans))
    plan = auto_plan(accounts, clans, pool="main")
    assert len(plan[0]) == 28
    assert plan[1:] == ([], [])
    assert tags(plan)[:15] == [item["tag"] for item in accounts[:15]]
    assert (accounts, clans) == before


def test_weighted_first_then_town_hall_and_tag_unknown_last():
    accounts = [account("#Z", 1, th=1), account("#U", th=None),
                account("#B", th=18), account("#A", th=18), account("#C", th=17)]
    plan = auto_plan(accounts, [clan(assigned_count=27)])
    assert tags(plan) == ["#Z", "#A", "#B"]
    assert plan[1] == [{"tag": "#C", "reason": "full"}, {"tag": "#U", "reason": "full"}]


@pytest.mark.parametrize("pool", ["main", "lazy"])
def test_unavailable_source_is_only_placed_for_main(pool):
    accounts = [account("#N", pool=pool, source_status="unavailable")]
    plan = auto_plan(accounts, [clan(pool=pool)], pool=pool)
    assert tags(plan) == (["#N"] if pool == "main" else [])
    assert plan[1] == ([] if pool == "main" else [{"tag": "#N", "reason": "source_unavailable"}])


def test_lazy_missing_weights_remain_skipped():
    plan = auto_plan([account("#N", pool="lazy")], [clan(pool="lazy")], pool="lazy")
    assert plan == ([], [{"tag": "#N", "reason": "missing_weight"}], [])


@pytest.mark.parametrize("bound", [{"min_weight": 100}, {"max_weight": 100}])
def test_ranges_keep_missing_reason_and_any_weight_gets_the_account(bound):
    a = account("#N")
    assert auto_plan([a], [clan(**bound)])[1] == [{"tag": "#N", "reason": "missing_weight"}]
    assert auto_plan([a], [clan(**bound), clan("#B")])[0] == [
        {"tag": "#N", "assigned_clan_tag": "#B"}]


def test_locked_anchor_wins_and_no_weight_siblings_follow_the_member():
    accounts = [
        account("#anchor", 100, owner="one", assigned_clan_tag="#B", kept=True),
        account("#first", owner="one", th=18),
        account("#other", th=17),
        account("#sibling", owner="one", th=2),
    ]
    plan = auto_plan(accounts, [clan(), clan("#B", assigned_count=1)])
    assert plan[0][:2] == [
        {"tag": "#first", "assigned_clan_tag": "#B"},
        {"tag": "#sibling", "assigned_clan_tag": "#B"},
    ]


def test_whole_member_room_precedes_unranked_then_unranked_fill_order():
    accounts = [account("#A", owner="one", th=18), account("#B", owner="one", th=17)]
    clans = [clan("#U", assigned_count=29), clan("#R")]
    plan = auto_plan(accounts, clans, leagues={"#U": "Unranked"})
    assert {move["assigned_clan_tag"] for move in plan[0]} == {"#R"}
    plan = auto_plan([account("#N")], [clan("#U1"), clan("#U2")],
                     leagues={"#U1": "Unranked", "#U2": "Unranked"})
    assert plan[0] == [{"tag": "#N", "assigned_clan_tag": "#U1"}]


def test_assigned_anchor_and_weight_rule_split_are_none_safe():
    accounts = [
        account("#W", 120, owner="one", assigned_clan_tag="#R", kept=True),
        account("#N", owner="one"),
    ]
    plan = auto_plan(accounts, [clan("#R", min_weight=100, assigned_count=1), clan("#A")])
    assert plan[0] == [{"tag": "#N", "assigned_clan_tag": "#A"}]
    assert plan[2] == [{"tag": "#N", "reason": "weight_rule"}]


def test_weighted_sibling_anchors_no_weight_and_leader_range_exception_stays():
    accounts = [account("#W", 150, owner="one"), account("#N", owner="one")]
    plan = auto_plan(accounts, [clan("#A"), clan("#B")])
    assert len({move["assigned_clan_tag"] for move in plan[0]}) == 1
    plan = auto_plan([account("#leader")], [clan(min_weight=100)],
                     leaders={"#leader": "#A"})
    assert plan[0] == [{"tag": "#leader", "assigned_clan_tag": "#A", "leader": True}]


def test_held_fillers_awaiting_and_other_pool_stay_excluded():
    accounts = [account("#held", kept=True), account("#filler", roster_filler=True),
                account("#N"), account("#lazy", pool="lazy")]
    clans = [clan("#awaiting"), clan("#archived", archived=True),
             clan("#bad-size", capacity=None), clan("#lazy", pool="lazy")]
    plan = auto_plan(accounts, clans, pool="main", excluded_clan_tags={"#awaiting"})
    assert plan[0] == []
    assert plan[1] == [{"tag": "#N", "reason": "missing_weight"},
                       {"tag": "#held", "reason": "kept"}]


def test_unweighted_totals_do_not_become_zero_weight_tie_breakers():
    accounts = [account("#W", 100, assigned_clan_tag="#A"), account("#N1", th=18),
                account("#N2", th=17)]
    plan = auto_plan(accounts, [clan("#A", assigned_count=1), clan("#B", assigned_count=0)])
    assert plan[0] == [{"tag": "#N1", "assigned_clan_tag": "#B"},
                       {"tag": "#N2", "assigned_clan_tag": "#B"}]


def test_retained_unavailable_weight_gets_last_place_before_higher_town_hall():
    retained = account("#Z", th=10, manual_weight=None, effective_weight=180000,
                       source_status="unavailable")
    missing = account("#A", th=18)
    plan = auto_plan([missing, retained], [clan(assigned_count=29)])
    assert tags(plan) == ["#Z"]
    assert plan[1] == [{"tag": "#A", "reason": "full"}]


def test_retained_member_cannot_pull_no_weight_sibling_before_other_retained_weights():
    accounts = [
        account("#high", owner="one", th=10, manual_weight=None,
                effective_weight=180000, source_status="unavailable"),
        account("#sibling", owner="one", th=18),
        account("#retained", owner="two", th=9, manual_weight=None,
                effective_weight=170000, source_status="unavailable"),
    ]
    plan = auto_plan(accounts, [clan(assigned_count=28)])
    assert tags(plan) == ["#high", "#retained"]
    assert plan[1] == [{"tag": "#sibling", "reason": "full"}]


def test_retained_weight_cannot_use_a_range_clan():
    retained = account("#N", manual_weight=None, effective_weight=180000,
                       source_status="unavailable")
    plan = auto_plan([retained], [clan(min_weight=170000, max_weight=190000)])
    assert plan == ([], [{"tag": "#N", "reason": "source_unavailable"}], [])


def test_retained_siblings_stay_in_their_part_and_preserve_member_anchor():
    accounts = [
        account("#A", owner="one", manual_weight=None, effective_weight=180000,
                source_status="unavailable"),
        account("#B", owner="two", manual_weight=None, effective_weight=175000,
                source_status="unavailable"),
        account("#C", owner="one", manual_weight=None, effective_weight=170000,
                source_status="unavailable"),
        account("#D", owner="one", th=18),
    ]
    plan = auto_plan(accounts, [clan(), clan("#B")])
    assert tags(plan) == ["#A", "#C", "#B", "#D"]
    assigned = {row["tag"]: row["assigned_clan_tag"] for row in plan[0]}
    assert assigned["#A"] == assigned["#C"] == assigned["#D"]


@pytest.mark.parametrize("manual_weight", [None, 180000])
def test_retained_split_uses_weight_rule_for_a_ranged_anchor_with_free_places(manual_weight):
    accounts = [
        account("#anchor", 180000, owner="one", assigned_clan_tag="#R", kept=True),
        account("#new", owner="one", manual_weight=manual_weight,
                effective_weight=180000, source_status="unavailable"),
    ]
    clans = [clan("#R", capacity=15, assigned_count=1,
                  min_weight=170000, max_weight=190000), clan("#A")]
    plan = auto_plan(accounts, clans)
    if manual_weight is None:
        assert plan[0] == [{"tag": "#new", "assigned_clan_tag": "#A"}]
        assert plan[2] == [{"tag": "#new", "reason": "weight_rule"}]
    else:
        assert plan[0] == [{"tag": "#new", "assigned_clan_tag": "#R"}]
        assert plan[2] == []
