"""`wowlab talents show` (the list of saved plans) names the nodes a plan
holds that its tree no longer has (`stray_nodes`, M25-52).

A plan is saved against one build; a later build may drop or move a node.
The list says which of a plan's nodes the tree lacks at the build it was
checked against, in `--json` and in its text line.

The tables are `test_cli_talents.py`'s recorded wago tables of build
1.60.1.70058 (provenance in the fixtures index), served through its
stand-in source. Each plan with a node the tree lacks is written into the
redirected store by the test (constructed: node ids no tree of that build
holds). Nothing reads or writes a real install.
"""

from __future__ import annotations

from pathlib import Path

import test_cli_talents as base
from test_cli_talents import BUILD, RANKED, TREE, _json, _save, ok

from wowlab_core import cli, talents, talentstore

user_data = base.user_data
no_install = base.no_install
source = base.source

GONE = (999_999_001, 999_999_002)  # constructed: ids no tree of BUILD has


def _with_gone(name: str, *, imported: bool = False) -> None:
    """Save `name` with RANKED at 1, then add the GONE nodes to its file."""
    assert _save(name, f"{RANKED}=1").exit_code == 0
    store = talentstore.PlanStore()
    saved = store.load(name)
    plan = saved.plan.model_copy(
        update={
            "nodes": (
                *saved.plan.nodes,
                *(talents.PlanNode(node=n, rank=1) for n in reversed(GONE)),
            ),
            "imported": imported,
        }
    )
    store.save(saved.model_copy(update={"plan": plan}), replace=True)


def test_a_plan_whose_tree_has_every_node_lists_none(user_data: Path) -> None:
    assert _save("whole", f"{RANKED}=4").exit_code == 0
    listing = _json(cli.TalentsListReport, "talents", "show", "--build", BUILD)
    assert [(p.name, p.stray_nodes) for p in listing.plans] == [("whole", [])]
    assert "no longer has" not in ok("talents", "show", "--build", BUILD).stdout


def test_constructed_the_nodes_the_tree_lacks_are_listed_in_id_order(user_data: Path) -> None:
    _with_gone("typed")
    _with_gone("from-char", imported=True)
    listing = _json(cli.TalentsListReport, "talents", "show", "--build", BUILD)
    by_name = {p.name: p for p in listing.plans}
    assert by_name["typed"].stray_nodes == list(GONE)
    assert by_name["from-char"].stray_nodes == list(GONE)
    # A typed plan is refused for them; an imported one only noted.
    assert by_name["typed"].refused and not by_name["from-char"].refused
    text = ok("talents", "show", "--build", BUILD).stdout
    line = f"nodes the tree no longer has: {GONE[0]}, {GONE[1]}"
    assert f"  typed  tree {TREE}, 3 nodes ranked" in text
    assert text.count(line) == 2


def test_constructed_one_node_reads_as_one(user_data: Path) -> None:
    assert _save("one", f"{RANKED}=1").exit_code == 0
    store = talentstore.PlanStore()
    saved = store.load("one")
    plan = saved.plan.model_copy(
        update={"nodes": (*saved.plan.nodes, talents.PlanNode(node=GONE[0], rank=1))}
    )
    store.save(saved.model_copy(update={"plan": plan}), replace=True)
    text = ok("talents", "show", "--build", BUILD).stdout
    assert f"; node the tree no longer has: {GONE[0]}\n" in text
