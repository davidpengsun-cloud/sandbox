"""A test pack with declared term families (#709), whose names are none of the demo client's: a scratch copy of the
Thornbury sample pack (insurance), raised to meta-model 1.7.0, with invented terms on Thornbury's own columns.

  premium     head phrases premium and premiums; four term members, three in the underwriting source and one in the
              claims source (hidden from a person who reads underwriting alone); its suggested default is Booked
              Premium, while the pack's alias binds a bare "premium" to Gross Written Premium, a member with a figure,
              and Certified Premium is a member that is not the default
  paid-loss   head phrases paid loss and paid losses; two context members of one term; no default declared
  insured-value
              head phrases tiv and insured value, both naming Insured Value, a term with no figure of its own (no
              measure, no context, no mapped column) that is no member; three term members, Opening TIV (named by its
              term's name alone, and its context's id is the head phrase itself), Audited TIV (the suggested default,
              named by a concept's wording, "audited", a qualifier that may stand apart from its noun) and Ceded TIV (in
              the claims source); what a bare "TIV" measures is read from the declaration

with_dependencies adds what requirement 14 needs, and only where a test asks for it: two grouping phrases that share
the word "zone" (insured zone and policy zone), the policy zone declared valid only under Opening TIV and Ceded TIV of
insured-value, and Ceded TIV, a member of insured-value, declared valid only under Reinstatement Premium of premium. The
pack as write gives it declares no dependency.

Recovered Loss is a term of no family, so what a family adds can be told from what every other term keeps.

tests/unit/test_term_families.py compiles it and tests/integration/test_term_families_served.py serves it.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from kge.pipeline.settings import ROOT

SAMPLE = "thornbury"
PREMIUM = "underwriting.premium.written_premium_usd"
PAID = "claims.payment.paid_usd"
REACHES = ["premium_policy", "policy_insured"]
MEMBERS = (("booked-premium", "Booked Premium", "Premium as the ledger booked it on the day it was written.", PREMIUM, None),
           ("certified-premium", "Certified Premium", "Premium after the month-end close signed it off.", PREMIUM, None),
           ("reinstatement-premium", "Reinstatement Premium", "Premium paid to reinstate cover after a claim.", PAID, None),
           ("opening-tiv", "Opening TIV", "Insured value as the policy stood when it was first bound.", PREMIUM, "tiv"),
           ("audited-tiv", "Audited TIV", "Insured value after the annual audit adjusted it.", PREMIUM, None),
           ("ceded-tiv", "Ceded TIV", "Insured value passed to a reinsurer.", PAID, None))
OUTSIDE = ("recovered-loss", "Recovered Loss", "Loss recovered from a third party after a claim was paid.", PAID, None)
HEAD = ("insured-value", "Insured Value", "What the insurer stands to pay on a policy. A business definition with no figure of "
        "its own: the figures are Opening TIV, Audited TIV and Ceded TIV.")
FAMILIES = [
    {"id": "premium", "head_phrases": ["premium", "premiums"],
     "members": [{"term": "gross-written-premium"}, {"term": "booked-premium"}, {"term": "certified-premium"},
                 {"term": "reinstatement-premium"}],
     "default": {"term": "booked-premium"}},
    {"id": "paid-loss", "head_phrases": ["paid loss", "paid losses"],
     "members": [{"context": "paid_loss_booked"}, {"context": "paid_loss_cash"}]},
    {"id": "insured-value", "head_phrases": ["tiv", "insured value"],
     "members": [{"term": "opening-tiv"}, {"term": "audited-tiv"}, {"term": "ceded-tiv"}],
     "default": {"term": "audited-tiv"}},
]
INSURED_ZONE = "underwriting.insured.state_code"
POLICY_ZONE = "underwriting.policy.line_code"
ZONES = [{"phrase": "by insured zone", "group_by": INSURED_ZONE}, {"phrase": "by policy zone", "group_by": POLICY_ZONE}]
DEPENDENCIES = {
    "insured-value": [{"option": {"group_by": POLICY_ZONE}, "only_under": [{"term": "opening-tiv"}, {"term": "ceded-tiv"}]}],
    "premium": [{"option": {"term": "ceded-tiv"}, "only_under": [{"term": "reinstatement-premium"}]}],
}


def fact(column: str) -> str:
    return column.rsplit(".", 1)[0]


def with_families(pack: dict) -> dict:
    """pack, a Thornbury pack as read, with the families and what they name; returned for chaining."""
    pack["manifest"]["meta_model_version"] = "1.7.0"
    pack["schema"]["meta_model"] = "1.7"
    steward = "Underwriting Data Steward"
    pack["glossary"].append({"id": HEAD[0], "name": HEAD[1], "domain": "Premium", "steward": steward, "definition": HEAD[2],
                             "status": "certified"})
    for term, name, definition, column, context in (*MEMBERS, OUTSIDE):
        table = fact(column).split(".")[1]
        pack["glossary"].append({"id": term, "name": name, "domain": "Premium", "steward": steward,
                                 "definition": definition, "status": "certified"})
        pack["measures"].append({"id": term, "term": term, "column": column, "expression": f"sum({table}.{column.rsplit('.', 1)[1]})",
                                 "aggregation": "sum", "grain": "day", "currency": "USD", "calendar": "calendar",
                                 "conversion": "none"})
        pack["contexts"].append({"id": context or term.replace("-", "_"), "label": name.capitalize(), "description": definition,
                                 "term": term, "measure": term, "fact": fact(column),
                                 **({"reaches": list(REACHES)} if column == PREMIUM and term.endswith("-tiv") else {})})
    for context, label in (("paid_loss_booked", "Paid loss, booked basis"), ("paid_loss_cash", "Paid loss, cash basis")):
        pack["contexts"].append({"id": context, "label": label, "description": label + ".", "term": "paid-loss",
                                 "measure": "paid-loss", "fact": fact(PAID)})
    pack["terminology"]["aliases"] += [
        {"phrase": "premium", "term": "gross-written-premium"}, {"phrase": "premiums", "term": "gross-written-premium"},
        {"phrase": "booked premium", "term": "booked-premium"}, {"phrase": "certified premium", "term": "certified-premium"},
        {"phrase": "reinstatement premium", "term": "reinstatement-premium"},
        {"phrase": "recovered loss", "term": "recovered-loss"}, {"phrase": "tiv", "term": "insured-value"},
        {"phrase": "ceded tiv", "term": "ceded-tiv"}, {"phrase": "state", "group_by": "underwriting.insured.state_code"}]
    pack["terminology"]["concepts"] = [{"id": "audit_basis", "time_mode": "restated", "wordings": ["audited"],
                                        "qualified_terms": [{"noun": "TIV", "term": "audited-tiv"}]}]
    pack["terminology"]["term_families"] = [yaml.safe_load(yaml.safe_dump(family)) for family in FAMILIES]
    return pack


def with_dependencies(pack: dict) -> None:
    """The test pack with its option dependencies declared (DEPENDENCIES) and the two grouping phrases they need."""
    pack["terminology"]["aliases"] += [dict(alias) for alias in ZONES]
    for family in pack["terminology"]["term_families"]:
        if family["id"] in DEPENDENCIES:
            family["dependencies"] = yaml.safe_load(yaml.safe_dump(DEPENDENCIES[family["id"]]))


def undeclared(pack: dict) -> None:
    """The test pack with no family declared: every term, alias and context it has, and no terminology.term_families."""
    del pack["terminology"]["term_families"]


def write(root: Path, edit=None) -> Path:
    """A clients folder under root holding the sample's pack with the families, edit(pack) applied, beside its lock and
    its fixture: what a compile, and the estate's build from files, read."""
    clients = root / "clients"
    shutil.copytree(ROOT / "clients" / SAMPLE, clients / SAMPLE)
    path = clients / SAMPLE / "pack.yaml"
    pack = with_families(yaml.safe_load(path.read_text()))
    if edit:
        edit(pack)
    path.write_text(yaml.safe_dump(pack, sort_keys=False, allow_unicode=True, width=200))
    return clients
